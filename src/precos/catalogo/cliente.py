"""Catalogo federal de materiais (CATMAT).

Hierarquia: grupo -> classe -> PDM (Padrao Descritivo de Material) -> item.
A classe e a unidade de escopo da coleta: larga o bastante para render base
util, estreita o bastante para a carga inicial terminar.

Paths conferidos no OpenAPI de dadosabertos.compras.gov.br. Nenhum parametro
desses quatro endpoints e obrigatorio, e ``2_consultarClasseMaterial`` e
``1_consultarGrupoMaterial`` nao aceitam ``tamanhoPagina``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass

from precos.ingestao.http import ClienteAPI

log = logging.getLogger(__name__)

BASE_COMPRAS = "https://dadosabertos.compras.gov.br"

PATH_GRUPO = "/modulo-material/1_consultarGrupoMaterial"
PATH_CLASSE = "/modulo-material/2_consultarClasseMaterial"
PATH_PDM = "/modulo-material/3_consultarPdmMaterial"
PATH_ITEM = "/modulo-material/4_consultarItemMaterial"

STATUS_ATIVO = "Ativo"


@dataclass(frozen=True, slots=True)
class ClasseCatmat:
    codigo: str
    nome: str
    grupo: str | None = None

    def __str__(self) -> str:
        return f"{self.codigo} {self.nome}"


@dataclass(frozen=True, slots=True)
class ItemCatmat:
    codigo: str
    descricao: str
    classe: str | None = None
    pdm: str | None = None


def _texto(valor: object) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


class CatalogoMaterial:
    """Leitura do catalogo. Muda pouco: vale cachear em disco."""

    def __init__(self, cliente: ClienteAPI | None = None) -> None:
        self._cliente = cliente or ClienteAPI(BASE_COMPRAS, page_size=500)

    def __enter__(self) -> CatalogoMaterial:
        return self

    def __exit__(self, *_: object) -> None:
        self._cliente.fechar()

    def classes(
        self, *, grupo: str | None = None, somente_ativas: bool = True
    ) -> Iterator[ClasseCatmat]:
        params: dict[str, object] = {}
        if grupo:
            params["codigoGrupo"] = grupo
        if somente_ativas:
            params["statusClasse"] = STATUS_ATIVO

        for registro in self._cliente.paginar(PATH_CLASSE, params):
            codigo = _texto(registro.get("codigoClasse"))
            if not codigo:
                continue
            yield ClasseCatmat(
                codigo=codigo,
                nome=_texto(registro.get("nomeClasse")) or "",
                grupo=_texto(registro.get("codigoGrupo")),
            )

    def itens_da_classe(
        self, codigo_classe: str, *, somente_ativos: bool = True
    ) -> Iterator[ItemCatmat]:
        """Itens de uma classe. Usado so no modo de reserva da coleta.

        Uma classe grande tem milhares de itens, e e por isso que consultar
        preco por classe - quando a API aceita - vale tanto a pena.
        """
        params: dict[str, object] = {"codigoClasse": codigo_classe}
        if somente_ativos:
            params["statusItem"] = STATUS_ATIVO

        for registro in self._cliente.paginar(PATH_ITEM, params):
            codigo = _texto(registro.get("codigoItem"))
            if not codigo:
                continue
            yield ItemCatmat(
                codigo=codigo,
                descricao=_texto(registro.get("descricaoItem")) or "",
                classe=_texto(registro.get("codigoClasse")) or codigo_classe,
                pdm=_texto(registro.get("codigoPdm")),
            )

    def buscar_classes(self, termo: str) -> list[ClasseCatmat]:
        """Classes cujo nome contem o termo. Para escolher o escopo a dedo."""
        alvo = termo.casefold().strip()
        return [c for c in self.classes() if alvo in c.nome.casefold()]
