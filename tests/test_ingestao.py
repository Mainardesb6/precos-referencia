"""Testes da ingestao: camada bronze e adaptadores das APIs publicas.

Os adaptadores sao exercitados com ``httpx.MockTransport``, portanto o teste
roda sem rede e sem bater nos servicos publicos.
"""

from __future__ import annotations

from datetime import date

import httpx

from precos.dominio.modelos import Fonte, ItemContratado
from precos.ingestao.bronze import gravar_bronze, ler_bronze
from precos.ingestao.compras_gov import FonteComprasGov
from precos.ingestao.http import ClienteAPI
from precos.ingestao.pncp import FontePNCP


def test_bronze_ida_e_volta(tmp_path, itens_brutos: list[ItemContratado]) -> None:
    caminhos = gravar_bronze(itens_brutos, tmp_path, Fonte.SINTETICO, referencia=date(2026, 12, 1))
    assert len(caminhos) == 1
    assert "fonte=sintetico" in str(caminhos[0])
    assert "ingestao=2026-12-01" in str(caminhos[0])

    lido = ler_bronze(tmp_path)
    assert len(lido) == len(itens_brutos)
    assert set(lido["id_externo"]) == {i.id_externo for i in itens_brutos}


def test_bronze_divide_em_lotes(tmp_path, itens_brutos: list[ItemContratado]) -> None:
    caminhos = gravar_bronze(itens_brutos, tmp_path, Fonte.SINTETICO, lote=3)
    assert len(caminhos) == 3
    assert len(ler_bronze(tmp_path)) == len(itens_brutos)


def test_bronze_vazio_nao_grava(tmp_path) -> None:
    assert gravar_bronze([], tmp_path, Fonte.SINTETICO) == []
    assert ler_bronze(tmp_path).empty


def test_fonte_pncp_percorre_contratacoes_e_itens() -> None:
    contratacao = {
        "numeroControlePNCP": "PNCP-1",
        "anoCompra": 2026,
        "sequencialCompra": 7,
        "orgaoEntidade": {"cnpj": "11111111000199", "razaoSocial": "Orgao X"},
        "modalidadeNome": "Pregao Eletronico",
        "ufSigla": "PR",
    }
    item = {
        "numeroItem": 1,
        "descricaoItem": "PAPEL SULFITE A-4 75 G/M2 RESMA 500 FOLHAS",
        "valorUnitarioHomologado": "24,50",
        "dataResultado": "2026-05-10",
        "unidadeMedida": "RESMA",
        "quantidade": 100,
    }

    def responder(requisicao: httpx.Request) -> httpx.Response:
        if "contratacoes/publicacao" in requisicao.url.path:
            pagina = int(requisicao.url.params["pagina"])
            dados = [contratacao] if pagina == 1 else []
            return httpx.Response(200, json={"data": dados, "totalPaginas": 1})
        if requisicao.url.path.endswith("/itens"):
            pagina = int(requisicao.url.params["pagina"])
            return httpx.Response(200, json={"data": [item] if pagina == 1 else []})
        return httpx.Response(404, json={})

    cliente = ClienteAPI(
        "https://pncp.test/api/consulta",
        page_size=50,
        cliente=httpx.Client(
            base_url="https://pncp.test/api/consulta", transport=httpx.MockTransport(responder)
        ),
    )
    fonte = FontePNCP(cliente, modalidades=(6,))
    coletados = list(fonte.coletar(date(2026, 5, 1), date(2026, 5, 31)))

    assert len(coletados) == 1
    assert coletados[0].fonte is Fonte.PNCP
    assert coletados[0].id_externo == "pncp:PNCP-1:1"
    assert str(coletados[0].preco_unitario) == "24.50"
    assert coletados[0].uf == "PR"


def test_fonte_pncp_ignora_contratacao_sem_identificacao() -> None:
    def responder(requisicao: httpx.Request) -> httpx.Response:
        if "contratacoes/publicacao" in requisicao.url.path:
            pagina = int(requisicao.url.params["pagina"])
            return httpx.Response(
                200, json={"data": [{"numeroControlePNCP": "X"}] if pagina == 1 else []}
            )
        return httpx.Response(500, json={})

    cliente = ClienteAPI(
        "https://pncp.test/api/consulta",
        cliente=httpx.Client(
            base_url="https://pncp.test/api/consulta", transport=httpx.MockTransport(responder)
        ),
    )
    assert list(FontePNCP(cliente).coletar(date(2026, 1, 1), date(2026, 1, 31))) == []


def test_fonte_compras_gov_mapeia_resultado_de_itens() -> None:
    registro = {
        "idItem": 9,
        "idCompra": "COMPRA-9",
        "descricao": "LUVA PROCEDIMENTO TAM M CX C/ 100 UN",
        "precoUnitarioHomologado": 45.9,
        "dataHomologacao": "2026-04-02",
        "unidadeMedida": "CAIXA",
        "uf": "SP",
        "niFornecedor": "22222222000188",
    }

    def responder(requisicao: httpx.Request) -> httpx.Response:
        pagina = int(requisicao.url.params["pagina"])
        return httpx.Response(200, json={"resultado": [registro] if pagina == 1 else []})

    cliente = ClienteAPI(
        "https://compras.test",
        page_size=10,
        cliente=httpx.Client(
            base_url="https://compras.test", transport=httpx.MockTransport(responder)
        ),
    )
    coletados = list(FonteComprasGov(cliente, uf="SP").coletar(date(2026, 4, 1), date(2026, 4, 30)))

    assert len(coletados) == 1
    assert coletados[0].fonte is Fonte.COMPRAS_GOV
    assert coletados[0].uf == "SP"
    assert coletados[0].unidade_medida == "CAIXA"
