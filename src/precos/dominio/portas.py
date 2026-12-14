"""Portas (interfaces) do dominio.

Cada porta e um ``Protocol``: o dominio declara o que precisa, os adaptadores
em ``ingestao``, ``itens`` e ``estimativa`` decidem como. Trocar TF-IDF por
embeddings, ou arquivo Parquet por Postgres, nao toca no nucleo.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from typing import Protocol, runtime_checkable

import numpy as np

from precos.dominio.modelos import ClusterItem, Estimativa, ItemContratado, ItemNormalizado


@runtime_checkable
class FonteDados(Protocol):
    """Adaptador de uma fonte externa de itens homologados."""

    nome: str

    def coletar(self, inicio: date, fim: date, **filtros: object) -> Iterable[ItemContratado]:
        """Itera itens com resultado homologado no periodo."""
        ...


@runtime_checkable
class Vetorizador(Protocol):
    """Transforma descricoes textuais em vetores comparaveis por cosseno."""

    nome: str

    def ajustar(self, descricoes: Sequence[str]) -> None: ...

    def transformar(self, descricoes: Sequence[str]) -> np.ndarray: ...

    def ajustar_transformar(self, descricoes: Sequence[str]) -> np.ndarray: ...


@runtime_checkable
class Agrupador(Protocol):
    """Agrupa itens equivalentes dentro de um bloco."""

    nome: str

    def agrupar(self, itens: Sequence[ItemNormalizado]) -> list[ClusterItem]: ...


@runtime_checkable
class Estimador(Protocol):
    """Produz a faixa de preco a partir dos itens de um cluster."""

    nome: str

    def estimar(
        self,
        consulta: str,
        cluster: ClusterItem | None,
        itens: Sequence[ItemNormalizado],
        data_referencia: date,
    ) -> Estimativa: ...


@runtime_checkable
class Deflator(Protocol):
    """Traz precos passados a valor presente."""

    nome: str

    def fator(self, de: date, para: date) -> float: ...
