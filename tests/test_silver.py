"""Testes da camada silver e do relatorio de qualidade."""

from decimal import Decimal

import pandas as pd

from precos.transformacao.silver import COLUNAS_SILVER, construir_silver, metricas_qualidade


def test_silver_preserva_esquema_e_normaliza(bronze: pd.DataFrame) -> None:
    silver, relatorio = construir_silver(bronze)
    assert list(silver.columns) == COLUNAS_SILVER
    assert relatorio.total_entrada == len(bronze)
    assert relatorio.total_saida == len(silver)
    assert (silver["preco_unitario_canonico"] < silver["preco_unitario"]).all()


def test_descarta_preco_fora_de_faixa(bronze: pd.DataFrame) -> None:
    quadro = bronze.copy()
    quadro.loc[0, "preco_unitario"] = 0.0
    _, relatorio = construir_silver(quadro, preco_minimo=Decimal("0.01"))
    assert relatorio.descartes.get("preco_fora_de_faixa") == 1


def test_descarta_duplicata_logica(bronze: pd.DataFrame) -> None:
    duplicado = pd.concat([bronze, bronze.iloc[[0]].assign(id_externo="outro-id")])
    _, relatorio = construir_silver(duplicado)
    assert relatorio.descartes.get("duplicata_logica") == 1


def test_bronze_vazio_nao_quebra() -> None:
    silver, relatorio = construir_silver(pd.DataFrame())
    assert silver.empty
    assert relatorio.taxa_aproveitamento == 0.0


def test_metricas_de_qualidade(silver: pd.DataFrame) -> None:
    metricas = metricas_qualidade(silver)
    assert metricas["registros"] == len(silver)
    assert 0.0 <= metricas["cobertura_unidade"] <= 1.0
    assert metricas["razao_descricoes_por_registro"] <= 1.0
