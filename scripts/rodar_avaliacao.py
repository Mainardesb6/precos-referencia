#!/usr/bin/env python3
"""Roda o backtesting temporal e grava o relatorio de avaliacao.

Uso:
    python scripts/rodar_avaliacao.py
    python scripts/rodar_avaliacao.py --n-cortes 4 --horizonte 2 --max-itens 300
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.avaliacao.backtest import rodar_backtest  # noqa: E402
from precos.config import carregar_config  # noqa: E402
from precos.transformacao.silver import ler_silver  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtesting temporal da estimativa")
    parser.add_argument("--n-cortes", type=int, default=3)
    parser.add_argument("--horizonte", type=int, default=3, help="meses por janela de teste")
    parser.add_argument("--max-itens", type=int, default=300)
    parser.add_argument("--verboso", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO if args.verboso else logging.WARNING)

    config = carregar_config()
    silver = ler_silver(config.silver)
    if silver.empty:
        raise SystemExit("silver vazio: rode scripts/rodar_pipeline.py primeiro")

    resultado = rodar_backtest(
        silver,
        n_cortes=args.n_cortes,
        horizonte_meses=args.horizonte,
        limiar_cluster=config.limiar_cluster,
        limiar_unificacao=config.limiar_unificacao,
        max_itens_teste=args.max_itens,
    )

    print(f"Cortes temporais: {', '.join(c.isoformat() for c in resultado.cortes)}")
    print()
    print(resultado.resumo_texto())
    print()
    print(resultado.resumo_texto(alvo_limpo=True))
    print()

    destino_previsoes = config.gold / "backtest_previsoes.parquet"
    destino_resumo = config.gold / "backtest_resumo.json"
    resultado.previsoes.to_parquet(destino_previsoes, index=False)
    destino_resumo.write_text(
        json.dumps(
            {
                "cortes": [c.isoformat() for c in resultado.cortes],
                "parametros": {
                    "n_cortes": args.n_cortes,
                    "horizonte_meses": args.horizonte,
                    "max_itens_teste": args.max_itens,
                    "limiar_cluster": config.limiar_cluster,
                    "limiar_unificacao": config.limiar_unificacao,
                },
                "por_estimador": resultado.por_estimador.to_dict(orient="records"),
                "por_estimador_alvo_limpo": resultado.por_estimador_alvo_limpo.to_dict(
                    orient="records"
                ),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"previsoes: {destino_previsoes}")
    print(f"resumo:    {destino_resumo}")


if __name__ == "__main__":
    main()
