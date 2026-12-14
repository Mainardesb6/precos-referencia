"""Camada gold: clusters consolidados e estatisticas prontas para consulta."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from precos.dominio.modelos import ClusterItem

log = logging.getLogger(__name__)

ARQUIVO_CLUSTERS = "clusters.json"
ARQUIVO_ATRIBUICAO = "atribuicao_itens.parquet"
ARQUIVO_METRICAS = "metricas_qualidade.json"


def gravar_gold(
    diretorio: Path,
    clusters: Sequence[ClusterItem],
    atribuicao: pd.DataFrame,
    metricas: dict | None = None,
) -> None:
    diretorio.mkdir(parents=True, exist_ok=True)
    (diretorio / ARQUIVO_CLUSTERS).write_text(
        json.dumps([c.model_dump() for c in clusters], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    atribuicao.to_parquet(diretorio / ARQUIVO_ATRIBUICAO, index=False)
    if metricas is not None:
        (diretorio / ARQUIVO_METRICAS).write_text(
            json.dumps(metricas, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    log.info("gold: %s clusters gravados em %s", len(clusters), diretorio)


def ler_clusters(diretorio: Path) -> list[ClusterItem]:
    caminho = diretorio / ARQUIVO_CLUSTERS
    if not caminho.exists():
        return []
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    return [ClusterItem(**d) for d in dados]


def ler_atribuicao(diretorio: Path) -> pd.DataFrame:
    caminho = diretorio / ARQUIVO_ATRIBUICAO
    if not caminho.exists():
        return pd.DataFrame(columns=["id_externo", "id_cluster", "bloco"])
    return pd.read_parquet(caminho)


def resumo_clusters(clusters: Sequence[ClusterItem]) -> dict[str, float]:
    if not clusters:
        return {}
    tamanhos = [c.tamanho for c in clusters]
    coesoes = [c.coesao for c in clusters]
    return {
        "n_clusters": float(len(clusters)),
        "tamanho_medio": float(sum(tamanhos) / len(tamanhos)),
        "tamanho_maximo": float(max(tamanhos)),
        "clusters_unitarios": float(sum(1 for t in tamanhos if t == 1)),
        "proporcao_unitarios": float(sum(1 for t in tamanhos if t == 1) / len(tamanhos)),
        "coesao_media": float(sum(coesoes) / len(coesoes)),
        "clusters_com_minimo_3": float(sum(1 for t in tamanhos if t >= 3)),
    }
