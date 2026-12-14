#!/usr/bin/env python3
"""Executa o pipeline completo: bronze -> silver -> gold.

Uso:
    python scripts/rodar_pipeline.py
    python scripts/rodar_pipeline.py --limiar 0.30 --json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.config import carregar_config  # noqa: E402
from precos.estimativa.gold import gravar_gold, resumo_clusters  # noqa: E402
from precos.ingestao.bronze import ler_bronze  # noqa: E402
from precos.itens.agrupamento import (  # noqa: E402
    AgrupadorAglomerativo,
    unificar_clusters,
)
from precos.transformacao.silver import (  # noqa: E402
    construir_silver,
    gravar_silver,
    metricas_qualidade,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline bronze -> silver -> gold")
    parser.add_argument("--limiar", type=float, default=None, help="distancia maxima de cosseno")
    parser.add_argument(
        "--unificacao",
        type=float,
        default=None,
        help="limiar da segunda passada que une clusters entre blocos (0 desliga)",
    )
    parser.add_argument("--json", action="store_true", help="imprime metricas em JSON")
    parser.add_argument("--verboso", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verboso else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    config = carregar_config()
    limiar = args.limiar if args.limiar is not None else config.limiar_cluster
    unificacao = args.unificacao if args.unificacao is not None else config.limiar_unificacao

    bronze = ler_bronze(config.bronze)
    if bronze.empty:
        raise SystemExit(
            "bronze vazio: rode a ingestao real ou "
            "python scripts/gerar_dados_sinteticos.py"
        )

    silver, relatorio = construir_silver(bronze)
    gravar_silver(silver, config.silver)

    agrupador = AgrupadorAglomerativo(limiar=limiar)
    atribuicao, clusters = agrupador.agrupar_quadro(silver)
    clusters_antes = len(clusters)
    if unificacao > 0:
        atribuicao, clusters = unificar_clusters(clusters, atribuicao, limiar=unificacao)

    metricas = {
        "qualidade_silver": metricas_qualidade(silver),
        "descartes": relatorio.descartes,
        "taxa_aproveitamento": relatorio.taxa_aproveitamento,
        "agrupamento": {
            **resumo_clusters(clusters),
            "limiar": limiar,
            "limiar_unificacao": unificacao,
            "clusters_antes_unificacao": float(clusters_antes),
        },
    }
    gravar_gold(config.gold, clusters, atribuicao, metricas)

    if args.json:
        print(json.dumps(metricas, ensure_ascii=False, indent=2))
        return

    print("PIPELINE CONCLUIDO")
    print("-" * 62)
    print(f"bronze .............. {len(bronze):>8} registros")
    print(
        f"silver .............. {len(silver):>8} registros  "
        f"({relatorio.taxa_aproveitamento:.1%})"
    )
    print(f"clusters ............ {len(clusters):>8}  (antes da unificacao: {clusters_antes})")
    print()
    print("Descartes na camada silver")
    for motivo, quantidade in sorted(relatorio.descartes.items()):
        print(f"  {motivo:.<36} {quantidade:>6}")
    print()
    print("Qualidade da base")
    for chave, valor in metricas["qualidade_silver"].items():
        print(f"  {chave:.<36} {valor:>10.4f}")
    print()
    print(f"Agrupamento (limiar={limiar}, unificacao={unificacao})")
    for chave, valor in resumo_clusters(clusters).items():
        print(f"  {chave:.<36} {valor:>10.4f}")


if __name__ == "__main__":
    main()
