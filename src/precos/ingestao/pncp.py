"""Adaptador do Portal Nacional de Contratacoes Publicas (PNCP).

API de consulta publica, sem autenticacao:
  base .... https://pncp.gov.br/api/consulta
  swagger . https://pncp.gov.br/api/consulta/swagger-ui/index.html

ATENCAO: os caminhos e nomes de parametro abaixo sao o ponto de partida e
mudam entre versoes do manual. Antes da primeira coleta real, confira cada um
no Swagger e ajuste apenas as constantes desta classe - o resto do pipeline
nao depende delas.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date, timedelta

from precos.dominio.modelos import Fonte, ItemContratado
from precos.ingestao.http import ClienteAPI
from precos.ingestao.mapeamento import mapear_item

log = logging.getLogger(__name__)


class FontePNCP:
    """Coleta itens homologados de contratacoes publicadas no PNCP."""

    nome = "pncp"
    fonte = Fonte.PNCP

    # Caminhos a confirmar no Swagger antes da coleta em producao.
    CAMINHO_CONTRATACOES = "/v1/contratacoes/publicacao"
    CAMINHO_ITENS = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens"
    CAMINHO_RESULTADOS = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens/{item}/resultados"

    # A API limita a janela por requisicao; coletamos em fatias.
    DIAS_POR_FATIA = 30

    def __init__(self, cliente: ClienteAPI, *, modalidades: tuple[int, ...] = (6, 8)) -> None:
        """``modalidades`` segue a tabela de dominio do PNCP (6 = pregao
        eletronico, 8 = dispensa, por exemplo). Confira em
        https://pncp.gov.br/app/entidades-dominio."""
        self.cliente = cliente
        self.modalidades = modalidades

    def _fatias(self, inicio: date, fim: date) -> Iterator[tuple[date, date]]:
        atual = inicio
        while atual <= fim:
            termino = min(atual + timedelta(days=self.DIAS_POR_FATIA - 1), fim)
            yield atual, termino
            atual = termino + timedelta(days=1)

    def coletar_contratacoes(self, inicio: date, fim: date) -> Iterator[dict]:
        for de, ate in self._fatias(inicio, fim):
            for modalidade in self.modalidades:
                params = {
                    "dataInicial": de.strftime("%Y%m%d"),
                    "dataFinal": ate.strftime("%Y%m%d"),
                    "codigoModalidadeContratacao": modalidade,
                }
                log.info("PNCP contratacoes %s..%s modalidade=%s", de, ate, modalidade)
                yield from self.cliente.paginar(self.CAMINHO_CONTRATACOES, params)

    def coletar(self, inicio: date, fim: date, **_: object) -> Iterator[ItemContratado]:
        """Itera itens com resultado homologado das contratacoes do periodo.

        A janela e percorrida em fatias e uma mesma contratacao pode aparecer em
        mais de uma fatia ou modalidade. O conjunto ``vistas`` evita refazer a
        requisicao dos itens - economia de chamadas a um servico publico, nao
        apenas de tempo.
        """
        vistas: set[tuple[str, str, str]] = set()

        for contratacao in self.coletar_contratacoes(inicio, fim):
            cnpj = contratacao.get("orgaoEntidade", {}).get("cnpj") or contratacao.get("cnpj")
            ano = contratacao.get("anoCompra") or contratacao.get("ano")
            sequencial = contratacao.get("sequencialCompra") or contratacao.get("sequencial")
            if not all((cnpj, ano, sequencial)):
                continue

            chave = (str(cnpj), str(ano), str(sequencial))
            if chave in vistas:
                continue
            vistas.add(chave)

            caminho_itens = self.CAMINHO_ITENS.format(cnpj=cnpj, ano=ano, sequencial=sequencial)
            try:
                itens = list(self.cliente.paginar(caminho_itens))
            except Exception:  # noqa: BLE001 - uma contratacao ruim nao derruba a coleta
                log.warning("falha ao obter itens de %s/%s/%s", cnpj, ano, sequencial)
                continue

            for item in itens:
                contexto = {**contratacao, **item}
                mapeado = mapear_item(contexto, self.fonte)
                if mapeado is not None:
                    yield mapeado
