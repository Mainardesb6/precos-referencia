"""Testes do estimador robusto, do deflator e da abstencao."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from precos.dominio.modelos import NivelConfianca
from precos.estimativa.baseline import (
    EstimadorRobusto,
    cortar_outliers,
    mediana_ponderada,
    peso_recencia,
    winsorizar,
)
from precos.estimativa.indices import DeflatorConstante


def _quadro(precos: list[float], *, uf: str = "PR", ano: int = 2026) -> pd.DataFrame:
    n = len(precos)
    return pd.DataFrame(
        {
            "id_externo": [f"i{i}" for i in range(n)],
            "id_contratacao": [f"c{i}" for i in range(n)],
            "fonte": ["sintetico"] * n,
            "descricao_original": ["Item de teste"] * n,
            "preco_unitario_canonico": precos,
            "data_resultado": pd.to_datetime(
                [f"{ano}-{(i % 12) + 1:02d}-10" for i in range(n)]
            ),
            "uf": [uf] * n,
            "unidade_canonica": ["unidade"] * n,
            "fornecedor_cnpj": [f"f{i % 4}" for i in range(n)],
        }
    )


def test_corta_outlier_por_iqr() -> None:
    valores = np.array([10.0, 10.5, 11.0, 10.2, 1000.0])
    assert cortar_outliers(valores).tolist() == [True, True, True, True, False]


def test_winsorizacao_limita_extremos() -> None:
    valores = np.array([1.0, 10.0, 10.0, 10.0, 100.0])
    resultado = winsorizar(valores, 0.1, 0.9)
    assert resultado.max() < 100.0
    assert resultado.min() > 1.0


def test_mediana_ponderada_segue_o_peso() -> None:
    valores = np.array([10.0, 20.0, 30.0])
    assert mediana_ponderada(valores, np.array([1.0, 1.0, 1.0])) == 20.0
    assert mediana_ponderada(valores, np.array([10.0, 1.0, 1.0])) == 10.0


def test_peso_recencia_cai_pela_metade_na_meia_vida() -> None:
    assert peso_recencia(date(2026, 1, 1), date(2026, 1, 1)) == 1.0
    assert peso_recencia(date(2025, 1, 1), date(2026, 1, 1)) == pytest.approx(0.5)


def test_deflator_constante_capitaliza_ao_mes() -> None:
    fator = DeflatorConstante(0.10).fator(date(2025, 1, 1), date(2026, 1, 1))
    assert fator == pytest.approx(1.10, abs=1e-6)


def test_abstem_com_poucas_observacoes() -> None:
    estimativa = EstimadorRobusto(minimo_observacoes=3).estimar_de_quadro(
        "item", _quadro([10.0, 10.5]), data_referencia=date(2026, 12, 1)
    )
    assert estimativa.nivel_confianca is NivelConfianca.INSUFICIENTE
    assert not estimativa.utilizavel
    assert estimativa.mediana is None


def test_quadro_vazio_resulta_em_abstencao() -> None:
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([]), data_referencia=date(2026, 12, 1)
    )
    assert estimativa.nivel_confianca is NivelConfianca.INSUFICIENTE


def test_outlier_nao_contamina_a_mediana() -> None:
    precos = [10.0] * 12 + [5000.0]
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro(precos), data_referencia=date(2026, 12, 1)
    )
    assert estimativa.n_observacoes_apos_corte == 12
    assert float(estimativa.mediana) < 20.0


def test_confianca_alta_exige_volume_e_baixa_dispersao() -> None:
    estavel = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([10.0 + i * 0.05 for i in range(14)]), data_referencia=date(2026, 12, 1)
    )
    assert estavel.nivel_confianca is NivelConfianca.ALTA

    disperso = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([1.0, 2.0, 5.0, 9.0, 14.0, 22.0]), data_referencia=date(2026, 12, 1)
    )
    assert disperso.nivel_confianca is NivelConfianca.BAIXA


def test_alerta_quando_ha_uma_unica_uf() -> None:
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([10.0] * 8), data_referencia=date(2026, 12, 1)
    )
    assert any("única UF" in a for a in estimativa.alertas)


def test_fontes_sao_rastreaveis() -> None:
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([10.0 + i * 0.1 for i in range(10)]), data_referencia=date(2026, 12, 1)
    )
    assert len(estimativa.fontes) == estimativa.n_observacoes_apos_corte
    assert all(f.id_contratacao for f in estimativa.fontes)
    assert all(f.preco_deflacionado >= f.preco_unitario for f in estimativa.fontes)


def test_precisao_fina_para_preco_abaixo_de_um_real() -> None:
    """Arredondar centavos antes de multiplicar pela embalagem distorce o total.

    Com preco unitario de centesimos de real, duas casas decimais embutem erro
    de varios por cento ao converter de volta para a embalagem.
    """
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([0.0564] * 8), data_referencia=date(2026, 12, 1)
    )
    casas = -estimativa.mediana.as_tuple().exponent
    assert casas == 6
    assert float(estimativa.mediana) == pytest.approx(0.0564, abs=0.005)


def test_preco_acima_de_um_real_fica_em_centavos() -> None:
    estimativa = EstimadorRobusto().estimar_de_quadro(
        "item", _quadro([24.3077] * 8), data_referencia=date(2026, 12, 1)
    )
    assert -estimativa.mediana.as_tuple().exponent == 2
