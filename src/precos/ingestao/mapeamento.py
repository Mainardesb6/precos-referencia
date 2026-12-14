"""Traducao de registros brutos das APIs para o dominio.

Os nomes de campo das APIs de contratacoes publicas mudam entre versoes e entre
portais. Em vez de espalhar ``.get("campoDaVez")`` pelo codigo, cada campo do
dominio tem uma lista ordenada de candidatos: o primeiro presente ganha.
Quando a API muda, altera-se apenas este arquivo.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from precos.dominio.modelos import Fonte, ItemContratado, TipoCatalogo

CANDIDATOS: dict[str, tuple[str, ...]] = {
    "id_externo": ("numeroItem", "numero_item", "idItem", "id", "sequencialItem"),
    "id_contratacao": (
        "numeroControlePNCP",
        "numero_controle_pncp",
        "idCompra",
        "numeroCompra",
        "identificadorCompra",
    ),
    "descricao": (
        "descricaoItem",
        "descricao",
        "descricao_item",
        "objeto",
        "nomeItem",
        "descricaoDetalhada",
    ),
    "codigo_catalogo": (
        "codigoItemCatalogo",
        "codigoItem",
        "catmatCatser",
        "codigoCatalogo",
        "codigoPdm",
    ),
    "grupo_catalogo": ("grupoItem", "codigoGrupo", "grupo", "classe"),
    "unidade_medida": ("unidadeMedida", "unidade_medida", "nomeUnidadeMedida", "unidade"),
    "quantidade": ("quantidade", "quantidadeHomologada", "quantidadeItem"),
    "preco_unitario": (
        "valorUnitarioHomologado",
        "precoUnitarioHomologado",
        "valorUnitario",
        "precoUnitario",
        "valorUnitarioResultado",
    ),
    "data_resultado": (
        "dataResultado",
        "dataHomologacao",
        "dataAssinatura",
        "dataPublicacaoPncp",
        "dataInclusao",
    ),
    "uf": ("ufSigla", "uf", "siglaUf", "unidadeFederativa"),
    "municipio": ("municipioNome", "municipio", "nomeMunicipio"),
    "orgao_cnpj": ("orgaoCnpj", "cnpjOrgao", "niOrgao", "cnpj"),
    "orgao_nome": ("orgaoRazaoSocial", "nomeOrgao", "orgaoNome", "razaoSocialOrgao"),
    "modalidade": ("modalidadeNome", "modalidade", "nomeModalidade", "modalidadeContratacao"),
    "fornecedor_cnpj": ("niFornecedor", "cnpjFornecedor", "fornecedorCnpj", "documentoFornecedor"),
}

_LIMPAR_NUMERO = re.compile(r"[^\d,.\-]")


def _achatar(registro: dict[str, Any], prefixo: str = "") -> dict[str, Any]:
    """Achata dicionarios aninhados (``orgao.cnpj`` -> ``orgaoCnpj``-like)."""
    plano: dict[str, Any] = {}
    for chave, valor in registro.items():
        nome = f"{prefixo}{chave}" if not prefixo else f"{prefixo}{chave[:1].upper()}{chave[1:]}"
        if isinstance(valor, dict):
            plano.update(_achatar(valor, nome))
        else:
            plano.setdefault(nome, valor)
            plano.setdefault(chave, valor)
    return plano


def _buscar(plano: dict[str, Any], campo: str) -> Any | None:
    for candidato in CANDIDATOS[campo]:
        if plano.get(candidato) not in (None, ""):
            return plano[candidato]
    return None


def para_decimal(valor: Any) -> Decimal | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, (int, float)):
        return Decimal(str(valor))
    texto = _LIMPAR_NUMERO.sub("", str(valor))
    if not texto:
        return None
    # Formato brasileiro: 1.234,56 -> 1234.56
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None


def para_data(valor: Any) -> date | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    for formato in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%d/%m/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(texto[: len(formato) + 6], formato).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def para_float(valor: Any) -> float | None:
    convertido = para_decimal(valor)
    return float(convertido) if convertido is not None else None


def mapear_item(registro: dict[str, Any], fonte: Fonte) -> ItemContratado | None:
    """Converte um registro bruto em ``ItemContratado``.

    Retorna ``None`` quando faltam os campos minimos (descricao, preco e data):
    item sem preco homologado nao serve para estimativa e e descartado na
    camada silver, com contagem registrada nas metricas de qualidade.
    """
    plano = _achatar(registro)

    descricao = _buscar(plano, "descricao")
    preco = para_decimal(_buscar(plano, "preco_unitario"))
    data_resultado = para_data(_buscar(plano, "data_resultado"))

    if not descricao or preco is None or preco <= 0 or data_resultado is None:
        return None

    tipo_bruto = str(plano.get("materialOuServico") or plano.get("tipoItem") or "").lower()
    if tipo_bruto.startswith("m"):
        tipo = TipoCatalogo.MATERIAL
    elif tipo_bruto.startswith("s"):
        tipo = TipoCatalogo.SERVICO
    else:
        tipo = None

    id_contratacao = str(_buscar(plano, "id_contratacao") or "desconhecida")
    id_item = str(_buscar(plano, "id_externo") or "0")

    return ItemContratado(
        id_externo=f"{fonte.value}:{id_contratacao}:{id_item}",
        fonte=fonte,
        id_contratacao=id_contratacao,
        descricao=str(descricao).strip(),
        codigo_catalogo=(
            str(_buscar(plano, "codigo_catalogo"))
            if _buscar(plano, "codigo_catalogo") is not None
            else None
        ),
        tipo_catalogo=tipo,
        grupo_catalogo=(
            str(_buscar(plano, "grupo_catalogo"))
            if _buscar(plano, "grupo_catalogo") is not None
            else None
        ),
        unidade_medida=(
            str(_buscar(plano, "unidade_medida"))
            if _buscar(plano, "unidade_medida") is not None
            else None
        ),
        quantidade=para_float(_buscar(plano, "quantidade")),
        preco_unitario=preco,
        data_resultado=data_resultado,
        uf=(str(_buscar(plano, "uf")) if _buscar(plano, "uf") is not None else None),
        municipio=(
            str(_buscar(plano, "municipio")) if _buscar(plano, "municipio") is not None else None
        ),
        orgao_cnpj=(
            str(_buscar(plano, "orgao_cnpj")) if _buscar(plano, "orgao_cnpj") is not None else None
        ),
        orgao_nome=(
            str(_buscar(plano, "orgao_nome")) if _buscar(plano, "orgao_nome") is not None else None
        ),
        modalidade=(
            str(_buscar(plano, "modalidade")) if _buscar(plano, "modalidade") is not None else None
        ),
        fornecedor_cnpj=(
            str(_buscar(plano, "fornecedor_cnpj"))
            if _buscar(plano, "fornecedor_cnpj") is not None
            else None
        ),
    )
