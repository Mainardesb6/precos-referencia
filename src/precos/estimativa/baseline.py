"""Estimador baseline: estatistica robusta sobre o cluster de itens.

Decisoes de projeto e por que elas importam no parecer:

* **mediana, nao media** - distribuicao de preco homologado tem cauda longa a
  direita; a media sobe com um unico outlier e infla o preco de referencia.
* **corte por IQR antes de qualquer estatistica** - erro de digitacao
  (preco unitario lancado como total) e comum nos dados abertos.
* **ponderacao por recencia e por UF** - preco de 2 anos atras em outro estado
  informa menos que o do mes passado no mesmo estado.
* **abstencao explicita** - com menos de 3 observacoes uteis o sistema declara
  ``INSUFICIENTE`` em vez de devolver um numero. Essa e a diferenca entre
  ferramenta de apoio e chute automatizado.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd

from precos.dominio.modelos import (
    ClusterItem,
    Estimativa,
    Fonte,
    FonteEstimativa,
    NivelConfianca,
)
from precos.estimativa.indices import DeflatorConstante

log = logging.getLogger(__name__)

CENTAVO = Decimal("0.01")
# Precisao fina para preco unitario abaixo de R$ 1,00: a folha de papel custa
# R$ 0,0572, e arredondar para centavos antes de multiplicar pela embalagem
# introduz erro de varios por cento no preco da resma.
FRACAO = Decimal("0.000001")
MEIA_VIDA_MESES = 12.0
PESO_UF_DIFERENTE = 0.6
MAX_FONTES_RETORNADAS = 50


def _plural(quantidade: int, singular: str, plural: str) -> str:
    """Concorda o texto das ressalvas, que vao direto para a tela do usuario."""
    return f"{quantidade} {singular if quantidade == 1 else plural}"


def _arredondar(valor: float) -> Decimal:
    """Arredonda com precisao proporcional a ordem de grandeza do preco."""
    numero = Decimal(str(valor))
    casas = CENTAVO if abs(numero) >= 1 else FRACAO
    return numero.quantize(casas, rounding=ROUND_HALF_UP)


def peso_recencia(data_item: date, referencia: date, meia_vida: float = MEIA_VIDA_MESES) -> float:
    """Decaimento exponencial: peso 0.5 a cada ``meia_vida`` meses."""
    meses = max((referencia.year - data_item.year) * 12 + (referencia.month - data_item.month), 0)
    return float(0.5 ** (meses / meia_vida))


def mediana_ponderada(valores: np.ndarray, pesos: np.ndarray) -> float:
    """Mediana ponderada: valor onde o peso acumulado cruza metade do total."""
    ordem = np.argsort(valores)
    v, p = valores[ordem], pesos[ordem]
    acumulado = np.cumsum(p)
    if acumulado[-1] <= 0:
        return float(np.median(valores))
    corte = acumulado[-1] / 2.0
    return float(v[int(np.searchsorted(acumulado, corte))])


def cortar_outliers(valores: np.ndarray, fator: float = 1.5) -> np.ndarray:
    """Mascara booleana mantendo o que esta dentro da cerca de Tukey."""
    if len(valores) < 4:
        return np.ones(len(valores), dtype=bool)
    q1, q3 = np.percentile(valores, [25, 75])
    iqr = q3 - q1
    if iqr <= 0:
        return np.ones(len(valores), dtype=bool)
    return (valores >= q1 - fator * iqr) & (valores <= q3 + fator * iqr)


def winsorizar(valores: np.ndarray, inferior: float = 0.05, superior: float = 0.95) -> np.ndarray:
    if len(valores) < 3:
        return valores
    limite_inf, limite_sup = np.percentile(valores, [inferior * 100, superior * 100])
    return np.clip(valores, limite_inf, limite_sup)


class EstimadorRobusto:
    """Faixa de preco por estatistica robusta ponderada."""

    nome = "robusto_ponderado"

    def __init__(
        self,
        *,
        deflator: object | None = None,
        iqr_fator: float = 1.5,
        winsor_inferior: float = 0.05,
        winsor_superior: float = 0.95,
        janela_meses: int = 24,
        minimo_observacoes: int = 3,
    ) -> None:
        self.deflator = deflator or DeflatorConstante()
        self.iqr_fator = iqr_fator
        self.winsor_inferior = winsor_inferior
        self.winsor_superior = winsor_superior
        self.janela_meses = janela_meses
        self.minimo_observacoes = minimo_observacoes

    # ------------------------------------------------------------------ nucleo
    def estimar_de_quadro(
        self,
        consulta: str,
        itens: pd.DataFrame,
        *,
        cluster: ClusterItem | None = None,
        data_referencia: date | None = None,
        uf_alvo: str | None = None,
    ) -> Estimativa:
        """Estima a faixa de preco a partir dos itens de um cluster.

        ``itens`` deve conter ``preco_unitario_canonico``, ``data_resultado``,
        ``uf``, ``id_externo``, ``id_contratacao``, ``fonte`` e
        ``descricao_original``.
        """
        referencia = data_referencia or date.today()
        alertas: list[str] = []

        base = self._filtrar_janela(itens, referencia, alertas)
        if base.empty:
            return self._vazia(consulta, cluster, referencia, alertas, len(itens))

        precos_deflacionados = self._deflacionar(base, referencia)
        pesos = self._pesos(base, referencia, uf_alvo)

        mascara = cortar_outliers(precos_deflacionados, self.iqr_fator)
        removidos = int((~mascara).sum())
        if removidos:
            alertas.append(_plural(removidos, "observação descartada", "observações descartadas")
                + " por estar fora da cerca de Tukey (valor atípico)")

        valores = precos_deflacionados[mascara]
        pesos = pesos[mascara]
        restante = base.loc[mascara]

        if len(valores) < self.minimo_observacoes:
            alertas.append(
                "apenas "
                + _plural(len(valores), "observação utilizável", "observações utilizáveis")
                + f"; o mínimo exigido é {self.minimo_observacoes}"
            )
            return self._vazia(consulta, cluster, referencia, alertas, len(itens), len(valores))

        p25, mediana_simples, p75 = np.percentile(valores, [25, 50, 75])
        mediana = mediana_ponderada(valores, pesos)
        valores_wins = winsorizar(valores, self.winsor_inferior, self.winsor_superior)
        media_wins = float(np.average(valores_wins, weights=pesos))

        iqr = float(p75 - p25)
        desvio_relativo = float(iqr / mediana) if mediana > 0 else None

        # Intervalo de predicao empirico: percentis 10 e 90, nunca negativo.
        inferior, superior = np.percentile(valores, [10, 90])

        nivel = self._nivel(len(valores), desvio_relativo, cluster, restante, alertas)

        return Estimativa(
            consulta=consulta,
            id_cluster=cluster.id_cluster if cluster else None,
            rotulo_cluster=cluster.rotulo if cluster else None,
            unidade_canonica=self._unidade(restante),
            n_observacoes=len(itens),
            n_observacoes_apos_corte=len(valores),
            p25=_arredondar(float(p25)),
            mediana=_arredondar(mediana),
            p75=_arredondar(float(p75)),
            media_winsorizada=_arredondar(media_wins),
            desvio_relativo=round(desvio_relativo, 4) if desvio_relativo is not None else None,
            intervalo_inferior=_arredondar(max(float(inferior), 0.0)),
            intervalo_superior=_arredondar(float(superior)),
            nivel_confianca=nivel,
            data_referencia=referencia,
            fontes=self._fontes(restante, referencia, pesos),
            alertas=alertas,
        )

    # ------------------------------------------------------------------ apoio
    def _filtrar_janela(
        self, itens: pd.DataFrame, referencia: date, alertas: list[str]
    ) -> pd.DataFrame:
        if itens.empty:
            return itens
        quadro = itens.copy()
        quadro["data_resultado"] = pd.to_datetime(quadro["data_resultado"])
        limite = pd.Timestamp(referencia) - pd.DateOffset(months=self.janela_meses)
        dentro = quadro[quadro["data_resultado"] >= limite]

        if dentro.empty and not quadro.empty:
            alertas.append(
                f"nenhuma observação nos últimos {self.janela_meses} meses; "
                "usando todo o histórico disponível, com peso reduzido"
            )
            return quadro
        if len(dentro) < len(quadro):
            alertas.append(
                _plural(
                    len(quadro) - len(dentro),
                    "observação anterior",
                    "observações anteriores",
                )
                + f" à janela de {self.janela_meses} meses, com peso reduzido"
            )
        return dentro

    def _deflacionar(self, base: pd.DataFrame, referencia: date) -> np.ndarray:
        precos = base["preco_unitario_canonico"].astype(float).to_numpy()
        datas = pd.to_datetime(base["data_resultado"]).dt.date.to_numpy()
        fatores = np.array([self.deflator.fator(d, referencia) for d in datas], dtype=float)
        return precos * fatores

    def _pesos(self, base: pd.DataFrame, referencia: date, uf_alvo: str | None) -> np.ndarray:
        datas = pd.to_datetime(base["data_resultado"]).dt.date.to_numpy()
        pesos = np.array([peso_recencia(d, referencia) for d in datas], dtype=float)
        if uf_alvo and "uf" in base.columns:
            mesma_uf = (base["uf"].astype(str).str.upper() == uf_alvo.upper()).to_numpy()
            pesos = np.where(mesma_uf, pesos, pesos * PESO_UF_DIFERENTE)
        pesos[pesos <= 0] = 1e-6
        return pesos

    @staticmethod
    def _unidade(base: pd.DataFrame) -> str | None:
        if "unidade_canonica" not in base.columns:
            return None
        valores = base["unidade_canonica"].dropna()
        return str(valores.mode().iloc[0]) if not valores.empty else None

    def _nivel(
        self,
        n: int,
        desvio_relativo: float | None,
        cluster: ClusterItem | None,
        base: pd.DataFrame,
        alertas: list[str],
    ) -> NivelConfianca:
        if cluster is not None and cluster.coesao < 0.5:
            alertas.append(
                f"coesão do agrupamento baixa ({cluster.coesao:.2f}): "
                "os itens podem não ser equivalentes entre si"
            )
        if "uf" in base.columns and base["uf"].nunique(dropna=True) <= 1:
            alertas.append("todas as observações vêm de uma única UF")
        if "fornecedor_cnpj" in base.columns:
            fornecedores = base["fornecedor_cnpj"].nunique(dropna=True)
            if fornecedores == 1 and n >= 3:
                alertas.append("todas as observações vêm de um único fornecedor")

        dispersao = desvio_relativo if desvio_relativo is not None else math.inf
        if n >= 10 and dispersao <= 0.30:
            return NivelConfianca.ALTA
        if n >= 5 and dispersao <= 0.50:
            return NivelConfianca.MEDIA
        return NivelConfianca.BAIXA

    def _fontes(
        self, base: pd.DataFrame, referencia: date, pesos: np.ndarray
    ) -> list[FonteEstimativa]:
        fontes: list[FonteEstimativa] = []
        for posicao, (_, linha) in enumerate(base.iterrows()):
            if posicao >= MAX_FONTES_RETORNADAS:
                break
            data_item = pd.Timestamp(linha["data_resultado"]).date()
            preco = Decimal(str(round(float(linha["preco_unitario_canonico"]), 6)))
            fator = Decimal(str(self.deflator.fator(data_item, referencia)))
            fontes.append(
                FonteEstimativa(
                    id_externo=str(linha["id_externo"]),
                    id_contratacao=str(linha.get("id_contratacao", "")),
                    fonte=Fonte(str(linha.get("fonte", Fonte.SINTETICO.value))),
                    descricao=str(linha.get("descricao_original", "")),
                    preco_unitario=preco,
                    preco_deflacionado=(preco * fator).quantize(Decimal("0.0001")),
                    data_resultado=data_item,
                    uf=(str(linha["uf"]) if pd.notna(linha.get("uf")) else None),
                    peso=round(float(pesos[posicao]), 4),
                )
            )
        return fontes

    def _vazia(
        self,
        consulta: str,
        cluster: ClusterItem | None,
        referencia: date,
        alertas: list[str],
        n_total: int,
        n_apos: int = 0,
    ) -> Estimativa:
        return Estimativa(
            consulta=consulta,
            id_cluster=cluster.id_cluster if cluster else None,
            rotulo_cluster=cluster.rotulo if cluster else None,
            unidade_canonica=None,
            n_observacoes=n_total,
            n_observacoes_apos_corte=n_apos,
            p25=None,
            mediana=None,
            p75=None,
            media_winsorizada=None,
            nivel_confianca=NivelConfianca.INSUFICIENTE,
            data_referencia=referencia,
            alertas=alertas or ["nenhuma observação utilizável para esta consulta"],
        )

    # ---- porta Estimador ---------------------------------------------------
    def estimar(
        self,
        consulta: str,
        cluster: ClusterItem | None,
        itens: Sequence[object],
        data_referencia: date,
    ) -> Estimativa:  # pragma: no cover
        quadro = pd.DataFrame([i.model_dump() for i in itens])  # type: ignore[attr-defined]
        return self.estimar_de_quadro(
            consulta, quadro, cluster=cluster, data_referencia=data_referencia
        )
