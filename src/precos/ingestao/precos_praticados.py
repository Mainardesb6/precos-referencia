"""Modulo de pesquisa de preco do Compras.gov.br: precos homologados.

Por que esta fonte e nao as contratacoes do PNCP: aqui o preco ja vem
indexado pelo catalogo federal, ate 500 registros por pagina, com data de
compra como filtro. No PNCP, os itens exigem uma requisicao por contratacao,
com limite por IP - ordens de grandeza mais chamadas para a mesma informacao.

O que esta fonte NAO cobre: compras estaduais e municipais fora do
Compras.gov.br. Essa lacuna e justamente o terreno do agrupamento por
descricao, e e por isso que o PNCP continua no projeto como fonte de
cobertura, nao como espinha.

Incerteza conhecida: o OpenAPI do portal lista os parametros ``tipo`` e
``codigo`` em ``1_consultarMaterial``, enquanto o manual v2.0 descreve
``codigoItemCatalogo`` como obrigatorio. Nao da para decidir no papel qual
vale hoje, entao o coletor **sonda** a API na primeira chamada e segue pelo
caminho que funcionar, registrando qual foi. Sondar e barato; adivinhar
errado custa a coleta inteira.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx

from precos.catalogo.cliente import BASE_COMPRAS, CatalogoMaterial
from precos.dominio.modelos import Fonte, ItemContratado, TipoCatalogo
from precos.ingestao.http import ClienteAPI
from precos.ingestao.janelas import Janela
from precos.ingestao.mapeamento import mapear_item

log = logging.getLogger(__name__)

PATH_MATERIAL = "/modulo-pesquisa-preco/1_consultarMaterial"
PATH_SERVICO = "/modulo-pesquisa-preco/3_consultarServico"

TAMANHO_PAGINA = 500

# Codigos que significam "a API nao aceita esses parametros", e nao "falhou".
RECUSA_DE_PARAMETRO = frozenset({400, 422})


class ModoConsulta(StrEnum):
    """Como a API aceita ser consultada, descoberto por sondagem."""

    POR_CLASSE = "por_classe"
    POR_ITEM = "por_item"
    INDETERMINADO = "indeterminado"


@dataclass
class ResumoColeta:
    """O que a coleta fez, para relatorio e para o registro de proveniencia."""

    modo: ModoConsulta = ModoConsulta.INDETERMINADO
    classes_visitadas: int = 0
    itens_enumerados: int = 0
    registros: int = 0
    descartados_sem_preco: int = 0
    descartados_nao_comparaveis: int = 0
    falhas: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"modo={self.modo} classes={self.classes_visitadas} "
            f"registros={self.registros} "
            f"descartados(sem preco)={self.descartados_sem_preco} "
            f"descartados(maior desconto)={self.descartados_nao_comparaveis}"
        )


class FontePrecosPraticados:
    """Coletor de precos praticados por classe CATMAT e janela de tempo."""

    def __init__(
        self,
        cliente: ClienteAPI | None = None,
        catalogo: CatalogoMaterial | None = None,
        *,
        pausa_segundos: float = 0.25,
        excluir_maior_desconto: bool = True,
    ) -> None:
        self._cliente = cliente or ClienteAPI(BASE_COMPRAS, page_size=TAMANHO_PAGINA)
        self._catalogo = catalogo
        self.pausa_segundos = pausa_segundos
        self.excluir_maior_desconto = excluir_maior_desconto
        self.resumo = ResumoColeta()

    def __enter__(self) -> FontePrecosPraticados:
        return self

    def __exit__(self, *_: object) -> None:
        self._cliente.fechar()

    # -- sondagem -------------------------------------------------------

    def detectar_modo(self, classe: str, janela: Janela) -> ModoConsulta:
        """Descobre se a API aceita consulta por classe.

        Uma unica pagina minuscula responde a pergunta. Se a consulta por
        classe passar, a coleta inteira fica uma ordem de grandeza mais
        barata; se nao passar, caimos na enumeracao item a item.
        """
        if self.resumo.modo is not ModoConsulta.INDETERMINADO:
            return self.resumo.modo

        params = self._params_classe(classe, janela) | {"pagina": 1, "tamanhoPagina": 10}
        try:
            self._cliente.get(PATH_MATERIAL, params)
        except httpx.HTTPStatusError as erro:
            codigo = erro.response.status_code if erro.response is not None else None
            if codigo in RECUSA_DE_PARAMETRO:
                log.info(
                    "consulta por classe recusada (HTTP %s): enumerando itens do catalogo",
                    codigo,
                )
                self.resumo.modo = ModoConsulta.POR_ITEM
            else:
                # 404, 429, 5xx: falha, nao resposta sobre o formato aceito.
                # Tratar como mudanca de modo jogaria a coleta inteira no
                # caminho caro por causa de um erro passageiro.
                self.resumo.falhas.append(f"sondagem da classe {classe}: HTTP {codigo}")
                log.warning("sondagem inconclusiva (HTTP %s): mantendo indeterminado", codigo)
        else:
            log.info("consulta por classe aceita: um pedido por classe e janela")
            self.resumo.modo = ModoConsulta.POR_CLASSE
        return self.resumo.modo

    # -- parametros -----------------------------------------------------

    @staticmethod
    def _params_periodo(janela: Janela) -> dict[str, Any]:
        return {
            "dataCompraInicio": janela.inicio.isoformat(),
            "dataCompraFim": janela.fim.isoformat(),
        }

    def _params_classe(self, classe: str, janela: Janela) -> dict[str, Any]:
        return {"codigoClasse": classe} | self._params_periodo(janela)

    def _params_item(self, item: str, janela: Janela) -> dict[str, Any]:
        # Os dois nomes documentados para a mesma coisa. Enviar ambos e
        # inofensivo: a API ignora o que nao conhece, e evita uma segunda
        # rodada de sondagem so para descobrir qual nome vale hoje.
        return {
            "codigoItemCatalogo": item,
            "codigo": item,
            "tipo": "M",
        } | self._params_periodo(janela)

    # -- coleta ---------------------------------------------------------

    def coletar_classe(self, classe: str, janela: Janela) -> Iterator[ItemContratado]:
        """Itens homologados de uma classe dentro da janela."""
        modo = self.detectar_modo(classe, janela)
        self.resumo.classes_visitadas += 1

        if modo is ModoConsulta.POR_CLASSE:
            yield from self._coletar(self._params_classe(classe, janela), classe)
            return

        if modo is ModoConsulta.INDETERMINADO:
            # A sondagem nao concluiu. Nao da para escolher caminho, e chutar
            # o caro queimaria horas de requisicao por engano.
            return

        if self._catalogo is None:
            self._catalogo = CatalogoMaterial()
        for item in self._catalogo.itens_da_classe(classe):
            self.resumo.itens_enumerados += 1
            yield from self._coletar(self._params_item(item.codigo, janela), classe)
            self._pausar()

    def _coletar(self, params: dict[str, Any], classe: str) -> Iterator[ItemContratado]:
        try:
            registros = self._cliente.paginar(PATH_MATERIAL, params)
            for bruto in registros:
                item = self._traduzir(bruto, classe)
                if item is not None:
                    yield item
                self._pausar_se_preciso()
        except httpx.HTTPStatusError as erro:
            codigo = erro.response.status_code if erro.response is not None else "?"
            falha = f"classe {classe}: HTTP {codigo}"
            log.warning("coleta falhou em %s", falha)
            self.resumo.falhas.append(falha)

    def _traduzir(self, bruto: dict[str, Any], classe: str) -> ItemContratado | None:
        bruto.setdefault("codigoClasse", classe)
        item = mapear_item(bruto, fonte=Fonte.COMPRAS_GOV, tipo=TipoCatalogo.MATERIAL)
        if item is None:
            self.resumo.descartados_sem_preco += 1
            return None
        if self.excluir_maior_desconto and not item.preco_comparavel:
            # Julgado por maior desconto: o unitario exprime desconto sobre
            # tabela, nao preco de mercado. Entra na mesma mediana e a
            # contamina sem deixar rastro.
            self.resumo.descartados_nao_comparaveis += 1
            return None
        self.resumo.registros += 1
        return item

    # -- cortesia com o servico publico ----------------------------------

    _desde_ultima_pausa = 0

    def _pausar(self) -> None:
        if self.pausa_segundos > 0:
            time.sleep(self.pausa_segundos)

    def _pausar_se_preciso(self) -> None:
        """Pausa a cada pagina, nao a cada registro."""
        self._desde_ultima_pausa += 1
        if self._desde_ultima_pausa >= TAMANHO_PAGINA:
            self._desde_ultima_pausa = 0
            self._pausar()
