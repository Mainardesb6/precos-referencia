"""Testes das metricas de avaliacao."""

import numpy as np
import pytest

from precos.avaliacao.agrupamento_metricas import metricas_pares
from precos.avaliacao.metricas import cobertura_intervalo, mape, resumo, vies, wmape


def test_mape_e_wmape_diferem_com_escalas_distintas() -> None:
    real = np.array([1.0, 1000.0])
    previsto = np.array([2.0, 1010.0])
    assert mape(real, previsto) == pytest.approx(0.505, abs=1e-3)
    assert wmape(real, previsto) == pytest.approx(0.011, abs=1e-3)


def test_vies_tem_sinal() -> None:
    real = np.array([10.0, 10.0])
    assert vies(real, np.array([11.0, 11.0])) == pytest.approx(0.1)
    assert vies(real, np.array([9.0, 9.0])) == pytest.approx(-0.1)


def test_cobertura_do_intervalo() -> None:
    real = np.array([5.0, 15.0, 25.0])
    inferior = np.array([0.0, 10.0, 30.0])
    superior = np.array([10.0, 20.0, 40.0])
    assert cobertura_intervalo(real, inferior, superior) == pytest.approx(2 / 3)


def test_resumo_ignora_valores_invalidos() -> None:
    real = np.array([10.0, 0.0, np.nan])
    previsto = np.array([11.0, 5.0, 5.0])
    assert resumo(real, previsto)["n"] == 1.0


def test_agrupamento_perfeito_tem_f1_um() -> None:
    metricas = metricas_pares(["a", "a", "b", "b"], ["1", "1", "2", "2"])
    assert metricas["f1_pares"] == pytest.approx(1.0)
    assert metricas["rand_ajustado"] == pytest.approx(1.0)


def test_fragmentacao_derruba_recall_mas_nao_a_precisao() -> None:
    # Cada item em seu proprio cluster: nao junta nada errado, mas perde tudo.
    metricas = metricas_pares(["a", "a", "a", "a"], ["1", "2", "3", "4"])
    assert metricas["recall_pares"] == pytest.approx(0.0)
    assert np.isnan(metricas["precisao_pares"])


def test_juncao_indevida_derruba_a_precisao() -> None:
    metricas = metricas_pares(["a", "a", "b", "b"], ["1", "1", "1", "1"])
    assert metricas["recall_pares"] == pytest.approx(1.0)
    assert metricas["precisao_pares"] < 1.0
