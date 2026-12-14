"""Consulta analitica sobre a camada bronze/silver em Parquet.

Por que DuckDB e nao pandas: a base pessoal de precos chega facil a milhoes de
linhas, e carregar tudo em memoria para filtrar uma classe e desperdicio que
estoura 512 MB. O DuckDB le os Parquet onde eles estao, empurra o filtro para
a leitura e so materializa o recorte pedido.

Por que DuckDB e nao Postgres: nao ha processo para subir, backup para manter
nem credencial para guardar. Um arquivo, ou nem isso - aqui o banco roda em
memoria e os Parquet sao a fonte da verdade, o que mantem a camada bronze
auditavel a olho nu.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

log = logging.getLogger(__name__)

# A camada bronze guarda o que a fonte mandou, inclusive datas como texto ISO.
# Isso e proposital - bronze fiel, sem transformacao - e empurra a conversao
# para quem le. Um unico lugar faz o cast, para nao espalhar CAST pelo SQL.
DATA = "CAST(data_resultado AS DATE)"


@dataclass(frozen=True, slots=True)
class Recorte:
    """Filtro de uma consulta a base. Campos nulos nao filtram."""

    classe: str | None = None
    codigo_catalogo: str | None = None
    pdm: str | None = None
    uf: str | None = None
    desde: date | None = None
    ate: date | None = None
    somente_comparaveis: bool = True

    def clausulas(self) -> tuple[list[str], dict[str, Any]]:
        condicoes: list[str] = []
        params: dict[str, Any] = {}
        for campo, coluna in (
            ("classe", "codigo_classe"),
            ("codigo_catalogo", "codigo_catalogo"),
            ("pdm", "codigo_pdm"),
            ("uf", "uf"),
        ):
            valor = getattr(self, campo)
            if valor is not None:
                condicoes.append(f"{coluna} = ${campo}")
                params[campo] = str(valor)
        if self.desde is not None:
            condicoes.append(f"{DATA} >= $desde")
            params["desde"] = self.desde
        if self.ate is not None:
            condicoes.append(f"{DATA} <= $ate")
            params["ate"] = self.ate
        if self.somente_comparaveis:
            # Mesma regra de ItemContratado.preco_comparavel, aplicada no SQL
            # para nao trazer da base o que seria descartado em Python.
            condicoes.append(
                "(criterio_julgamento IS NULL "
                "OR lower(criterio_julgamento) NOT LIKE '%desconto%')"
            )
        return condicoes, params


class BasePrecos:
    """Leitura da base de precos em Parquet, por DuckDB."""

    def __init__(self, diretorio: Path, *, camada: str = "bronze") -> None:
        self.diretorio = Path(diretorio)
        self.camada = camada

    @property
    def padrao(self) -> str:
        """Glob dos Parquet da camada, incluindo as particoes."""
        return str(self.diretorio / self.camada / "**" / "*.parquet")

    def _conectar(self) -> duckdb.DuckDBPyConnection:
        conexao = duckdb.connect(":memory:")
        conexao.execute("SET enable_progress_bar = false")
        return conexao

    def existe(self) -> bool:
        return any((self.diretorio / self.camada).rglob("*.parquet"))

    def consultar(self, sql: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
        """Roda SQL com ``base`` disponivel como a tabela da camada."""
        if not self.existe():
            return pd.DataFrame()
        completa = sql.replace("{base}", f"read_parquet('{self.padrao}', union_by_name=true)")
        with closing(self._conectar()) as conexao:
            return conexao.execute(completa, params or {}).df()

    # -- consultas prontas ----------------------------------------------

    def observacoes(self, recorte: Recorte, *, limite: int | None = None) -> pd.DataFrame:
        condicoes, params = recorte.clausulas()
        onde = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""
        corte = f"LIMIT {int(limite)}" if limite else ""
        return self.consultar(
            f"""
            SELECT descricao, codigo_catalogo, codigo_classe, nome_classe,
                   codigo_pdm, nome_pdm, unidade_medida, unidade_fornecimento,
                   capacidade_unidade_fornecimento, marca, quantidade,
                   preco_unitario, data_resultado, uf, municipio, orgao_nome,
                   criterio_julgamento, fornecedor_cnpj, fonte
            FROM {{base}}
            {onde}
            ORDER BY {DATA} DESC
            {corte}
            """.replace("{DATA}", DATA),
            params,
        )

    def resumo_por_classe(self, *, minimo_observacoes: int = 3) -> pd.DataFrame:
        """Panorama da base: o que ela cobre e com que densidade."""
        return self.consultar(
            """
            SELECT codigo_classe,
                   any_value(nome_classe)            AS nome_classe,
                   count(*)                          AS observacoes,
                   count(*) FILTER (
                       WHERE criterio_julgamento IS NULL
                          OR lower(criterio_julgamento) NOT LIKE '%desconto%'
                   )                                  AS comparaveis,
                   count(DISTINCT codigo_catalogo)   AS itens,
                   count(DISTINCT fornecedor_cnpj)   AS fornecedores,
                   min(CAST(data_resultado AS DATE))       AS primeira,
                   max(CAST(data_resultado AS DATE))       AS ultima,
                   median(preco_unitario)            AS mediana
            FROM {base}
            WHERE codigo_classe IS NOT NULL
            GROUP BY codigo_classe
            HAVING count(*) >= $minimo
            ORDER BY observacoes DESC
            """,
            {"minimo": minimo_observacoes},
        )

    def serie_mensal(self, recorte: Recorte) -> pd.DataFrame:
        """Mediana por mes: a serie que o deflator corrige."""
        condicoes, params = recorte.clausulas()
        onde = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""
        return self.consultar(
            f"""
            SELECT date_trunc('month', CAST(data_resultado AS DATE)) AS mes,
                   count(*)                            AS observacoes,
                   median(preco_unitario)              AS mediana,
                   quantile_cont(preco_unitario, 0.25) AS p25,
                   quantile_cont(preco_unitario, 0.75) AS p75
            FROM {{base}}
            {onde}
            GROUP BY mes
            ORDER BY mes
            """,
            params,
        )

    def codigos_divergentes(self, *, minimo: int = 5) -> pd.DataFrame:
        """Descricoes quase iguais sob codigos de catalogo diferentes.

        Nao e curiosidade: cada linha daqui e um item que o agrupamento por
        descricao juntaria e o catalogo separa, ou o contrario. E a materia
        prima da auditoria de codigo mal aplicado.
        """
        return self.consultar(
            """
            WITH normalizada AS (
                SELECT regexp_replace(upper(strip_accents(descricao)),
                                      '[^A-Z0-9 ]', '', 'g') AS chave,
                       codigo_catalogo, descricao, preco_unitario
                FROM {base}
                WHERE codigo_catalogo IS NOT NULL AND descricao IS NOT NULL
            )
            SELECT chave,
                   count(DISTINCT codigo_catalogo) AS codigos,
                   count(*)                        AS observacoes,
                   any_value(descricao)            AS exemplo,
                   list(DISTINCT codigo_catalogo)  AS catalogos,
                   median(preco_unitario)          AS mediana
            FROM normalizada
            GROUP BY chave
            HAVING count(DISTINCT codigo_catalogo) > 1 AND count(*) >= $minimo
            ORDER BY codigos DESC, observacoes DESC
            """,
            {"minimo": minimo},
        )

    def contar(self, recorte: Recorte | None = None) -> int:
        condicoes, params = (recorte or Recorte(somente_comparaveis=False)).clausulas()
        onde = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""
        quadro = self.consultar(f"SELECT count(*) AS n FROM {{base}} {onde}", params)
        return int(quadro["n"].iloc[0]) if not quadro.empty else 0

    def colunas(self) -> Sequence[str]:
        quadro = self.consultar("SELECT * FROM {base} LIMIT 0")
        return list(quadro.columns)
