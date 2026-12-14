#!/usr/bin/env python3
"""Varre os limiares de agrupamento e unificacao contra a base rotulada.

E o experimento que justifica, no texto do trabalho, o valor escolhido para o
limiar - em vez de adotar um numero sem explicacao.

Uso:
    python scripts/calibrar_agrupamento.py
    python scripts/calibrar_agrupamento.py --limiares 0.25 0.3 0.35 --unificacoes 0.2 0.3
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.avaliacao.agrupamento_metricas import metricas_pares  # noqa: E402
from precos.config import carregar_config  # noqa: E402
from precos.itens.agrupamento import AgrupadorAglomerativo, unificar_clusters  # noqa: E402
from precos.transformacao.silver import ler_silver  # noqa: E402


def carregar_verdade(caminho: Path) -> dict[str, str]:
    if not caminho.exists():
        raise SystemExit(
            f"{caminho} nao encontrado: a calibracao exige base rotulada "
            "(sintetica ou amostra validada manualmente)"
        )
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    return {k: v["codigo"] for k, v in bruto.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Calibracao dos limiares de agrupamento")
    parser.add_argument("--limiares", type=float, nargs="+", default=[0.25, 0.30, 0.35, 0.40, 0.45])
    parser.add_argument("--unificacoes", type=float, nargs="+", default=[0.0, 0.20, 0.25, 0.30])
    args = parser.parse_args()

    config = carregar_config()
    silver = ler_silver(config.silver)
    if silver.empty:
        raise SystemExit("silver vazio: rode scripts/rodar_pipeline.py primeiro")

    verdade = carregar_verdade(config.bronze / "verdade_sintetica.json")
    silver = silver[silver["id_externo"].isin(verdade)].copy()
    silver["grupo_real"] = silver["id_externo"].map(verdade)

    linhas = []
    for limiar in args.limiares:
        atribuicao, clusters = AgrupadorAglomerativo(limiar=limiar).agrupar_quadro(silver)
        for unificacao in args.unificacoes:
            if unificacao > 0:
                atribuicao_final, clusters_final = unificar_clusters(
                    clusters, atribuicao, limiar=unificacao
                )
            else:
                atribuicao_final, clusters_final = atribuicao, clusters

            mapa = dict(
                zip(atribuicao_final["id_externo"], atribuicao_final["id_cluster"], strict=False)
            )
            previsto = silver["id_externo"].map(mapa).fillna("sem_cluster")

            resultado = metricas_pares(silver["grupo_real"], previsto)
            resultado["limiar"] = limiar
            resultado["unificacao"] = unificacao
            resultado["clusters_uteis"] = float(sum(1 for c in clusters_final if c.tamanho >= 3))
            linhas.append(resultado)

    tabela = pd.DataFrame(linhas)
    colunas = [
        "limiar",
        "unificacao",
        "n_grupos_previstos",
        "precisao_pares",
        "recall_pares",
        "f1_pares",
        "rand_ajustado",
        "clusters_uteis",
    ]
    pd.set_option("display.width", 140)
    print(f"Grupos reais na base: {int(tabela['n_grupos_reais'].iloc[0])}")
    print(tabela[colunas].to_string(index=False, float_format=lambda v: f"{v:.3f}"))

    melhor = tabela.loc[tabela["f1_pares"].idxmax()]
    print()
    print(
        f"Melhor F1: limiar={melhor['limiar']:.2f} unificacao={melhor['unificacao']:.2f} "
        f"-> precisao={melhor['precisao_pares']:.3f} recall={melhor['recall_pares']:.3f} "
        f"F1={melhor['f1_pares']:.3f}"
    )

    destino = config.gold / "calibracao_agrupamento.csv"
    tabela.to_csv(destino, index=False)
    print(f"tabela completa: {destino}")


if __name__ == "__main__":
    main()
