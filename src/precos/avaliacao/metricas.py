"""Metricas de avaliacao da estimativa de preco.

MAPE puro e enganoso em preco: um erro de R$ 0,02 em item de R$ 0,05 vira 40%,
enquanto R$ 500 em item de R$ 50.000 vira 1%. Por isso reportamos o conjunto:
MAPE (sensivel a itens baratos), WMAPE ponderado pelo valor (reflete impacto
financeiro), mediana do erro percentual (robusta) e vies (super ou
subestimacao sistematica).
"""

from __future__ import annotations

import numpy as np


def _validar(real: np.ndarray, previsto: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    real = np.asarray(real, dtype=float)
    previsto = np.asarray(previsto, dtype=float)
    if real.shape != previsto.shape:
        raise ValueError("real e previsto devem ter o mesmo tamanho")
    valido = np.isfinite(real) & np.isfinite(previsto) & (real > 0)
    return real[valido], previsto[valido]


def mae(real: np.ndarray, previsto: np.ndarray) -> float:
    r, p = _validar(real, previsto)
    return float(np.mean(np.abs(r - p))) if len(r) else float("nan")


def mape(real: np.ndarray, previsto: np.ndarray) -> float:
    """Erro percentual absoluto medio."""
    r, p = _validar(real, previsto)
    return float(np.mean(np.abs(r - p) / r)) if len(r) else float("nan")


def wmape(real: np.ndarray, previsto: np.ndarray) -> float:
    """MAPE ponderado pelo valor: mede impacto financeiro do erro."""
    r, p = _validar(real, previsto)
    return float(np.sum(np.abs(r - p)) / np.sum(r)) if len(r) and np.sum(r) > 0 else float("nan")


def mediana_erro_percentual(real: np.ndarray, previsto: np.ndarray) -> float:
    r, p = _validar(real, previsto)
    return float(np.median(np.abs(r - p) / r)) if len(r) else float("nan")


def vies(real: np.ndarray, previsto: np.ndarray) -> float:
    """Erro percentual medio com sinal: positivo = superestimacao.

    Em pesquisa de precos, superestimar sistematicamente significa autorizar
    gasto acima do mercado; subestimar significa licitacao deserta. O sinal
    importa tanto quanto a magnitude.
    """
    r, p = _validar(real, previsto)
    return float(np.mean((p - r) / r)) if len(r) else float("nan")


def erro_log(real: np.ndarray, previsto: np.ndarray) -> float:
    """RMSE no espaco logaritmico: trata erro relativo simetricamente."""
    r, p = _validar(real, previsto)
    if not len(r):
        return float("nan")
    p = np.clip(p, 1e-9, None)
    return float(np.sqrt(np.mean((np.log(p) - np.log(r)) ** 2)))


def cobertura_intervalo(
    real: np.ndarray, inferior: np.ndarray, superior: np.ndarray
) -> float:
    """Fracao dos precos reais que cairam dentro do intervalo previsto.

    Um intervalo P10-P90 bem calibrado deve cobrir perto de 80% dos casos.
    Cobertura muito acima indica intervalo largo e inutil para decisao.
    """
    real = np.asarray(real, dtype=float)
    inferior = np.asarray(inferior, dtype=float)
    superior = np.asarray(superior, dtype=float)
    valido = np.isfinite(real) & np.isfinite(inferior) & np.isfinite(superior)
    if not valido.any():
        return float("nan")
    dentro = (real[valido] >= inferior[valido]) & (real[valido] <= superior[valido])
    return float(np.mean(dentro))


def resumo(
    real: np.ndarray,
    previsto: np.ndarray,
    inferior: np.ndarray | None = None,
    superior: np.ndarray | None = None,
) -> dict[str, float]:
    resultado = {
        "n": float(len(_validar(real, previsto)[0])),
        "mae": mae(real, previsto),
        "mape": mape(real, previsto),
        "wmape": wmape(real, previsto),
        "mediana_erro_pct": mediana_erro_percentual(real, previsto),
        "vies": vies(real, previsto),
        "rmse_log": erro_log(real, previsto),
    }
    if inferior is not None and superior is not None:
        resultado["cobertura_intervalo"] = cobertura_intervalo(real, inferior, superior)
    return resultado
