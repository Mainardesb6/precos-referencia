"""Camada silver: itens limpos, normalizados e auditados.

Alem de transformar, esta camada mede: quantos registros entraram, quantos
foram descartados e por que. Esse relatorio de qualidade e um resultado do
trabalho, nao um detalhe de implementacao - e o que permite afirmar na banca
que a base e confiavel.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from precos.transformacao.normalizacao import normalizar_item

log = logging.getLogger(__name__)

COLUNAS_SILVER = [
    "id_externo",
    "fonte",
    "id_contratacao",
    "descricao_original",
    "descricao_limpa",
    "descricao_normalizada",
    "tokens",
    "codigo_catalogo",
    "grupo_catalogo",
    "unidade_canonica",
    "fator_embalagem",
    "quantidade",
    "preco_unitario",
    "preco_unitario_canonico",
    "data_resultado",
    "ano_mes",
    "uf",
    "modalidade",
    "orgao_cnpj",
    "fornecedor_cnpj",
]


@dataclass
class RelatorioQualidade:
    """Contagem de descartes por motivo, para o capitulo de qualidade de dados."""

    total_entrada: int = 0
    total_saida: int = 0
    descartes: dict[str, int] = field(default_factory=dict)

    def descartar(self, motivo: str, quantidade: int) -> None:
        if quantidade > 0:
            self.descartes[motivo] = self.descartes.get(motivo, 0) + int(quantidade)

    @property
    def taxa_aproveitamento(self) -> float:
        return self.total_saida / self.total_entrada if self.total_entrada else 0.0

    def resumo(self) -> str:
        linhas = [
            f"entrada={self.total_entrada}",
            f"saida={self.total_saida}",
            f"aproveitamento={self.taxa_aproveitamento:.1%}",
        ]
        linhas += [f"descarte[{m}]={q}" for m, q in sorted(self.descartes.items())]
        return " | ".join(linhas)


def construir_silver(
    bronze: pd.DataFrame,
    *,
    preco_minimo: Decimal = Decimal("0.01"),
    preco_maximo: Decimal = Decimal("10000000"),
) -> tuple[pd.DataFrame, RelatorioQualidade]:
    """Normaliza o bronze e devolve o silver com relatorio de qualidade."""
    relatorio = RelatorioQualidade(total_entrada=len(bronze))
    if bronze.empty:
        return pd.DataFrame(columns=COLUNAS_SILVER), relatorio

    quadro = bronze.copy()

    antes = len(quadro)
    quadro = quadro.dropna(subset=["descricao", "preco_unitario", "data_resultado"])
    relatorio.descartar("campo_obrigatorio_ausente", antes - len(quadro))

    antes = len(quadro)
    quadro = quadro[
        (quadro["preco_unitario"].astype(float) >= float(preco_minimo))
        & (quadro["preco_unitario"].astype(float) <= float(preco_maximo))
    ]
    relatorio.descartar("preco_fora_de_faixa", antes - len(quadro))

    antes = len(quadro)
    quadro = quadro[quadro["descricao"].astype(str).str.len() >= 8]
    relatorio.descartar("descricao_curta", antes - len(quadro))

    antes = len(quadro)
    quadro = quadro.drop_duplicates(subset=["id_externo"])
    relatorio.descartar("id_duplicado", antes - len(quadro))

    normalizados = [
        normalizar_item(
            str(linha.descricao),
            linha.unidade_medida if isinstance(linha.unidade_medida, str) else None,
            Decimal(str(linha.preco_unitario)),
        )
        for linha in quadro.itertuples()
    ]

    silver = pd.DataFrame(
        {
            "id_externo": quadro["id_externo"].astype(str).to_numpy(),
            "fonte": quadro["fonte"].astype(str).to_numpy(),
            "id_contratacao": quadro["id_contratacao"].astype(str).to_numpy(),
            "descricao_original": quadro["descricao"].astype(str).to_numpy(),
            "descricao_limpa": [n.descricao_limpa for n in normalizados],
            "descricao_normalizada": [n.descricao_normalizada for n in normalizados],
            "tokens": [" ".join(n.tokens) for n in normalizados],
            "codigo_catalogo": quadro.get("codigo_catalogo", pd.Series(dtype="object")).to_numpy(),
            "grupo_catalogo": quadro.get("grupo_catalogo", pd.Series(dtype="object")).to_numpy(),
            "unidade_canonica": [n.unidade for n in normalizados],
            "fator_embalagem": [n.fator_embalagem for n in normalizados],
            "quantidade": quadro.get("quantidade", pd.Series(dtype="float")).to_numpy(),
            "preco_unitario": quadro["preco_unitario"].astype(float).to_numpy(),
            "preco_unitario_canonico": [float(n.preco_canonico) for n in normalizados],
            "data_resultado": pd.to_datetime(quadro["data_resultado"]).to_numpy(),
            "uf": quadro.get("uf", pd.Series(dtype="object")).to_numpy(),
            "modalidade": quadro.get("modalidade", pd.Series(dtype="object")).to_numpy(),
            "orgao_cnpj": quadro.get("orgao_cnpj", pd.Series(dtype="object")).to_numpy(),
            "fornecedor_cnpj": quadro.get("fornecedor_cnpj", pd.Series(dtype="object")).to_numpy(),
        }
    )

    silver["data_resultado"] = pd.to_datetime(silver["data_resultado"])
    silver["ano_mes"] = silver["data_resultado"].dt.strftime("%Y-%m")

    antes = len(silver)
    silver = silver[silver["descricao_normalizada"].str.split().str.len() >= 2]
    relatorio.descartar("tokens_insuficientes", antes - len(silver))

    # Duplicata logica: mesmo orgao, mesmo item, mesmo dia, mesmo preco.
    antes = len(silver)
    silver = silver.drop_duplicates(
        subset=["orgao_cnpj", "descricao_normalizada", "data_resultado", "preco_unitario"]
    )
    relatorio.descartar("duplicata_logica", antes - len(silver))

    silver = silver[COLUNAS_SILVER].reset_index(drop=True)
    relatorio.total_saida = len(silver)
    log.info("silver: %s", relatorio.resumo())
    return silver, relatorio


def gravar_silver(silver: pd.DataFrame, diretorio: Path, *, referencia: date | None = None) -> Path:
    diretorio.mkdir(parents=True, exist_ok=True)
    caminho = diretorio / "itens.parquet"
    silver.to_parquet(caminho, index=False)
    log.info("silver gravado em %s (%s registros)", caminho, len(silver))
    return caminho


def ler_silver(diretorio: Path) -> pd.DataFrame:
    caminho = diretorio / "itens.parquet"
    if not caminho.exists():
        return pd.DataFrame(columns=COLUNAS_SILVER)
    quadro = pd.read_parquet(caminho)
    quadro["data_resultado"] = pd.to_datetime(quadro["data_resultado"])
    return quadro


def metricas_qualidade(silver: pd.DataFrame) -> dict[str, float]:
    """Indicadores usados no capitulo de qualidade de dados."""
    if silver.empty:
        return {}
    return {
        "registros": float(len(silver)),
        "cobertura_codigo_catalogo": float(silver["codigo_catalogo"].notna().mean()),
        "cobertura_unidade": float(silver["unidade_canonica"].notna().mean()),
        "cobertura_uf": float(silver["uf"].notna().mean()),
        "itens_com_embalagem": float((silver["fator_embalagem"] > 1).mean()),
        "descricoes_distintas": float(silver["descricao_normalizada"].nunique()),
        "razao_descricoes_por_registro": float(
            silver["descricao_normalizada"].nunique() / len(silver)
        ),
        "mediana_tokens": float(np.median(silver["descricao_normalizada"].str.split().str.len())),
        "meses_cobertos": float(silver["ano_mes"].nunique()),
    }
