"""Fixtures compartilhadas pelos testes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from precos.dominio.modelos import Fonte, ItemContratado


@pytest.fixture
def itens_brutos() -> list[ItemContratado]:
    """Pequeno conjunto com variantes do mesmo item e um item distinto."""
    base = date(2026, 1, 15)
    descricoes = [
        ("LUVA PROCEDIMENTO NAO CIRURGICA TAM M, CX C/ 100 UN", "CAIXA", "46.00"),
        ("Luva de procedimento em latex, tamanho M, caixa com 100 unidades", "CX", "47.50"),
        ("luva proced. descartavel tam M cx 100un", None, "44.80"),
        ("LUVA PARA PROCEDIMENTO, LATEX, TAMANHO M, EMBALAGEM 100 UNIDADES", "CAIXA", "45.90"),
        ("PAPEL SULFITE A-4 75 G/M2 RESMA 500 FOLHAS", "RESMA", "24.50"),
        ("Papel A4 branco 75g, resma c/ 500 fl", "RESMA", "25.10"),
        ("papel sulfite branco a4 75 gramas resma 500 folhas", None, "23.90"),
    ]
    itens = []
    for posicao, (descricao, unidade, preco) in enumerate(descricoes):
        itens.append(
            ItemContratado(
                id_externo=f"sintetico:C{posicao}:1",
                fonte=Fonte.SINTETICO,
                id_contratacao=f"C{posicao}",
                descricao=descricao,
                codigo_catalogo="150001" if "LUVA" in descricao.upper() else None,
                grupo_catalogo="1500",
                unidade_medida=unidade,
                quantidade=100.0,
                preco_unitario=Decimal(preco),
                data_resultado=base + timedelta(days=posicao * 20),
                uf="PR" if posicao % 2 == 0 else "SP",
                orgao_cnpj=f"1111111100019{posicao}",
                orgao_nome="Orgao Teste",
                modalidade="Pregao Eletronico",
                fornecedor_cnpj=f"2222222200018{posicao}",
            )
        )
    return itens


@pytest.fixture
def bronze(itens_brutos: list[ItemContratado]) -> pd.DataFrame:
    quadro = pd.DataFrame([i.model_dump(mode="json") for i in itens_brutos])
    quadro["preco_unitario"] = quadro["preco_unitario"].astype(float)
    quadro["data_resultado"] = pd.to_datetime(quadro["data_resultado"]).dt.date
    return quadro


@pytest.fixture
def silver(bronze: pd.DataFrame) -> pd.DataFrame:
    from precos.transformacao.silver import construir_silver

    quadro, _ = construir_silver(bronze)
    return quadro
