"""Testes do cliente HTTP: paginacao e retry."""

import httpx
import pytest

from precos.ingestao.http import ClienteAPI


def _cliente(transporte: httpx.MockTransport, page_size: int = 2) -> ClienteAPI:
    return ClienteAPI(
        "https://exemplo.test",
        page_size=page_size,
        cliente=httpx.Client(base_url="https://exemplo.test", transport=transporte),
    )


def test_paginacao_percorre_todas_as_paginas() -> None:
    paginas = {1: [{"i": 1}, {"i": 2}], 2: [{"i": 3}, {"i": 4}], 3: [{"i": 5}]}

    def responder(requisicao: httpx.Request) -> httpx.Response:
        pagina = int(requisicao.url.params["pagina"])
        return httpx.Response(200, json={"data": paginas.get(pagina, []), "totalPaginas": 3})

    with _cliente(httpx.MockTransport(responder)) as cliente:
        registros = list(cliente.paginar("/itens"))

    assert [r["i"] for r in registros] == [1, 2, 3, 4, 5]


def test_paginacao_para_em_pagina_vazia() -> None:
    def responder(requisicao: httpx.Request) -> httpx.Response:
        pagina = int(requisicao.url.params["pagina"])
        return httpx.Response(200, json={"itens": [{"i": pagina}] if pagina < 3 else []})

    with _cliente(httpx.MockTransport(responder), page_size=1) as cliente:
        assert len(list(cliente.paginar("/itens"))) == 2


def test_limite_de_paginas_permite_amostragem() -> None:
    def responder(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"i": 1}, {"i": 2}]})

    with _cliente(httpx.MockTransport(responder)) as cliente:
        assert len(list(cliente.paginar("/itens", limite_paginas=2))) == 4


def test_erro_de_servidor_e_repetido_e_propagado() -> None:
    chamadas = {"n": 0}

    def responder(_: httpx.Request) -> httpx.Response:
        chamadas["n"] += 1
        return httpx.Response(500, json={"erro": "indisponivel"})

    cliente = ClienteAPI(
        "https://exemplo.test",
        max_retries=2,
        cliente=httpx.Client(
            base_url="https://exemplo.test", transport=httpx.MockTransport(responder)
        ),
    )
    with pytest.raises(httpx.HTTPStatusError):
        cliente.get("/itens")
    assert chamadas["n"] == 2
