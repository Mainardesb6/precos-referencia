"""Testes do coletor de precos praticados.

O portal nao e acessivel do ambiente de teste, entao a API e dublada por um
transporte httpx que devolve registros com **os nomes de campo reais** do
OpenAPI de dadosabertos.compras.gov.br. Um dublê com nomes inventados testaria
o dublê, nao o coletor.
"""

from __future__ import annotations

from datetime import date

import httpx

from precos.dominio.modelos import Fonte, TipoCatalogo
from precos.ingestao.http import ClienteAPI
from precos.ingestao.janelas import Janela
from precos.ingestao.precos_praticados import (
    FontePrecosPraticados,
    ModoConsulta,
)

JANELA = Janela(inicio=date(2026, 1, 1), fim=date(2026, 1, 31))


def registro(**ajustes) -> dict:
    """Registro com o esquema documentado de 1_consultarMaterial."""
    base = {
        "idCompra": "15000105900012026",
        "dataCompra": "2026-01-18",
        "forma": "Eletrônico",
        "modalidade": "Pregão",
        "criterioJulgamento": "Menor Preço",
        "idItemCompra": "4",
        "idCompraItem": "15000105900012026-4",
        "numeroItemCompra": 4,
        "niFornecedor": "11222333000181",
        "nomeFornecedor": "PAPELARIA EXEMPLO LTDA",
        "codigoItemCatalogo": 150681,
        "quantidade": 120.0,
        "precoUnitario": 28.21,
        "descricaoItem": "PAPEL SULFITE A4 75 G/M2 BRANCO RESMA 500 FOLHAS",
        "siglaUnidadeFornecimento": "RS",
        "nomeUnidadeFornecimento": "RESMA",
        "capacidadeUnidadeFornecimento": "500",
        "siglaUnidadeMedida": "FL",
        "nomeUnidadeMedida": "FOLHA",
        "marca": "EXEMPLO",
        "percentualMaiorDesconto": 0.0,
        "dataResultado": "2026-01-20",
        "codigoUasg": "150010",
        "nomeUasg": "UASG EXEMPLO",
        "codigoOrgao": "26246",
        "nomeOrgao": "ORGAO EXEMPLO",
        "estado": "pr",
        "codigoMunicipio": 7349,
        "municipio": "JACAREZINHO",
        "poder": "E",
        "esfera": "F",
        "codigoClasse": 7510,
        "nomeClasse": "ARTIGOS PARA ESCRITORIO",
        "codigoPdm": 3741,
        "nomePdm": "PAPEL SULFITE",
    }
    base.update(ajustes)
    return base


def envelope(registros: list[dict], *, total_paginas: int = 1, pagina: int = 1) -> dict:
    return {
        "resultado": registros,
        "totalRegistros": len(registros),
        "totalPaginas": total_paginas,
        "paginasRestantes": max(total_paginas - pagina, 0),
    }


def fonte_dublada(responder, **kwargs) -> FontePrecosPraticados:
    transporte = httpx.MockTransport(responder)
    cliente = ClienteAPI(
        "https://exemplo.invalido",
        page_size=500,
        cliente=httpx.Client(base_url="https://exemplo.invalido", transport=transporte),
    )
    return FontePrecosPraticados(cliente=cliente, pausa_segundos=0.0, **kwargs)


def test_traduz_registro_real_para_o_dominio() -> None:
    fonte = fonte_dublada(lambda _: httpx.Response(200, json=envelope([registro()])))

    itens = list(fonte.coletar_classe("7510", JANELA))

    assert len(itens) == 1
    item = itens[0]
    assert item.fonte is Fonte.COMPRAS_GOV
    assert item.tipo_catalogo is TipoCatalogo.MATERIAL
    assert str(item.preco_unitario) == "28.21"
    assert item.codigo_catalogo == "150681"
    assert item.codigo_classe == "7510"
    assert item.nome_pdm == "PAPEL SULFITE"
    assert item.uf == "PR"  # normalizado para maiuscula pelo dominio
    assert item.data_resultado == date(2026, 1, 20)


def test_capacidade_da_embalagem_vem_declarada() -> None:
    """O fator que a normalizacao textual adivinha, aqui vem no campo.

    E o insumo da medicao: sem ele, so da para calibrar o parser contra
    verdade sintetica.
    """
    fonte = fonte_dublada(lambda _: httpx.Response(200, json=envelope([registro()])))

    item = next(iter(fonte.coletar_classe("7510", JANELA)))

    assert item.capacidade_unidade_fornecimento == "500"
    assert item.unidade_fornecimento == "RS"


def test_descarta_item_julgado_por_maior_desconto() -> None:
    """Preco unitario de maior desconto nao e comparavel com os demais."""
    registros = [
        registro(),
        registro(idCompraItem="x-9", criterioJulgamento="Maior Desconto", precoUnitario=0.01),
    ]
    fonte = fonte_dublada(lambda _: httpx.Response(200, json=envelope(registros)))

    itens = list(fonte.coletar_classe("7510", JANELA))

    assert len(itens) == 1
    assert fonte.resumo.descartados_nao_comparaveis == 1


