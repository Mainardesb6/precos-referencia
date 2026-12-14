"""Janelas de coleta e marca d'agua.

Uma carga de tres anos por dezenas de classes nao cabe em uma requisicao nem
em uma execucao. Este modulo quebra o periodo em janelas mensais e guarda o
que ja foi coletado, para que a coleta seja **retomavel**: interrompida no
meio, a proxima execucao continua de onde parou em vez de recomecar.

A granularidade e (classe, janela). Fina o bastante para que uma falha custe
pouco, grossa o bastante para que o arquivo de marca d'agua nao vire um banco
de dados por conta propria.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

log = logging.getLogger(__name__)

VERSAO_MARCA = 1


@dataclass(frozen=True, slots=True)
class Janela:
    """Intervalo fechado de datas de compra."""

    inicio: date
    fim: date

    @property
    def chave(self) -> str:
        return f"{self.inicio.isoformat()}_{self.fim.isoformat()}"

    def __str__(self) -> str:
        return f"{self.inicio:%Y-%m}"


def _ultimo_dia(ano: int, mes: int) -> int:
    if mes == 12:
        return 31
    proximo = date(ano, mes + 1, 1)
    return (proximo.toordinal() - 1) - date(ano, mes, 1).toordinal() + 1


def janelas_mensais(inicio: date, fim: date) -> list[Janela]:
    """Quebra o periodo em janelas de um mes civil, inclusive nas pontas."""
    if inicio > fim:
        raise ValueError("inicio posterior ao fim")

    janelas: list[Janela] = []
    ano, mes = inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        primeiro = date(ano, mes, 1)
        ultimo = date(ano, mes, _ultimo_dia(ano, mes))
        janelas.append(Janela(inicio=max(primeiro, inicio), fim=min(ultimo, fim)))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return janelas


class MarcaDagua:
    """Registro do que ja foi coletado, em JSON ao lado da camada bronze.

    Propositalmente simples e legivel: em caso de duvida sobre a procedencia
    de um numero, abre-se o arquivo e le-se. Um banco embutido aqui tornaria a
    proveniencia opaca justo onde ela mais importa.
    """

    def __init__(self, caminho: Path) -> None:
        self.caminho = caminho
        self._dados: dict[str, dict] = {"versao": VERSAO_MARCA, "concluidas": {}}
        if caminho.exists():
            try:
                carregado = json.loads(caminho.read_text(encoding="utf-8"))
                if carregado.get("versao") == VERSAO_MARCA:
                    self._dados = carregado
                else:
                    log.warning(
                        "marca d'agua em versao %s (esperada %s): recomecando",
                        carregado.get("versao"),
                        VERSAO_MARCA,
                    )
            except json.JSONDecodeError:
                log.warning("marca d'agua ilegivel em %s: recomecando", caminho)

    @staticmethod
    def _id(escopo: str, janela: Janela) -> str:
        return f"{escopo}|{janela.chave}"

    def concluida(self, escopo: str, janela: Janela) -> bool:
        return self._id(escopo, janela) in self._dados["concluidas"]

    def registros_de(self, escopo: str, janela: Janela) -> int:
        entrada = self._dados["concluidas"].get(self._id(escopo, janela))
        return int(entrada["registros"]) if entrada else 0

    def concluir(self, escopo: str, janela: Janela, registros: int) -> None:
        self._dados["concluidas"][self._id(escopo, janela)] = {
            "registros": registros,
            "em": datetime.now(UTC).isoformat(timespec="seconds"),
        }

    def total_registros(self) -> int:
        return sum(int(e["registros"]) for e in self._dados["concluidas"].values())

    def gravar(self) -> None:
        """Grava de forma atomica: a coleta pode morrer no meio da escrita."""
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.caminho.with_suffix(".tmp")
        temporario.write_text(
            json.dumps(self._dados, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporario.replace(self.caminho)

    def pendentes(self, escopos: list[str], janelas: list[Janela]) -> Iterator[tuple[str, Janela]]:
        """Pares (escopo, janela) que faltam, do mais recente para o mais antigo.

        A ordem nao e capricho: numa coleta longa e interrompida, o que ja
        serve para consultar e o periodo recente.
        """
        for janela in sorted(janelas, key=lambda j: j.inicio, reverse=True):
            for escopo in escopos:
                if not self.concluida(escopo, janela):
                    yield escopo, janela
