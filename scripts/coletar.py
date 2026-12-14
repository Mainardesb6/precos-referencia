#!/usr/bin/env python3
"""Coleta itens homologados das APIs publicas e grava na camada bronze.

ANTES DA PRIMEIRA EXECUCAO: confira os caminhos e nomes de parametro das APIs
no Swagger de cada portal e ajuste as constantes em
``src/precos/ingestao/pncp.py`` e ``src/precos/ingestao/compras_gov.py``.
Eles mudam entre versoes dos manuais.

  PNCP ........... https://pncp.gov.br/api/consulta/swagger-ui/index.html
  compras.gov.br . https://dadosabertos.compras.gov.br/swagger-ui/index.html

Comece pequeno: uma janela de 30 dias com --limite-paginas 2 mostra se o
mapeamento de campos esta correto antes de varrer anos de dados.

Uso:
    python scripts/coletar.py --fonte pncp --inicio 2026-01-01 --fim 2026-01-31
    python scripts/coletar.py --fonte compras_gov --inicio 2026-01-01 --fim 2026-03-31 --uf PR
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.config import carregar_config  # noqa: E402
from precos.dominio.modelos import Fonte  # noqa: E402
from precos.ingestao.bronze import gravar_bronze  # noqa: E402
from precos.ingestao.compras_gov import FonteComprasGov  # noqa: E402
from precos.ingestao.http import ClienteAPI  # noqa: E402
from precos.ingestao.pncp import FontePNCP  # noqa: E402

log = logging.getLogger("coletar")


def main() -> None:
    parser = argparse.ArgumentParser(description="Coleta de itens homologados")
    parser.add_argument("--fonte", choices=["pncp", "compras_gov"], required=True)
    parser.add_argument("--inicio", required=True, help="AAAA-MM-DD")
    parser.add_argument("--fim", required=True, help="AAAA-MM-DD")
    parser.add_argument("--uf", default=None, help="filtra por UF (quando a API suportar)")
    parser.add_argument(
        "--max-itens", type=int, default=None, help="interrompe apos N itens (teste)"
    )
    parser.add_argument("--silencioso", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.silencioso else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    config = carregar_config()
    inicio, fim = date.fromisoformat(args.inicio), date.fromisoformat(args.fim)
    if fim < inicio:
        raise SystemExit("--fim anterior a --inicio")

    if args.fonte == "pncp":
        cliente = ClienteAPI(
            config.pncp_base_url,
            timeout=config.http_timeout,
            max_retries=config.http_max_retries,
            page_size=config.page_size,
        )
        fonte_dados = FontePNCP(cliente)
        fonte = Fonte.PNCP
    else:
        cliente = ClienteAPI(
            config.compras_base_url,
            timeout=config.http_timeout,
            max_retries=config.http_max_retries,
            page_size=config.page_size,
        )
        fonte_dados = FonteComprasGov(cliente, uf=args.uf)
        fonte = Fonte.COMPRAS_GOV

    try:
        itens = fonte_dados.coletar(inicio, fim)
        if args.max_itens:
            itens = islice(itens, args.max_itens)
        caminhos = gravar_bronze(itens, config.bronze, fonte)
    finally:
        cliente.fechar()

    if not caminhos:
        print(
            "nenhum item coletado. Verifique no Swagger os caminhos e os nomes de "
            "parametro da API e ajuste o adaptador correspondente."
        )
        return

    print(f"coleta concluida: {len(caminhos)} arquivo(s) em {config.bronze}")
    print("proximo passo: python scripts/rodar_pipeline.py")


if __name__ == "__main__":
    main()
