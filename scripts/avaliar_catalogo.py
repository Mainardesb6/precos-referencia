#!/usr/bin/env python3
"""Mede normalizacao e agrupamento contra a verdade de campo do catalogo.

    python scripts/avaliar_catalogo.py
    python scripts/avaliar_catalogo.py --classe 7510

Diferente de ``rodar_avaliacao.py``, que mede contra verdade sintetica, aqui o
rotulo vem de fora: ``codigoItemCatalogo`` diz quais itens sao o mesmo item, e
``capacidadeUnidadeFornecimento`` diz qual era o fator de embalagem. Nenhum dos
dois foi inventado por mim, que e o ponto.

Exige base coletada do Compras.gov.br: o PNCP nao traz esses campos.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from precos.armazenamento.duck import BasePrecos, Recorte  # noqa: E402
from precos.avaliacao.verdade_catalogo import (  # noqa: E402
    auditar_codigos,
    medir_fator_embalagem,
)
from precos.config import Config  # noqa: E402
from precos.dominio.modelos import Fonte, ItemContratado  # noqa: E402

app = typer.Typer(add_completion=False)


def _para_itens(quadro) -> list[ItemContratado]:
    """Reconstroi o dominio a partir do recorte lido da base."""
    itens: list[ItemContratado] = []
    for i, linha in enumerate(quadro.to_dict("records")):
        try:
            itens.append(
                ItemContratado(
                    id_externo=str(linha.get("codigo_catalogo") or i) + f":{i}",
                    fonte=Fonte.COMPRAS_GOV,
                    id_contratacao=str(i),
                    descricao=str(linha["descricao"]),
                    codigo_catalogo=_ou_nulo(linha.get("codigo_catalogo")),
                    unidade_medida=_ou_nulo(linha.get("unidade_medida")),
                    unidade_fornecimento=_ou_nulo(linha.get("unidade_fornecimento")),
                    capacidade_unidade_fornecimento=_ou_nulo(
                        linha.get("capacidade_unidade_fornecimento")
                    ),
                    preco_unitario=max(float(linha["preco_unitario"]), 0.01),
                    data_resultado=linha["data_resultado"],
                )
            )
        except (KeyError, ValueError, TypeError):
            continue
    return itens


def _ou_nulo(valor) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto if texto and texto.lower() != "nan" else None


@app.command()
def avaliar(
    classe: str = typer.Option("", help="Restringe a uma classe"),
    minimo_ocorrencias: int = typer.Option(3, help="Corte da auditoria de codigos"),
    limite: int = typer.Option(200_000, help="Teto de observacoes lidas"),
) -> None:
    logging.basicConfig(level=logging.WARNING)
    base = BasePrecos(Path(Config().data_dir))

    if not base.existe():
        typer.secho(
            "Base vazia. Rode scripts/coletar_precos.py antes.", fg=typer.colors.RED
        )
        raise typer.Exit(1)

    recorte = Recorte(classe=classe or None, somente_comparaveis=True)
    quadro = base.observacoes(recorte, limite=limite)
    if quadro.empty:
        typer.secho("Nenhuma observacao no recorte.", fg=typer.colors.YELLOW)
        raise typer.Exit(1)

    itens = _para_itens(quadro)
    typer.secho(f"\n{len(itens)} observacao(oes) no recorte", fg=typer.colors.CYAN)

    typer.secho("\n— Fator de embalagem contra capacidade declarada —", fg=typer.colors.CYAN)
    medida = medir_fator_embalagem(itens)
    typer.echo(f"  {medida}")
    if medida.cobertura < 0.1:
        typer.secho(
            "  Cobertura baixa: a capacidade vem nula na maior parte do recorte, "
            "entao esta acuracia diz pouco.",
            fg=typer.colors.YELLOW,
        )

    typer.secho("\n— Codigos de catalogo divergentes —", fg=typer.colors.CYAN)
    achados = auditar_codigos(itens, minimo_ocorrencias=minimo_ocorrencias)
    if not achados:
        typer.echo("  Nenhuma descricao sob codigos diferentes neste recorte.")
    else:
        typer.echo(f"  {len(achados)} descricao(oes) sob mais de um codigo:")
        for achado in achados[:15]:
            typer.echo(
                f"    {len(achado.codigos)} codigos, {achado.ocorrencias}x | "
                f"{', '.join(achado.codigos[:4])} | {achado.exemplo[:70]}"
            )
        typer.secho(
            "\n  Cada linha e codigo mal aplicado na origem ou dois itens de fato\n"
            "  distintos que a descricao nao separa. A segunda hipotese e o teto\n"
            "  do que qualquer agrupamento por texto pode alcancar.",
            fg=typer.colors.YELLOW,
        )


if __name__ == "__main__":
    app()
