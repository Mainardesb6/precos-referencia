"""Testes da camada de consulta em DuckDB."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from precos.armazenamento.duck import BasePrecos, Recorte
from precos.dominio.modelos import Fonte, ItemContratado, TipoCatalogo
from precos.ingestao.bronze import gravar_bronze


def item(
    i: int,
    preco: float,
    *,
    catalogo: str = "150681",
    criterio: str = "Menor Preço",
    mes: int = 1,
    uf: str = "PR",
) -> ItemContratado:
    return ItemContratado(
        id_externo=f"cg:c{i}:1",
        fonte=Fonte.COMPRAS_GOV,
        id_contratacao=f"c{i}",
        descricao="PAPEL SULFITE A4 75G RESMA 500 FOLHAS",
        codigo_catalogo=catalogo,
        tipo_catalogo=TipoCatalogo.MATERIAL,
        preco_unitario=Decimal(str(preco)),
        data_resultado=date(2026, mes, 10),
        uf=uf,
        codigo_classe="7510",
        nome_classe="ARTIGOS PARA ESCRITORIO",
        codigo_pdm="3741",
        unidade_fornecimento="RS",
        capacidade_unidade_fornecimento="500",
        criterio_julgamento=criterio,
        fornecedor_cnpj=f"1122233300018{i % 3}",
    )


@pytest.fixture
def base(tmp_path) -> BasePrecos:
    itens = [item(i, 28 + i * 0.1, mes=(i % 6) + 1) for i in range(60)]
    itens += [item(100 + i, 30.0, catalogo="999999") for i in range(6)]
    itens += [item(200 + i, 0.05, criterio="Maior Desconto") for i in range(5)]
    gravar_bronze(itens, tmp_path / "bronze", Fonte.COMPRAS_GOV, referencia=date(2026, 12, 14))
    return BasePrecos(tmp_path)


def test_base_inexistente_devolve_vazio(tmp_path) -> None:
    vazia = BasePrecos(tmp_path / "nada")
    assert not vazia.existe()
    assert vazia.contar() == 0
    assert vazia.observacoes(Recorte()).empty


def test_filtro_de_comparaveis_exclui_maior_desconto(base: BasePrecos) -> None:
    assert base.contar(Recorte(somente_comparaveis=False)) == 71
    assert base.contar(Recorte()) == 66


def test_data_em_texto_no_bronze_ainda_filtra_por_periodo(base: BasePrecos) -> None:
    """Bronze guarda data como texto ISO; a consulta converte na leitura."""
    todos = len(base.observacoes(Recorte(classe="7510")))
    recorte = len(base.observacoes(Recorte(classe="7510", desde=date(2026, 3, 1))))
    assert 0 < recorte < todos


def test_serie_mensal_agrupa_por_mes_civil(base: BasePrecos) -> None:
    serie = base.serie_mensal(Recorte(classe="7510"))
    assert len(serie) == 6
    assert list(serie["observacoes"]) == [16, 10, 10, 10, 10, 10]
    assert (serie["p25"] <= serie["mediana"]).all()
    assert (serie["mediana"] <= serie["p75"]).all()


def test_resumo_separa_total_de_comparavel(base: BasePrecos) -> None:
    """O panorama precisa dizer quanto da base serve, nao so quanto existe."""
    resumo = base.resumo_por_classe()
    linha = resumo.iloc[0]
    assert linha["observacoes"] == 71
    assert linha["comparaveis"] == 66
    assert linha["itens"] == 2


def test_auditoria_encontra_descricao_sob_codigos_diferentes(base: BasePrecos) -> None:
    """A mesma descricao em dois codigos de catalogo e achado, nao ruido."""
    divergentes = base.codigos_divergentes(minimo=3)
    assert len(divergentes) == 1
    assert divergentes.iloc[0]["codigos"] == 2
    assert set(divergentes.iloc[0]["catalogos"]) == {"150681", "999999"}
