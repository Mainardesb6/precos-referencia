"""Testes da traducao de registros brutos das APIs para o dominio."""

from datetime import date
from decimal import Decimal

from precos.dominio.modelos import Fonte
from precos.ingestao.mapeamento import mapear_item, para_data, para_decimal


def test_decimal_formato_brasileiro() -> None:
    assert para_decimal("1.234,56") == Decimal("1234.56")
    assert para_decimal("R$ 19,90") == Decimal("19.90")
    assert para_decimal(45.5) == Decimal("45.5")
    assert para_decimal("") is None


def test_datas_em_formatos_variados() -> None:
    assert para_data("2026-03-14") == date(2026, 3, 14)
    assert para_data("2026-03-14T10:30:00") == date(2026, 3, 14)
    assert para_data("14/03/2026") == date(2026, 3, 14)
    assert para_data("texto") is None


def test_mapeia_campos_aninhados_e_nomes_alternativos() -> None:
    registro = {
        "numeroItem": 3,
        "numeroControlePNCP": "X-1",
        "descricaoItem": "Papel A4 75g resma 500 folhas",
        "valorUnitarioHomologado": "24,50",
        "dataResultado": "2026-03-14",
        "orgaoEntidade": {"cnpj": "123", "razaoSocial": "UENP"},
        "ufSigla": "pr",
    }
    item = mapear_item(registro, Fonte.PNCP)
    assert item is not None
    assert item.id_externo == "pncp:X-1:3"
    assert item.preco_unitario == Decimal("24.50")
    assert item.uf == "PR"
    assert item.orgao_cnpj == "123"


def test_descarta_item_sem_preco_ou_data() -> None:
    assert mapear_item({"descricaoItem": "Item qualquer"}, Fonte.PNCP) is None
    assert (
        mapear_item(
            {"descricaoItem": "Item", "valorUnitarioHomologado": 0, "dataResultado": "2026-01-01"},
            Fonte.PNCP,
        )
        is None
    )
