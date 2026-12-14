"""Teste de integracao do backtesting temporal."""

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from precos.avaliacao.backtest import rodar_backtest
from precos.dominio.modelos import Fonte, ItemContratado
from precos.transformacao.silver import construir_silver


@pytest.fixture
def silver_longo() -> pd.DataFrame:
    """Serie de 24 meses com dois itens distintos e variantes de descricao."""
    gerador = np.random.default_rng(3)
    variantes = {
        "150001": [
            "LUVA PROCEDIMENTO NAO CIRURGICA TAM M, CX C/ 100 UN",
            "Luva de procedimento latex tamanho M caixa com 100 unidades",
            "luva proced. descartavel tam M cx 100un",
        ],
        "150002": [
            "PAPEL SULFITE A-4 75 G/M2 RESMA 500 FOLHAS",
            "Papel A4 branco 75g, resma c/ 500 fl",
            "papel sulfite a4 75 gramas resma 500 folhas",
        ],
    }
    precos = {"150001": 45.0, "150002": 24.5}
    inicio = date(2025, 1, 1)

    registros = []
    for dia in range(0, 700, 4):
        data = inicio + timedelta(days=dia)
        for codigo, descricoes in variantes.items():
            descricao = descricoes[int(gerador.integers(0, len(descricoes)))]
            preco = precos[codigo] * (1 + 0.004 * (dia / 30)) * float(gerador.lognormal(0, 0.06))
            registros.append(
                ItemContratado(
                    id_externo=f"sintetico:{codigo}:{dia}",
                    fonte=Fonte.SINTETICO,
                    id_contratacao=f"C{dia}",
                    descricao=descricao,
                    codigo_catalogo=codigo if gerador.random() > 0.2 else None,
                    grupo_catalogo=codigo[:4],
                    unidade_medida="CAIXA" if codigo == "150001" else "RESMA",
                    quantidade=100.0,
                    preco_unitario=Decimal(str(round(preco, 4))),
                    data_resultado=data,
                    uf="PR",
                    orgao_cnpj="11111111000199",
                    modalidade="Pregao Eletronico",
                    fornecedor_cnpj=f"2222222200018{dia % 5}",
                )
            )

    bronze = pd.DataFrame([r.model_dump(mode="json") for r in registros])
    bronze["preco_unitario"] = bronze["preco_unitario"].astype(float)
    silver, _ = construir_silver(bronze)
    return silver


def test_backtest_compara_os_dois_estimadores(silver_longo: pd.DataFrame) -> None:
    resultado = rodar_backtest(
        silver_longo, n_cortes=2, horizonte_meses=3, max_itens_teste=60, semente=7
    )
    estimadores = set(resultado.por_estimador["estimador"])
    assert estimadores == {"cluster_robusto", "mediana_catalogo"}
    assert len(resultado.cortes) == 2
    assert not resultado.previsoes.empty


def test_estimador_por_cluster_abstem_menos(silver_longo: pd.DataFrame) -> None:
    """Hipotese central do trabalho: agrupar texto cobre mais casos que o codigo."""
    resultado = rodar_backtest(
        silver_longo, n_cortes=2, horizonte_meses=3, max_itens_teste=60, semente=7
    )
    tabela = resultado.por_estimador.set_index("estimador")
    assert (
        tabela.loc["cluster_robusto", "taxa_abstencao"]
        <= tabela.loc["mediana_catalogo", "taxa_abstencao"]
    )


def test_erro_relativo_fica_em_faixa_plausivel(silver_longo: pd.DataFrame) -> None:
    resultado = rodar_backtest(
        silver_longo, n_cortes=2, horizonte_meses=3, max_itens_teste=60, semente=7
    )
    tabela = resultado.por_estimador_alvo_limpo.set_index("estimador")
    assert tabela.loc["cluster_robusto", "mediana_erro_pct"] < 0.20


def test_historico_curto_e_recusado() -> None:
    curto = pd.DataFrame(
        {
            "id_externo": ["a"],
            "descricao_original": ["item"],
            "descricao_normalizada": ["item"],
            "preco_unitario_canonico": [1.0],
            "data_resultado": pd.to_datetime(["2026-01-01"]),
            "codigo_catalogo": ["1"],
            "grupo_catalogo": ["1"],
            "unidade_canonica": ["unidade"],
            "uf": ["PR"],
        }
    )
    with pytest.raises(ValueError, match="historico curto"):
        rodar_backtest(curto, n_cortes=2, horizonte_meses=3)
