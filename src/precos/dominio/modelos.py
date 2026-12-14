"""Modelos de dominio.

Independentes de banco, API e framework: e o nucleo da arquitetura hexagonal.
Toda fonte externa e traduzida para ``ItemContratado`` na camada de ingestao.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Fonte(StrEnum):
    PNCP = "pncp"
    COMPRAS_GOV = "compras_gov"
    SINTETICO = "sintetico"


class TipoCatalogo(StrEnum):
    MATERIAL = "material"
    SERVICO = "servico"


class NivelConfianca(StrEnum):
    ALTA = "alta"
    MEDIA = "media"
    BAIXA = "baixa"
    INSUFICIENTE = "insuficiente"


class ItemContratado(BaseModel):
    """Um item com resultado homologado em uma contratacao publica.

    O preco relevante e o **unitario homologado**, nunca o estimado: o objetivo
    e estimar por quanto o mercado efetivamente fornece ao poder publico.
    """

    model_config = ConfigDict(frozen=True)

    id_externo: str = Field(description="Chave natural na fonte de origem")
    fonte: Fonte
    id_contratacao: str
    descricao: str
    codigo_catalogo: str | None = None
    tipo_catalogo: TipoCatalogo | None = None
    grupo_catalogo: str | None = None
    unidade_medida: str | None = None
    quantidade: float | None = None
    preco_unitario: Decimal
    data_resultado: date
    uf: str | None = None
    municipio: str | None = None
    orgao_cnpj: str | None = None
    orgao_nome: str | None = None
    modalidade: str | None = None
    fornecedor_cnpj: str | None = None

    # --- Campos do catalogo federal (CATMAT/CATSER) ---------------------
    # Presentes no modulo de pesquisa de preco do Compras.gov.br e ausentes
    # no PNCP. Sao o que torna possivel medir o agrupamento e a normalizacao
    # contra verdade de campo, em vez de so contra verdade sintetica.
    codigo_classe: str | None = None
    nome_classe: str | None = None
    codigo_pdm: str | None = Field(
        default=None,
        description="Padrao Descritivo de Material: subdivisao da classe, "
        "mais fina que ela e mais grossa que o item",
    )
    nome_pdm: str | None = None
    unidade_fornecimento: str | None = Field(
        default=None, description="Embalagem declarada: FRASCO, CAIXA, RESMA..."
    )
    capacidade_unidade_fornecimento: str | None = Field(
        default=None,
        description="Capacidade declarada da embalagem. E o fator que a "
        "normalizacao textual precisa adivinhar quando a fonte nao o informa.",
    )
    marca: str | None = None
    criterio_julgamento: str | None = Field(
        default=None,
        description="Quando e 'maior desconto', o preco unitario nao e "
        "comparavel com o dos demais criterios: veja preco_comparavel.",
    )
    percentual_maior_desconto: float | None = None
    poder: str | None = None
    esfera: str | None = None

    @property
    def preco_comparavel(self) -> bool:
        """Se o preco unitario pode entrar na mesma distribuicao dos demais.

        Itens julgados por **maior desconto** tem preco unitario que exprime
        outra coisa: o desconto sobre uma tabela de referencia, nao o preco
        que o mercado pediu. Misturar os dois contamina a mediana de forma
        silenciosa, que e o pior modo de contaminar.
        """
        if self.criterio_julgamento is None:
            return True
        return "desconto" not in self.criterio_julgamento.casefold()

    @field_validator("preco_unitario")
    @classmethod
    def _preco_positivo(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("preco_unitario deve ser positivo")
        return v

    @field_validator("uf")
    @classmethod
    def _uf_maiuscula(cls, v: str | None) -> str | None:
        return v.upper().strip() if v else None


class ItemNormalizado(BaseModel):
    """Item apos limpeza textual e padronizacao de unidade e embalagem."""

    model_config = ConfigDict(frozen=True)

    id_externo: str
    fonte: Fonte
    descricao_original: str
    descricao_normalizada: str
    tokens: tuple[str, ...]
    unidade_canonica: str | None
    fator_embalagem: float = 1.0
    preco_unitario_canonico: Decimal = Field(
        description="Preco ajustado para a unidade canonica (divide pelo fator de embalagem)"
    )
    codigo_catalogo: str | None
    grupo_catalogo: str | None
    quantidade: float | None
    data_resultado: date
    uf: str | None
    modalidade: str | None


class ClusterItem(BaseModel):
    """Grupo de itens considerados equivalentes para fins de comparacao de preco."""

    id_cluster: str
    rotulo: str = Field(description="Descricao representativa (medoide) do grupo")
    bloco: str = Field(description="Chave de bloqueio usada (catalogo ou grupo)")
    ids_itens: list[str]
    tamanho: int
    coesao: float = Field(
        description="Similaridade media intra-cluster, de 0 a 1; proxy de qualidade do agrupamento"
    )


class FonteEstimativa(BaseModel):
    """Rastreabilidade: cada contratacao que embasou a estimativa."""

    id_externo: str
    id_contratacao: str
    fonte: Fonte
    descricao: str
    preco_unitario: Decimal
    preco_deflacionado: Decimal
    data_resultado: date
    uf: str | None
    peso: float = 1.0


class Estimativa(BaseModel):
    """Resultado entregue ao usuario: faixa de preco com fontes verificaveis."""

    consulta: str
    id_cluster: str | None
    rotulo_cluster: str | None
    unidade_canonica: str | None
    n_observacoes: int
    n_observacoes_apos_corte: int
    p25: Decimal | None
    mediana: Decimal | None
    p75: Decimal | None
    media_winsorizada: Decimal | None
    desvio_relativo: float | None = Field(
        default=None, description="Coeficiente de variacao robusto (IQR/mediana)"
    )
    intervalo_inferior: Decimal | None = None
    intervalo_superior: Decimal | None = None
    nivel_confianca: NivelConfianca
    data_referencia: date
    fator_embalagem_consulta: float = Field(
        default=1.0,
        description="Quantidade de unidades na embalagem descrita na consulta",
    )
    mediana_embalagem: Decimal | None = Field(
        default=None,
        description=(
            "Mediana convertida para a embalagem consultada "
            "(mediana x fator_embalagem_consulta)"
        ),
    )
    fontes: list[FonteEstimativa] = Field(default_factory=list)
    alertas: list[str] = Field(default_factory=list)

    @property
    def utilizavel(self) -> bool:
        """Se a estimativa pode instruir processo ou se o sistema deve se abster."""
        return self.nivel_confianca is not NivelConfianca.INSUFICIENTE
