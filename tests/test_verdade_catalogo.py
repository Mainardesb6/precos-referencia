"""Testes da medicao contra a verdade de campo do catalogo."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from precos.avaliacao.verdade_catalogo import (
    auditar_codigos,
    medir_agrupamento,
    medir_fator_embalagem,
)
from precos.dominio.modelos import ClusterItem, Fonte, ItemContratado, ItemNormalizado


def cluster(identificador: str, ids: tuple[str, ...]) -> ClusterItem:
    return ClusterItem(
        id_cluster=identificador,
        rotulo="representativo",
        bloco="teste",
        ids_itens=list(ids),
        tamanho=len(ids),
        coesao=1.0,
    )


def contratado(
    identificador: str,
    descricao: str,
    *,
    capacidade: str | None = None,
    unidade: str | None = None,
    catalogo: str | None = None,
) -> ItemContratado:
    return ItemContratado(
        id_externo=identificador,
        fonte=Fonte.COMPRAS_GOV,
        id_contratacao="c1",
        descricao=descricao,
        preco_unitario=Decimal("10"),
        data_resultado=date(2026, 1, 1),
        capacidade_unidade_fornecimento=capacidade,
        unidade_medida=unidade,
        codigo_catalogo=catalogo,
    )


def normalizado(identificador: str, catalogo: str | None) -> ItemNormalizado:
    return ItemNormalizado(
        id_externo=identificador,
        fonte=Fonte.COMPRAS_GOV,
        descricao_original="x",
        descricao_normalizada="x",
        tokens=("x",),
        unidade_canonica=None,
        preco_unitario_canonico=Decimal("10"),
        codigo_catalogo=catalogo,
        grupo_catalogo=None,
        quantidade=None,
        data_resultado=date(2026, 1, 1),
        uf=None,
        modalidade=None,
    )


class TestFatorEmbalagem:
    def test_acerta_quando_a_embalagem_e_contavel(self) -> None:
        itens = [
            contratado("1", "PAPEL SULFITE A4 RESMA 500 FOLHAS", capacidade="500", unidade="FOLHA"),
            contratado("2", "LUVA CAIXA COM 100 UNIDADES", capacidade="100", unidade="UNIDADE"),
        ]
        medida = medir_fator_embalagem(itens)
        assert medida.avaliados == 2
        assert medida.acuracia == 1.0

    def test_grandeza_nao_conta_como_erro(self) -> None:
        """FRASCO 500 ML: capacidade e volume, nao contagem.

        O parser devolve 1 de proposito. Chamar isso de erro faria a medicao
        acusar o codigo certo, que e o pior defeito que um instrumento de
        medicao pode ter.
        """
        itens = [
            contratado("1", "ALCOOL GEL FRASCO 500 ML", capacidade="500", unidade="ML"),
            contratado("2", "SABAO EM PO PACOTE 1 KG", capacidade="1000", unidade="G"),
        ]
        medida = medir_fator_embalagem(itens)
        assert medida.incomparaveis_por_definicao == 2
        assert medida.avaliados == 0
        assert medida.subestimados == 0

    def test_detecta_divergencia_real(self) -> None:
        itens = [contratado("1", "CANETA CAIXA 50 UNIDADES", capacidade="100", unidade="UNIDADE")]
        medida = medir_fator_embalagem(itens)
        assert medida.acertos == 0
        assert medida.subestimados == 1

    def test_cobertura_acompanha_a_acuracia(self) -> None:
        """Acerto de 100% sobre 1 de 100 registros nao e acerto de 100%."""
        itens = [contratado("0", "RESMA 500 FOLHAS", capacidade="500", unidade="FOLHA")]
        itens += [contratado(str(i), "GRAMPEADOR") for i in range(1, 100)]
        medida = medir_fator_embalagem(itens)
        assert medida.acuracia == 1.0
        assert medida.cobertura == 0.01

    def test_capacidade_unitaria_nao_entra(self) -> None:
        """Capacidade 1 nao informa nada: comparar 1 com 1 infla a acuracia."""
        itens = [contratado("1", "GRAMPEADOR", capacidade="1", unidade="UNIDADE")]
        assert medir_fator_embalagem(itens).avaliados == 0


class TestAgrupamento:
    def test_cluster_perfeito_contra_catalogo(self) -> None:
        clusters = [
            cluster("a", ("1", "2")),
            cluster("b", ("3", "4")),
        ]
        normalizados = [
            normalizado("1", "100"),
            normalizado("2", "100"),
            normalizado("3", "200"),
            normalizado("4", "200"),
        ]
        medida = medir_agrupamento(clusters, normalizados)
        assert medida.precisao == 1.0
        assert medida.revocacao == 1.0

    def test_cluster_que_junta_demais_perde_precisao(self) -> None:
        clusters = [
            cluster("a", ("1", "2", "3"))
        ]
        normalizados = [normalizado("1", "100"), normalizado("2", "100"), normalizado("3", "200")]
        medida = medir_agrupamento(clusters, normalizados)
        assert medida.revocacao == 1.0
        assert medida.precisao < 1.0

    def test_cluster_que_separa_demais_perde_revocacao(self) -> None:
        clusters = [
            cluster("a", ("1",)),
            cluster("b", ("2",)),
        ]
        normalizados = [normalizado("1", "100"), normalizado("2", "100")]
        medida = medir_agrupamento(clusters, normalizados)
        assert medida.revocacao == 0.0

    def test_item_sem_codigo_nao_inventa_erro(self) -> None:
        """Sem codigo nao ha verdade; incluir inventaria erro nao cometido."""
        clusters = [
            cluster("a", ("1", "2"))
        ]
        normalizados = [normalizado("1", "100"), normalizado("2", None)]
        medida = medir_agrupamento(clusters, normalizados)
        assert medida.falsos_positivos == 0


class TestAuditoria:
    def test_encontra_mesma_descricao_sob_codigos_diferentes(self) -> None:
        itens = [
            contratado("1", "PAPEL SULFITE A4 75G", catalogo="150681"),
            contratado("2", "papel sulfite a4 75g", catalogo="999999"),
        ]
        achados = auditar_codigos(itens)
        assert len(achados) == 1
        assert achados[0].codigos == ("150681", "999999")

    def test_descricao_unica_nao_e_achado(self) -> None:
        itens = [
            contratado("1", "PAPEL SULFITE A4", catalogo="150681"),
            contratado("2", "CANETA ESFEROGRAFICA AZUL", catalogo="999999"),
        ]
        assert auditar_codigos(itens) == []
