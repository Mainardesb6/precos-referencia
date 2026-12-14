"""Deflatores: trazer precos passados a valor presente.

Comparar um preco homologado de 2023 com um de 2026 sem correcao embute a
inflacao do periodo na estimativa. Duas implementacoes da porta ``Deflator``:

* ``DeflatorConstante`` - taxa anual fixa. Suficiente para desenvolvimento e
  para o baseline do trabalho.
* ``DeflatorSerie`` - serie real de indice (IPCA, IGP-M, INCC), carregada de
  CSV com colunas ``ano_mes,indice``. A serie pode ser obtida no SIDRA/IBGE ou
  no SGS do Banco Central e deve ser versionada junto ao corpus de dados para
  que o resultado seja reproduzivel.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def _meses_entre(de: date, para: date) -> int:
    return (para.year - de.year) * 12 + (para.month - de.month)


class DeflatorConstante:
    """Correcao por taxa anual fixa, capitalizada ao mes."""

    nome = "constante"

    def __init__(self, taxa_anual: float = 0.045) -> None:
        self.taxa_anual = taxa_anual

    def fator(self, de: date, para: date) -> float:
        meses = _meses_entre(de, para)
        if meses == 0:
            return 1.0
        taxa_mensal = (1.0 + self.taxa_anual) ** (1 / 12) - 1.0
        return float((1.0 + taxa_mensal) ** meses)


class DeflatorSerie:
    """Correcao por serie de indice mensal (numero-indice ou variacao %)."""

    nome = "serie"

    def __init__(self, caminho: Path, *, coluna_indice: str = "indice") -> None:
        tabela = pd.read_csv(caminho, dtype={"ano_mes": str})
        if "ano_mes" not in tabela.columns or coluna_indice not in tabela.columns:
            raise ValueError("serie deve ter colunas 'ano_mes' e o indice informado")
        self._serie = dict(zip(tabela["ano_mes"], tabela[coluna_indice].astype(float), strict=True))
        self._fallback = DeflatorConstante()

    def fator(self, de: date, para: date) -> float:
        chave_de = de.strftime("%Y-%m")
        chave_para = para.strftime("%Y-%m")
        indice_de = self._serie.get(chave_de)
        indice_para = self._serie.get(chave_para)

        if indice_de is None or indice_para is None or indice_de <= 0:
            log.debug(
                "serie sem cobertura para %s..%s, usando taxa constante",
                chave_de,
                chave_para,
            )
            return self._fallback.fator(de, para)
        return float(indice_para / indice_de)
