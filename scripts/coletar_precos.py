#!/usr/bin/env python3
"""Coleta precos praticados por classe CATMAT, de forma retomavel.

    python scripts/coletar_precos.py                     # escopo de config/
    python scripts/coletar_precos.py --classes 7510,7930 # so estas
    python scripts/coletar_precos.py --meses 12          # historico menor
    python scripts/coletar_precos.py --retomar           # pula o ja coletado

A coleta e interrompivel por construcao: cada par (classe, mes) concluido vai
para a marca d'agua, e ``--retomar`` continua de onde parou. Em uma carga de
tres anos isso e a diferenca entre perder minutos e perder a tarde.
"""

from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import typer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from precos.catalogo.escopo import carregar_escopo  # noqa: E402
from precos.config import Config  # noqa: E402
from precos.dominio.modelos import Fonte  # noqa: E402
from precos.ingestao.bronze import gravar_bronze  # noqa: E402
from precos.ingestao.janelas import MarcaDagua, janelas_mensais  # noqa: E402
from precos.ingestao.precos_praticados import FontePrecosPraticados  # noqa: E402

app = typer.Typer(add_completion=False)
log = logging.getLogger("coleta")

ESCOPO_PADRAO = typer.Option(Path("config/classes.toml"), "--escopo")


@app.command()
def coletar(
    classes: str = typer.Option("", help="Codigos separados por virgula; vazio usa config"),
    meses: int = typer.Option(0, help="Meses de historico; 0 usa config"),
    escopo_arquivo: Path = ESCOPO_PADRAO,
    retomar: bool = typer.Option(True, help="Pular pares (classe, mes) ja coletados"),
    limite_janelas: int = typer.Option(0, help="Para teste: no maximo N janelas"),
    verboso: bool = typer.Option(False, "-v"),
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verboso else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    escopo = carregar_escopo(escopo_arquivo)
    codigos = [c.strip() for c in classes.split(",") if c.strip()] or escopo.codigos
    if not codigos:
        typer.secho(
            f"Nenhuma classe no escopo. Edite {escopo_arquivo} ou use --classes.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1)

    if meses:
        escopo = type(escopo)(
            classes=escopo.classes,
            meses_de_historico=meses,
            pausa_segundos=escopo.pausa_segundos,
            excluir_maior_desconto=escopo.excluir_maior_desconto,
        )

    inicio, fim = escopo.periodo()
    janelas = janelas_mensais(inicio, fim)
    if limite_janelas:
        janelas = sorted(janelas, key=lambda j: j.inicio, reverse=True)[:limite_janelas]

    config = Config()
    dados = Path(config.data_dir)
    marca = MarcaDagua(dados / "bronze" / "marca_dagua.json")

    pendentes = list(marca.pendentes(codigos, janelas)) if retomar else [
        (c, j) for j in sorted(janelas, key=lambda x: x.inicio, reverse=True) for c in codigos
    ]

    typer.secho(f"Escopo: {escopo.descrever()}", fg=typer.colors.CYAN)
    typer.secho(f"Classes: {', '.join(codigos)}", fg=typer.colors.CYAN)
    typer.secho(
        f"Pares (classe, mes) a coletar: {len(pendentes)} "
        f"de {len(codigos) * len(janelas)} | ja na base: {marca.total_registros()} registros",
        fg=typer.colors.CYAN,
    )
    if not pendentes:
        typer.secho("Nada pendente. Use --no-retomar para recoletar.", fg=typer.colors.GREEN)
        return

    total = 0
    hoje = datetime.now(UTC).date()
    try:
        total = _executar(escopo, pendentes, janelas, codigos, dados, marca, hoje)
    except (httpx.ConnectError, httpx.ProxyError, httpx.ConnectTimeout) as erro:
        typer.secho(
            "Nao foi possivel alcancar dadosabertos.compras.gov.br.",
            fg=typer.colors.RED,
        )
        typer.echo(
            "  Verifique a conexao. Se estiver atras de proxy ou de uma rede que\n"
            "  restringe saida, a coleta precisa rodar onde o host seja alcancavel\n"
            "  (sua maquina, ou o workflow de coleta no GitHub Actions).\n"
            f"  Detalhe: {type(erro).__name__}: {erro}"
        )
        raise typer.Exit(2) from erro

    typer.secho(f"Total nesta execucao: {total} registro(s)", fg=typer.colors.GREEN)
    typer.echo("Proximo passo: python scripts/rodar_pipeline.py")


def _executar(escopo, pendentes, janelas, codigos, dados, marca, hoje) -> int:
    total = 0
    with FontePrecosPraticados(
        pausa_segundos=escopo.pausa_segundos,
        excluir_maior_desconto=escopo.excluir_maior_desconto,
    ) as fonte:
        for ordem, (classe, janela) in enumerate(pendentes, start=1):
            antes = fonte.resumo.registros
            itens = list(fonte.coletar_classe(classe, janela))
            if itens:
                gravar_bronze(itens, dados / "bronze", Fonte.COMPRAS_GOV, referencia=hoje)
            coletados = fonte.resumo.registros - antes
            total += coletados
            marca.concluir(classe, janela, coletados)
            marca.gravar()  # a cada par: morrer no meio nao pode custar o lote
            typer.echo(
                f"[{ordem:>4}/{len(pendentes)}] classe {classe} {janela} "
                f"-> {coletados} registro(s)"
            )

        typer.secho(f"\n{fonte.resumo}", fg=typer.colors.GREEN)
        if fonte.resumo.falhas:
            typer.secho(
                f"{len(fonte.resumo.falhas)} falha(s); "
                f"rode de novo com --retomar para tentar o que faltou",
                fg=typer.colors.YELLOW,
            )
            for falha in fonte.resumo.falhas[:10]:
                typer.echo(f"  - {falha}")

    return total


if __name__ == "__main__":
    app()
