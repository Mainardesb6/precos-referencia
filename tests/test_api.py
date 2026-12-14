"""Testes da API HTTP, com base isolada em diretorio temporario."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from precos.config import Config
from precos.dominio.modelos import Fonte, ItemContratado
from precos.estimativa.gold import gravar_gold
from precos.estimativa.servico import ServicoEstimativa
from precos.itens.agrupamento import AgrupadorAglomerativo, unificar_clusters
from precos.transformacao.silver import construir_silver, gravar_silver


@pytest.fixture
def cliente(tmp_path, monkeypatch) -> TestClient:
    config = Config(data_dir=tmp_path)
    config.preparar_diretorios()

    registros = []
    for posicao in range(14):
        registros.append(
            ItemContratado(
                id_externo=f"sintetico:C{posicao}:1",
                fonte=Fonte.SINTETICO,
                id_contratacao=f"C{posicao}",
                descricao="LUVA PROCEDIMENTO NAO CIRURGICA TAM M, CX C/ 100 UN",
                codigo_catalogo="150001",
                grupo_catalogo="1500",
                unidade_medida="CAIXA",
                quantidade=100.0,
                preco_unitario=Decimal(str(45.0 + posicao * 0.2)),
                data_resultado=pd.Timestamp("2026-01-10")
                .__add__(pd.Timedelta(days=posicao * 15))
                .date(),
                uf="PR" if posicao % 2 else "SP",
                orgao_cnpj=f"1111111100019{posicao}",
                modalidade="Pregao Eletronico",
                fornecedor_cnpj=f"2222222200018{posicao % 3}",
            )
        )

    bronze = pd.DataFrame([r.model_dump(mode="json") for r in registros])
    bronze["preco_unitario"] = bronze["preco_unitario"].astype(float)
    silver, _ = construir_silver(bronze)
    gravar_silver(silver, config.silver)

    atribuicao, clusters = AgrupadorAglomerativo(limiar=0.35).agrupar_quadro(silver)
    atribuicao, clusters = unificar_clusters(clusters, atribuicao, limiar=0.40)
    gravar_gold(config.gold, clusters, atribuicao)

    from precos.api import main

    monkeypatch.setattr(main, "_servico", ServicoEstimativa(config))
    return TestClient(main.app)


def test_saude_reporta_base_carregada(cliente: TestClient) -> None:
    resposta = cliente.get("/saude")
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "ok"
    assert resposta.json()["clusters"] >= 1


def test_estimativa_de_item_conhecido(cliente: TestClient) -> None:
    resposta = cliente.get(
        "/estimativa",
        params={"descricao": "luva de procedimento tamanho M caixa 100", "uf": "PR"},
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["nivel_confianca"] in {"alta", "media", "baixa"}
    assert corpo["mediana"] is not None
    assert len(corpo["fontes"]) > 0


def test_estimativa_se_abstem_em_item_desconhecido(cliente: TestClient) -> None:
    resposta = cliente.get("/estimativa", params={"descricao": "escavadeira hidraulica 20t"})
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["nivel_confianca"] == "insuficiente"
    assert corpo["mediana"] is None
    assert corpo["alertas"]


def test_relatorio_markdown_tem_fontes_e_ressalva(cliente: TestClient) -> None:
    resposta = cliente.get(
        "/estimativa/relatorio",
        params={"descricao": "luva de procedimento tamanho M caixa 100"},
    )
    assert resposta.status_code == 200
    texto = resposta.text
    assert "## Fontes utilizadas" in texto
    assert "não dispensa a análise" in texto


def test_descricao_curta_e_rejeitada(cliente: TestClient) -> None:
    assert cliente.get("/estimativa", params={"descricao": "luva"}).status_code == 422


def test_saude_sinaliza_base_sintetica(cliente: TestClient) -> None:
    """Instância pública com base sintética precisa se identificar como tal."""
    assert cliente.get("/saude").json()["base_sintetica"] is True


def test_pagina_inicial_e_a_interface_nao_a_documentacao(cliente: TestClient) -> None:
    resposta = cliente.get("/")
    assert resposta.status_code == 200
    assert "text/html" in resposta.headers["content-type"]
    assert "Estimativa de preço de referência" in resposta.text
    assert "aviso-demo" in resposta.text


def test_estaticos_sao_servidos(cliente: TestClient) -> None:
    for caminho in ("/static/app.css", "/static/app.js"):
        assert cliente.get(caminho).status_code == 200


def test_relatorio_com_download_vira_anexo(cliente: TestClient) -> None:
    """Acento no nome quebra o cabeçalho HTTP, que é latin-1."""
    resposta = cliente.get(
        "/estimativa/relatorio",
        params={"descricao": "luva de procedimento, caixa com 100 unidades", "download": "true"},
    )
    assert resposta.status_code == 200
    assert resposta.headers["content-disposition"].startswith("attachment;")
    assert ".md" in resposta.headers["content-disposition"]
