"""Testes da normalizacao de texto, unidade e embalagem."""

from decimal import Decimal

import pytest

from precos.transformacao.normalizacao import (
    extrair_fator_embalagem,
    limpar,
    normalizar_item,
    radicalizar,
    unidade_canonica,
)


@pytest.mark.parametrize(
    ("descricao", "esperado"),
    [
        ("LUVA PROCEDIMENTO TAM M, CX C/ 100 UN", 100.0),
        ("caixa com 50 unidades", 50.0),
        ("PAPEL SULFITE A-4 RESMA 500 FOLHAS", 500.0),
        ("FARDO 1000 FOLHAS", 1000.0),
        ("CADEIRA GIRATORIA COM BRACOS", 1.0),
    ],
)
def test_fator_embalagem_contavel(descricao: str, esperado: float) -> None:
    assert extrair_fator_embalagem(limpar(descricao)) == esperado


@pytest.mark.parametrize(
    "descricao",
    [
        "CAFE TORRADO E MOIDO, EMBALAGEM 500G",
        "Cafe em po pct 500 gramas",
        "DETERGENTE NEUTRO FRASCO 500ML",
        "CIMENTO PORTLAND, SACO 50 KG",
        "TINTA ACRILICA LATA 18 LITROS",
    ],
)
def test_massa_e_volume_nao_sao_quantidade(descricao: str) -> None:
    """Regressao do maior erro de normalizacao encontrado na calibracao.

    "embalagem 500 g" nao significa 500 itens; tratar como quantidade dividia o
    preco por 500 e destruia a comparabilidade.
    """
    assert extrair_fator_embalagem(limpar(descricao)) == 1.0


def test_preco_canonico_divide_pela_embalagem() -> None:
    resultado = normalizar_item("LUVA PROC. TAM M CX C/ 100 UN", "CAIXA", Decimal("45.00"))
    assert resultado.fator_embalagem == 100.0
    assert resultado.preco_canonico == Decimal("0.450000")


def test_variantes_do_mesmo_item_convergem() -> None:
    a = normalizar_item("CX C/ 100 UN LUVA PROCEDIMENTO TAM M", "CAIXA", Decimal("45"))
    b = normalizar_item(
        "luva de procedimento media, caixa com 100 unidades", "cx", Decimal("48")
    )
    comuns = set(a.tokens) & set(b.tokens)
    assert {"luv", "caix", "procediment"} <= comuns


def test_unidade_inferida_do_texto_quando_ausente() -> None:
    assert unidade_canonica(None, limpar("papel a4 resma 500 folhas")) == "resma"


@pytest.mark.parametrize(
    ("palavra", "radical"),
    [("folhas", "folh"), ("folha", "folh"), ("media", "medi"), ("medio", "medi")],
)
def test_radicalizacao_dobra_genero_e_plural(palavra: str, radical: str) -> None:
    assert radicalizar(palavra) == radical


def test_abreviacao_ambigua_so_expande_apos_tamanho() -> None:
    # "g" depois de "tamanho" e "grande"; sozinho pode ser grama.
    assert "grand" in normalizar_item("LUVA TAMANHO G", "UNIDADE", Decimal("1")).tokens
    assert "grand" not in normalizar_item("CAFE 500 G PACOTE", "PACOTE", Decimal("1")).tokens
