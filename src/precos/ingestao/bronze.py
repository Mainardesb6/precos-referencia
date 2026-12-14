"""Camada bronze: persiste o que veio da fonte, sem transformar.

Regra da camada: nada de limpeza aqui. Se a normalizacao mudar, reprocessa-se
o bronze sem precisar bater de novo nas APIs - o que importa para
reprodutibilidade do trabalho academico e para nao sobrecarregar servicos
publicos.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from precos.dominio.modelos import Fonte, ItemContratado

log = logging.getLogger(__name__)


def gravar_bronze(
    itens: Iterable[ItemContratado],
    diretorio: Path,
    fonte: Fonte,
    *,
    referencia: date | None = None,
    lote: int = 50_000,
) -> list[Path]:
    """Grava itens em Parquet particionado por fonte e data de ingestao."""
    referencia = referencia or datetime.now(UTC).date()
    destino = diretorio / f"fonte={fonte.value}" / f"ingestao={referencia.isoformat()}"
    destino.mkdir(parents=True, exist_ok=True)

    escritos: list[Path] = []
    acumulado: list[dict] = []
    parte = 0

    def _descarregar() -> None:
        nonlocal acumulado, parte
        if not acumulado:
            return
        caminho = destino / f"parte-{parte:05d}.parquet"
        quadro = pd.DataFrame(acumulado)
        quadro["preco_unitario"] = quadro["preco_unitario"].astype(float)
        quadro.to_parquet(caminho, index=False)
        escritos.append(caminho)
        log.info("bronze: %s registros em %s", len(acumulado), caminho)
        acumulado = []
        parte += 1

    for item in itens:
        acumulado.append(item.model_dump(mode="json"))
        if len(acumulado) >= lote:
            _descarregar()
    _descarregar()

    return escritos


def ler_bronze(diretorio: Path) -> pd.DataFrame:
    """Le todas as particoes bronze em um unico DataFrame."""
    arquivos = sorted(diretorio.rglob("*.parquet"))
    if not arquivos:
        return pd.DataFrame()
    quadros = [pd.read_parquet(a) for a in arquivos]
    quadro = pd.concat(quadros, ignore_index=True)
    quadro["data_resultado"] = pd.to_datetime(quadro["data_resultado"]).dt.date
    return quadro
