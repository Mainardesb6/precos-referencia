#!/usr/bin/env python3
"""Consulta de preco de referencia pela linha de comando.

Uso:
    python scripts/consultar.py "luva de procedimento tamanho M caixa 100"
    python scripts/consultar.py "papel sulfite a4 resma" --uf PR --relatorio
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.estimativa.servico import ServicoEstimativa, salvar_relatorio  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Consulta preco de referencia")
    parser.add_argument("descricao")
    parser.add_argument("--uf", default=None)
    parser.add_argument("--data", default=None, help="data-base AAAA-MM-DD")
    parser.add_argument("--relatorio", action="store_true", help="imprime o relatorio completo")
    parser.add_argument("--salvar", default=None, help="caminho do .md a gravar")
    args = parser.parse_args()

    servico = ServicoEstimativa()
    resultado = servico.consultar(
        args.descricao,
        uf=args.uf,
        data_referencia=date.fromisoformat(args.data) if args.data else None,
    )
    estimativa = resultado.estimativa

    if args.relatorio or args.salvar:
        texto = servico.relatorio_markdown(resultado)
        if args.salvar:
            print(f"relatorio gravado em {salvar_relatorio(texto, Path(args.salvar))}")
        if args.relatorio:
            print(texto)
        return

    print(f"Consulta ....... {estimativa.consulta}")
    print(f"Agrupamento .... {estimativa.rotulo_cluster or '-'} "
          f"(similaridade {resultado.similaridade_cluster:.2f})")
    print(f"Unidade ........ {estimativa.unidade_canonica or '-'}")
    print(f"Confianca ...... {estimativa.nivel_confianca.value.upper()}")
    print(f"Observacoes .... {estimativa.n_observacoes_apos_corte} de {estimativa.n_observacoes}")
    if estimativa.utilizavel:
        print(f"P25 ............ R$ {estimativa.p25}")
        print(f"Mediana ........ R$ {estimativa.mediana}")
        print(f"P75 ............ R$ {estimativa.p75}")
        print(
            f"Faixa P10-P90 .. R$ {estimativa.intervalo_inferior} "
            f"a R$ {estimativa.intervalo_superior}"
        )
        if estimativa.fator_embalagem_consulta > 1 and estimativa.mediana_embalagem:
            print(
                f"Na embalagem ... R$ {estimativa.mediana_embalagem} "
                f"(embalagem de {estimativa.fator_embalagem_consulta:g})"
            )
    for alerta in estimativa.alertas:
        print(f"  ! {alerta}")


if __name__ == "__main__":
    main()
