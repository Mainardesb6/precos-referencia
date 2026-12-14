"""Testes do servico de aplicacao: conversao de embalagem e relatorio."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import pytest

from precos.config import Config
from precos.dominio.erros import ItemNaoEncontrado
from precos.dominio.modelos import Fonte, ItemContratado
from precos.estimativa.gold import gravar_gold
from precos.estimativa.servico import ServicoEstimativa
from precos.itens.agrupamento import AgrupadorAglomerativo, unificar_clusters
from precos.transformacao.silver import construir_silver, gravar_silver


@pytest.fixture
def servico(tmp_path) -> ServicoEstimativa:
    """Base com 16 resmas de papel a R$ 25,00 (R$ 0,05 por folha)."""
    config = Config(data_dir=tmp_path)
    config.preparar_diretorios()

    registros = [
        ItemContratado(
            id_externo=f"sintetico:C{posicao}:1",
            fonte=Fonte.SINTETICO,
            id_contratacao=f"C{posicao}",
            descricao="PAPEL SULFITE A-4 75 G/M2 RESMA 500 FOLHAS",
            codigo_catalogo="150002",
            grupo_catalogo="1500",
            unidade_medida="RESMA",
            quantidade=100.0,
            preco_unitario=Decimal("25.00"),
            data_resultado=pd.Timestamp("2026-06-01")
            .__add__(pd.Timedelta(days=posicao * 5))
            .date(),
            uf="PR",
            orgao_cnpj=f"1111111100019{posicao}",
            modalidade="Pregao Eletronico",
            fornecedor_cnpj=f"2222222200018{posicao % 4}",
        )
        for posicao in range(16)
    ]

    bronze = pd.DataFrame([r.model_dump(mode="json") for r in registros])
    bronze["preco_unitario"] = bronze["preco_unitario"].astype(float)
    silver, _ = construir_silver(bronze)
    gravar_silver(silver, config.silver)

    atribuicao, clusters = AgrupadorAglomerativo(limiar=0.35).agrupar_quadro(silver)
    atribuicao, clusters = unificar_clusters(clusters, atribuicao, limiar=0.40)
    gravar_gold(config.gold, clusters, atribuicao)
    return ServicoEstimativa(config)


def test_estatistica_em_unidade_canonica(servico: ServicoEstimativa) -> None:
    resultado = servico.consultar("papel sulfite a4 resma 500 folhas", data_referencia=None)
    # R$ 25,00 a resma de 500 folhas = R$ 0,05 por folha.
    assert float(resultado.estimativa.mediana) == pytest.approx(0.05, abs=0.002)


def test_converte_de_volta_para_a_embalagem_consultada(servico: ServicoEstimativa) -> None:
    resultado = servico.consultar("papel sulfite a4 resma 500 folhas")
    assert resultado.estimativa.fator_embalagem_consulta == 500.0
    assert float(resultado.estimativa.mediana_embalagem) == pytest.approx(25.0, abs=0.5)


def test_consulta_sem_embalagem_nao_converte(servico: ServicoEstimativa) -> None:
    resultado = servico.consultar("papel sulfite a4 branco 75g")
    assert resultado.estimativa.fator_embalagem_consulta == 1.0


def test_relatorio_tem_faixa_fontes_e_ressalva(servico: ServicoEstimativa) -> None:
    resultado = servico.consultar("papel sulfite a4 resma 500 folhas")
    texto = servico.relatorio_markdown(resultado)
    assert "## Faixa estimada" in texto
    assert "## Fontes utilizadas" in texto
    assert "não dispensa a análise" in texto
    assert "por embalagem" in texto


def test_relatorio_de_abstencao_lista_motivos(servico: ServicoEstimativa) -> None:
    resultado = servico.consultar("escavadeira hidraulica de esteiras 20 toneladas")
    texto = servico.relatorio_markdown(resultado)
    assert "Não foi possível estimar" in texto
    assert "### Motivos" in texto


def test_base_vazia_levanta_erro_de_dominio(tmp_path) -> None:
    config = Config(data_dir=tmp_path)
    config.preparar_diretorios()
    with pytest.raises(ItemNaoEncontrado):
        ServicoEstimativa(config).consultar("qualquer item descrito")
