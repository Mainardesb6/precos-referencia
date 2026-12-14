"""Leitura do escopo da coleta declarado em ``config/classes.toml``.

O escopo e configuracao, nao codigo: mudar as classes coletadas nao deveria
exigir editar modulo nenhum. E e versionado junto com a base, para que daqui a
um ano ainda se saiba o que entrou nela e o que ficou de fora - que e metade
da resposta quando um numero parece estranho.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

PADRAO = Path("config/classes.toml")

MESES_PADRAO = 36
PAUSA_PADRAO = 0.25


@dataclass(frozen=True, slots=True)
class ClasseEscolhida:
    codigo: str
    nome: str = ""

    def __str__(self) -> str:
        return f"{self.codigo} {self.nome}".strip()


@dataclass(frozen=True, slots=True)
class Escopo:
    classes: tuple[ClasseEscolhida, ...] = field(default_factory=tuple)
    meses_de_historico: int = MESES_PADRAO
    pausa_segundos: float = PAUSA_PADRAO
    excluir_maior_desconto: bool = True

    @property
    def codigos(self) -> list[str]:
        return [c.codigo for c in self.classes]

    def periodo(self, hoje: date | None = None) -> tuple[date, date]:
        """Intervalo de datas de compra a coletar."""
        fim = hoje or date.today()
        # Aproximacao de mes por 30 dias: a janela e depois recortada em meses
        # civis, entao a borda nao importa - importa cobrir o periodo inteiro.
        inicio = fim - timedelta(days=30 * self.meses_de_historico)
        return inicio, fim

    def descrever(self) -> str:
        inicio, fim = self.periodo()
        return (
            f"{len(self.classes)} classe(s), "
            f"{self.meses_de_historico} meses ({inicio:%Y-%m} a {fim:%Y-%m}), "
            f"pausa de {self.pausa_segundos}s"
        )


def carregar_escopo(caminho: Path | str = PADRAO) -> Escopo:
    """Le o escopo do TOML. Arquivo ausente vira escopo vazio, nao excecao."""
    caminho = Path(caminho)
    if not caminho.exists():
        return Escopo()

    dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    coleta = dados.get("coleta", {})
    classes = tuple(
        ClasseEscolhida(codigo=str(c["codigo"]), nome=str(c.get("nome", "")))
        for c in dados.get("classes", [])
        if c.get("codigo")
    )
    return Escopo(
        classes=classes,
        meses_de_historico=int(coleta.get("meses_de_historico", MESES_PADRAO)),
        pausa_segundos=float(coleta.get("pausa_segundos", PAUSA_PADRAO)),
        excluir_maior_desconto=bool(coleta.get("excluir_maior_desconto", True)),
    )
