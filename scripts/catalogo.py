#!/usr/bin/env python3
"""Explora o catalogo federal de materiais, para montar o escopo da coleta.

    python scripts/catalogo.py buscar "escritorio"
    python scripts/catalogo.py itens 7510 --limite 20
"""

from __future__ import annotations

import logging
import sys
from itertools import islice
from pathlib import Path

import typer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from precos.catalogo.cliente import CatalogoMaterial  # noqa: E402

app = typer.Typer(add_completion=False)


@app.command()
def buscar(termo: str, limite: int = typer.Option(40)) -> None:
    """Classes cujo nome contem o termo."""
    logging.basicConfig(level=logging.WARNING)
    with CatalogoMaterial() as catalogo:
        achadas = catalogo.buscar_classes(termo)[:limite]

    if not achadas:
        typer.secho(f"Nenhuma classe com '{termo}'.", fg=typer.colors.YELLOW)
        raise typer.Exit(1)

    typer.secho(f"{len(achadas)} classe(s):", fg=typer.colors.CYAN)
    for classe in achadas:
        typer.echo(f"  {classe.codigo:<8} {classe.nome}")
    typer.echo("\nPara usar, acrescente em config/classes.toml:")
    for classe in achadas[:3]:
        typer.echo(f'\n[[classes]]\ncodigo = "{classe.codigo}"\nnome = "{classe.nome.title()}"')


@app.command()
def itens(codigo_classe: str, limite: int = typer.Option(20)) -> None:
    """Itens de uma classe - util para dimensionar o modo de reserva."""
    logging.basicConfig(level=logging.WARNING)
    with CatalogoMaterial() as catalogo:
        amostra = list(islice(catalogo.itens_da_classe(codigo_classe), limite))

    typer.secho(
        f"Primeiros {len(amostra)} item(ns) da classe {codigo_classe}:",
        fg=typer.colors.CYAN,
    )
    for item in amostra:
        typer.echo(f"  {item.codigo:<10} {item.descricao[:90]}")


if __name__ == "__main__":
    app()
