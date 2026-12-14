"""Adaptador do portal federal de dados abertos de compras.

  base .... https://dadosabertos.compras.gov.br
  swagger . https://dadosabertos.compras.gov.br/swagger-ui/index.html

O portal expoe modulos de contratacoes, itens de contratacoes e resultado dos
itens sob a Lei 14.133. Como no adaptador do PNCP, confirme os caminhos no
Swagger: eles sao o unico ponto de acoplamento com a API.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date

from precos.dominio.modelos import Fonte, ItemContratado
from precos.ingestao.http import ClienteAPI
from precos.ingestao.mapeamento import mapear_item

log = logging.getLogger(__name__)


class FonteComprasGov:
    """Coleta o resultado dos itens das contratacoes (preco homologado)."""

    nome = "compras_gov"
    fonte = Fonte.COMPRAS_GOV

    CAMINHO_RESULTADO_ITENS = (
        "/modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133"
    )

    def __init__(self, cliente: ClienteAPI, *, uf: str | None = None) -> None:
        self.cliente = cliente
        self.uf = uf

    def coletar(self, inicio: date, fim: date, **filtros: object) -> Iterator[ItemContratado]:
        params: dict[str, object] = {
            "dataResultadoInicial": inicio.isoformat(),
            "dataResultadoFinal": fim.isoformat(),
            **filtros,
        }
        if self.uf:
            params["uf"] = self.uf

        log.info("compras.gov.br resultado de itens %s..%s", inicio, fim)
        for registro in self.cliente.paginar(
            self.CAMINHO_RESULTADO_ITENS,
            params,
            param_pagina="pagina",
            param_tamanho="tamanhoPagina",
        ):
            mapeado = mapear_item(registro, self.fonte)
            if mapeado is not None:
                yield mapeado
