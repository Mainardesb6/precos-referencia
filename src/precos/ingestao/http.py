"""Cliente HTTP para APIs publicas de contratacoes.

As APIs de governo variam em nome de parametro, formato de paginacao e campos
de retorno entre versoes. Este cliente concentra o que e instavel: retry com
backoff, deteccao de fim de paginacao e tolerancia a nomes de campo.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

log = logging.getLogger(__name__)

ERROS_TRANSITORIOS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadError,
    httpx.RemoteProtocolError,
)

# Nomes que as APIs usam para a lista de resultados e para o total de paginas.
CHAVES_DADOS = ("data", "resultado", "items", "itens", "content", "registros")
CHAVES_TOTAL_PAGINAS = ("totalPaginas", "total_paginas", "totalPages")
CHAVES_PAGINAS_RESTANTES = ("paginasRestantes", "paginas_restantes")
CHAVES_TOTAL_REGISTROS = ("totalRegistros", "total_registros", "totalElements", "total")


def primeiro_presente(dados: dict[str, Any], chaves: tuple[str, ...]) -> Any | None:
    """Retorna o valor da primeira chave existente, tolerando variacao de nome."""
    for chave in chaves:
        if chave in dados and dados[chave] is not None:
            return dados[chave]
    return None


class ClienteAPI:
    """Cliente HTTP com retry e paginacao para uma API de dados abertos."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        max_retries: int = 5,
        page_size: int = 500,
        headers: dict[str, str] | None = None,
        cliente: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.page_size = page_size
        self.max_retries = max_retries
        self._cliente = cliente or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"Accept": "application/json", **(headers or {})},
            follow_redirects=True,
        )

    def __enter__(self) -> ClienteAPI:
        return self

    def __exit__(self, *_: object) -> None:
        self.fechar()

    def fechar(self) -> None:
        self._cliente.close()

    def get(self, caminho: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET com retry exponencial em erro transitorio ou 5xx."""

        @retry(
            retry=retry_if_exception_type(ERROS_TRANSITORIOS + (httpx.HTTPStatusError,)),
            wait=wait_exponential(multiplier=1, min=1, max=30),
            stop=stop_after_attempt(self.max_retries),
            reraise=True,
        )
        def _executar() -> dict[str, Any]:
            resposta = self._cliente.get(caminho, params=params)
            if resposta.status_code >= 500:
                resposta.raise_for_status()
            if resposta.status_code == 429:
                raise httpx.HTTPStatusError(
                    "limite de requisicoes", request=resposta.request, response=resposta
                )
            resposta.raise_for_status()
            corpo = resposta.json()
            return corpo if isinstance(corpo, dict) else {"data": corpo}

        return _executar()

    def paginar(
        self,
        caminho: str,
        params: dict[str, Any] | None = None,
        *,
        param_pagina: str = "pagina",
        param_tamanho: str = "tamanhoPagina",
        pagina_inicial: int = 1,
        limite_paginas: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Itera todos os registros de um endpoint paginado.

        Para quando a pagina volta vazia, quando o total de paginas e atingido
        ou quando ``limite_paginas`` e alcancado - util para amostragem.
        """
        pagina = pagina_inicial
        total_paginas: int | None = None

        while True:
            if limite_paginas is not None and (pagina - pagina_inicial) >= limite_paginas:
                return

            consulta = dict(params or {})
            consulta[param_pagina] = pagina
            consulta[param_tamanho] = self.page_size

            corpo = self.get(caminho, consulta)
            registros = primeiro_presente(corpo, CHAVES_DADOS) or []
            if isinstance(registros, dict):
                registros = [registros]

            if not registros:
                return

            yield from registros

            if total_paginas is None:
                total_paginas = primeiro_presente(corpo, CHAVES_TOTAL_PAGINAS)
                if isinstance(total_paginas, str) and total_paginas.isdigit():
                    total_paginas = int(total_paginas)

            if isinstance(total_paginas, int) and pagina >= total_paginas:
                return
            restantes = primeiro_presente(corpo, CHAVES_PAGINAS_RESTANTES)
            if isinstance(restantes, int) and restantes <= 0:
                return
            if len(registros) < self.page_size:
                return

            pagina += 1