def test_mantem_maior_desconto_quando_pedido_explicitamente() -> None:
    registros = [registro(idCompraItem="x-9", criterioJulgamento="Maior Desconto")]
    fonte = fonte_dublada(
        lambda _: httpx.Response(200, json=envelope(registros)),
        excluir_maior_desconto=False,
    )

    assert len(list(fonte.coletar_classe("7510", JANELA))) == 1


def test_descarta_registro_sem_preco() -> None:
    registros = [registro(precoUnitario=None), registro(idCompraItem="y", precoUnitario=0)]
    fonte = fonte_dublada(lambda _: httpx.Response(200, json=envelope(registros)))

    assert list(fonte.coletar_classe("7510", JANELA)) == []
    assert fonte.resumo.descartados_sem_preco == 2


def test_sonda_e_usa_consulta_por_classe_quando_aceita() -> None:
    vistos: list[dict] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        vistos.append(dict(pedido.url.params))
        return httpx.Response(200, json=envelope([registro()]))

    fonte = fonte_dublada(responder)
    list(fonte.coletar_classe("7510", JANELA))

    assert fonte.resumo.modo is ModoConsulta.POR_CLASSE
    assert vistos[0]["codigoClasse"] == "7510"
    assert vistos[0]["dataCompraInicio"] == "2026-01-01"
    assert vistos[0]["dataCompraFim"] == "2026-01-31"


def test_cai_para_enumeracao_de_itens_quando_a_classe_e_recusada() -> None:
    """Se a API exigir codigo de item, a coleta nao pode simplesmente morrer."""

    class CatalogoFalso:
        def itens_da_classe(self, codigo_classe, **_):
            from precos.catalogo.cliente import ItemCatmat

            yield ItemCatmat(codigo="150681", descricao="PAPEL", classe=codigo_classe)

    pedidos: list[dict] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        params = dict(pedido.url.params)
        pedidos.append(params)
        if "codigoClasse" in params and "codigo" not in params:
            return httpx.Response(400, json={"erro": "codigo do item obrigatorio"})
        return httpx.Response(200, json=envelope([registro()]))

    transporte = httpx.MockTransport(responder)
    cliente = ClienteAPI(
        "https://exemplo.invalido",
        page_size=500,
        max_retries=1,
        cliente=httpx.Client(base_url="https://exemplo.invalido", transport=transporte),
    )
    fonte = FontePrecosPraticados(
        cliente=cliente, catalogo=CatalogoFalso(), pausa_segundos=0.0
    )

    itens = list(fonte.coletar_classe("7510", JANELA))

    assert fonte.resumo.modo is ModoConsulta.POR_ITEM
    assert len(itens) == 1
    assert fonte.resumo.itens_enumerados == 1
    assert any("codigo" in p for p in pedidos)


def test_falha_de_rede_nao_vira_mudanca_de_modo() -> None:
    """404 e falha, nao resposta sobre o formato aceito pela API.

    Confundir as duas coisas joga a coleta inteira no caminho caro - uma
    requisicao por item do catalogo - por causa de um erro passageiro.
    """

    def responder(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"erro": "nao encontrado"})

    transporte = httpx.MockTransport(responder)
    cliente = ClienteAPI(
        "https://exemplo.invalido",
        max_retries=1,
        cliente=httpx.Client(base_url="https://exemplo.invalido", transport=transporte),
    )
    fonte = FontePrecosPraticados(cliente=cliente, pausa_segundos=0.0)

    assert list(fonte.coletar_classe("7510", JANELA)) == []
    assert fonte.resumo.modo is ModoConsulta.INDETERMINADO
    assert fonte.resumo.falhas


def test_recusa_de_parametro_vira_enumeracao() -> None:
    """400, sim, significa que a API nao aceita consulta por classe."""

    def responder(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"erro": "parametro invalido"})

    transporte = httpx.MockTransport(responder)
    cliente = ClienteAPI(
        "https://exemplo.invalido",
        max_retries=1,
        cliente=httpx.Client(base_url="https://exemplo.invalido", transport=transporte),
    )

    class CatalogoVazio:
        def itens_da_classe(self, codigo_classe, **_):
            return iter(())

    fonte = FontePrecosPraticados(
        cliente=cliente, catalogo=CatalogoVazio(), pausa_segundos=0.0
    )

    assert list(fonte.coletar_classe("7510", JANELA)) == []
    assert fonte.resumo.modo is ModoConsulta.POR_ITEM


def test_percorre_varias_paginas() -> None:
    def responder(pedido: httpx.Request) -> httpx.Response:
        pagina = int(dict(pedido.url.params).get("pagina", 1))
        if pagina > 3:
            return httpx.Response(200, json=envelope([], total_paginas=3, pagina=pagina))
        registros = [registro(idCompraItem=f"p{pagina}-{i}") for i in range(500)]
        return httpx.Response(200, json=envelope(registros, total_paginas=3, pagina=pagina))

    fonte = fonte_dublada(responder)
    itens = list(fonte.coletar_classe("7510", JANELA))

    assert len(itens) == 1500
    assert len({i.id_externo for i in itens}) == 1500
