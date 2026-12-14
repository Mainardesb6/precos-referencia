"""Testes da resolucao de entidades de item."""

import pandas as pd

from precos.itens.agrupamento import (
    AgrupadorAglomerativo,
    IndiceClusters,
    chave_bloqueio,
    unificar_clusters,
)


def test_bloqueio_prioriza_codigo_de_catalogo() -> None:
    assert chave_bloqueio("150001", "1500", "caixa", "luv caix") == "cat:150001"
    assert chave_bloqueio(None, "1500", "caixa", "luv caix") == "grp:1500"
    assert chave_bloqueio(None, None, "caixa", "luv caix") == "txt:caixa:luv"
    assert chave_bloqueio(None, None, None, "100 luv") == "txt:sem_unidade:luv"


def test_agrupa_variantes_do_mesmo_item(silver: pd.DataFrame) -> None:
    atribuicao, clusters = AgrupadorAglomerativo(limiar=0.35).agrupar_quadro(silver)
    assert len(atribuicao) == len(silver)
    assert len(clusters) < len(silver)  # houve agrupamento
    assert all(c.coesao > 0 for c in clusters)


def test_unificacao_reduz_fragmentacao_entre_blocos(silver: pd.DataFrame) -> None:
    atribuicao, clusters = AgrupadorAglomerativo(limiar=0.35).agrupar_quadro(silver)
    _, unificados = unificar_clusters(clusters, atribuicao, limiar=0.40)
    assert len(unificados) <= len(clusters)
    assert sum(c.tamanho for c in unificados) == sum(c.tamanho for c in clusters)


def test_indice_encontra_item_conhecido_e_se_abstem_no_desconhecido(
    silver: pd.DataFrame,
) -> None:
    atribuicao, clusters = AgrupadorAglomerativo(limiar=0.35).agrupar_quadro(silver)
    _, clusters = unificar_clusters(clusters, atribuicao, limiar=0.40)
    indice = IndiceClusters(clusters, limiar_minimo=0.45)

    encontrado, escore = indice.buscar("luva de procedimento tamanho M caixa 100")
    assert encontrado is not None
    assert escore >= 0.45

    ausente, escore_ausente = indice.buscar("retroescavadeira sobre rodas 4x4")
    assert ausente is None
    assert escore_ausente < 0.45


def test_indice_vazio_nao_quebra() -> None:
    assert IndiceClusters([]).buscar("qualquer coisa") == (None, 0.0)
