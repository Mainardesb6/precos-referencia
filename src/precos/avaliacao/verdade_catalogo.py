"""Medicao contra verdade de campo, fornecida pelo catalogo federal.

Ate aqui o agrupamento e a normalizacao foram calibrados contra verdade
**sintetica**: eu mesmo inventei os grupos e os fatores de embalagem e medi se
o algoritmo os reencontrava. E um teste honesto de implementacao e um teste
fraco de realidade - o gerador e o algoritmo compartilham as minhas suposicoes
sobre como uma descricao de item se parece.

Os dados do modulo de pesquisa de preco trazem dois campos que quebram essa
circularidade:

``codigoItemCatalogo``
    Dois registros com o mesmo codigo sao o mesmo item, por decisao de quem
    catalogou - nao por semelhanca de texto. E o rotulo que o agrupamento
    tenta reproduzir sem nunca ter visto.

``capacidadeUnidadeFornecimento``
    A capacidade declarada da embalagem: 500, para RESMA 500 FOLHAS. E
    exatamente o numero que ``extrair_fator_embalagem`` tenta adivinhar lendo
    o texto - e foi onde esteve o pior defeito do projeto, massa lida como
    quantidade.

Nenhuma das duas e perfeita: codigo mal aplicado existe, e capacidade vem
nula com frequencia. Por isso cada medicao aqui reporta sua propria cobertura
junto com o resultado. Acerto de 98% sobre 3% dos registros nao e acerto de
98%.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import combinations

from precos.dominio.modelos import ClusterItem, ItemContratado, ItemNormalizado
from precos.transformacao.normalizacao import extrair_fator_embalagem, limpar

log = logging.getLogger(__name__)

TOLERANCIA_RELATIVA = 1e-6

# Unidades de medida em que a capacidade declarada significa **grandeza**, nao
# contagem: FRASCO 500 ML tem capacidade 500, mas 500 nao e um numero de itens.
# O parser de texto devolve 1 nesses casos, de proposito, e a diferenca entre
# os dois numeros nao e erro - e divergencia de definicao. Contar isso como
# erro faria a medicao mentir contra o codigo certo.
UNIDADES_DE_GRANDEZA = frozenset(
    {"ML", "L", "LT", "LITRO", "G", "GR", "GRAMA", "KG", "MG", "M", "M2", "CM", "MM"}
)


@dataclass(frozen=True, slots=True)
class MedidaFatorEmbalagem:
    """Quanto o parser de embalagem acerta contra a capacidade declarada."""

    avaliados: int
    total: int
    acertos: int
    subestimados: int
    superestimados: int
    incomparaveis_por_definicao: int = 0

    @property
    def cobertura(self) -> float:
        """Fracao dos registros que puderam ser avaliados."""
        return self.avaliados / self.total if self.total else 0.0

    @property
    def acuracia(self) -> float:
        return self.acertos / self.avaliados if self.avaliados else 0.0

    def __str__(self) -> str:
        return (
            f"acuracia {self.acuracia:.1%} sobre {self.avaliados} de {self.total} "
            f"registros (cobertura {self.cobertura:.1%}); "
            f"{self.subestimados} subestimados, {self.superestimados} superestimados, "
            f"{self.incomparaveis_por_definicao} fora de comparacao por definicao"
        )


@dataclass(frozen=True, slots=True)
class MedidaAgrupamento:
    """Qualidade dos clusters contra o codigo de catalogo, aos pares.

    Metrica por pares e nao por cluster porque cluster nao tem identidade
    estavel: o que importa e se dois itens que o catalogo chama de iguais
    cairam juntos, e se dois que ele separa cairam separados.
    """

    pares_avaliados: int
    verdadeiros_positivos: int
    falsos_positivos: int
    falsos_negativos: int

    @property
    def precisao(self) -> float:
        denominador = self.verdadeiros_positivos + self.falsos_positivos
        return self.verdadeiros_positivos / denominador if denominador else 0.0

    @property
    def revocacao(self) -> float:
        denominador = self.verdadeiros_positivos + self.falsos_negativos
        return self.verdadeiros_positivos / denominador if denominador else 0.0

    @property
    def f1(self) -> float:
        soma = self.precisao + self.revocacao
        return 2 * self.precisao * self.revocacao / soma if soma else 0.0

    def __str__(self) -> str:
        return (
            f"precisao {self.precisao:.3f} | revocacao {self.revocacao:.3f} | "
            f"F1 {self.f1:.3f} sobre {self.pares_avaliados} pares"
        )


def _capacidade(item: ItemContratado) -> float | None:
    """Capacidade declarada como numero, quando ela e utilizavel.

    Vem como texto e as vezes com lixo ('500', '500 FL', ''). Capacidade 1
    nao informa nada: toda embalagem unitaria e 1, e comparar 1 com 1 infla
    a acuracia sem medir nada.
    """
    bruto = item.capacidade_unidade_fornecimento
    if not bruto:
        return None
    digitos = "".join(c for c in str(bruto).replace(",", ".") if c.isdigit() or c == ".")
    if not digitos:
        return None
    try:
        valor = float(digitos)
    except ValueError:
        return None
    if valor <= 1:
        return None
    return valor


def _mede_grandeza(item: ItemContratado) -> bool:
    """A capacidade declarada se refere a grandeza, e nao a contagem?"""
    unidade = (item.unidade_medida or "").strip().upper()
    return unidade in UNIDADES_DE_GRANDEZA


def medir_fator_embalagem(itens: Iterable[ItemContratado]) -> MedidaFatorEmbalagem:
    """Compara o fator inferido do texto com a capacidade declarada.

    Compara **so onde os dois numeros significam a mesma coisa**. Em FRASCO
    500 ML a capacidade declarada e volume, nao contagem, e o parser devolve 1
    por decisao de projeto: dividir o preco por 500 ali so faz sentido se a
    comparacao inteira passar a ser por mililitro, o que e outra mudanca.
    Esses registros saem da acuracia e entram em contagem propria.
    """
    total = avaliados = acertos = subestimados = superestimados = 0
    incomparaveis = 0

    for item in itens:
        total += 1
        declarada = _capacidade(item)
        if declarada is None:
            continue
        if _mede_grandeza(item):
            incomparaveis += 1
            continue

        avaliados += 1
        inferido = extrair_fator_embalagem(limpar(item.descricao))
        if abs(inferido - declarada) <= TOLERANCIA_RELATIVA * max(inferido, declarada):
            acertos += 1
        elif inferido < declarada:
            subestimados += 1
        else:
            superestimados += 1

    medida = MedidaFatorEmbalagem(
        avaliados=avaliados,
        total=total,
        acertos=acertos,
        subestimados=subestimados,
        superestimados=superestimados,
        incomparaveis_por_definicao=incomparaveis,
    )
    log.info("fator de embalagem: %s", medida)
    return medida


def medir_agrupamento(
    clusters: Sequence[ClusterItem],
    normalizados: Sequence[ItemNormalizado],
    *,
    maximo_de_pares: int = 2_000_000,
) -> MedidaAgrupamento:
    """Mede os clusters contra ``codigo_catalogo`` como rotulo verdadeiro.

    So entram itens que tem codigo: sem ele nao ha verdade contra a qual
    medir, e incluir o item sem codigo como se fosse classe propria
    inventaria erro que o algoritmo nao cometeu.
    """
    cluster_de: dict[str, int] = {}
    for indice, cluster in enumerate(clusters):
        for id_item in cluster.ids_itens:
            cluster_de[id_item] = indice

    rotulados = [
        (n.id_externo, n.codigo_catalogo, cluster_de.get(n.id_externo))
        for n in normalizados
        if n.codigo_catalogo
    ]
    rotulados = [(i, c, k) for i, c, k in rotulados if k is not None]

    pares_possiveis = len(rotulados) * (len(rotulados) - 1) // 2
    if pares_possiveis > maximo_de_pares:
        log.warning(
            "%s pares excedem o limite de %s: a medicao seria dominada pelo custo, "
            "nao pelo sinal. Reduza o recorte (uma classe por vez).",
            pares_possiveis,
            maximo_de_pares,
        )
        return MedidaAgrupamento(0, 0, 0, 0)

    vp = fp = fn = 0
    for (_, codigo_a, cluster_a), (_, codigo_b, cluster_b) in combinations(rotulados, 2):
        mesmo_catalogo = codigo_a == codigo_b
        mesmo_cluster = cluster_a == cluster_b
        if mesmo_catalogo and mesmo_cluster:
            vp += 1
        elif mesmo_cluster and not mesmo_catalogo:
            fp += 1
        elif mesmo_catalogo and not mesmo_cluster:
            fn += 1

    medida = MedidaAgrupamento(
        pares_avaliados=pares_possiveis,
        verdadeiros_positivos=vp,
        falsos_positivos=fp,
        falsos_negativos=fn,
    )
    log.info("agrupamento contra catalogo: %s", medida)
    return medida


@dataclass(frozen=True, slots=True)
class CodigoDivergente:
    """Uma descricao que aparece sob mais de um codigo de catalogo."""

    descricao_normalizada: str
    codigos: tuple[str, ...]
    ocorrencias: int
    exemplo: str


def auditar_codigos(
    itens: Iterable[ItemContratado], *, minimo_ocorrencias: int = 2
) -> list[CodigoDivergente]:
    """Descricoes identicas sob codigos diferentes.

    Cada achado e uma de duas coisas, e vale olhar qual: codigo mal aplicado
    na origem, ou dois itens de fato distintos que a descricao nao distingue.
    A segunda hipotese e o limite superior do que qualquer agrupamento por
    texto pode alcancar - inclusive o meu.
    """
    por_descricao: dict[str, dict[str, object]] = {}

    for item in itens:
        if not item.codigo_catalogo or not item.descricao:
            continue
        chave = limpar(item.descricao)
        entrada = por_descricao.setdefault(
            chave, {"codigos": set(), "ocorrencias": 0, "exemplo": item.descricao}
        )
        entrada["codigos"].add(item.codigo_catalogo)  # type: ignore[union-attr]
        entrada["ocorrencias"] = int(entrada["ocorrencias"]) + 1  # type: ignore[arg-type]

    achados = [
        CodigoDivergente(
            descricao_normalizada=chave,
            codigos=tuple(sorted(entrada["codigos"])),  # type: ignore[arg-type]
            ocorrencias=int(entrada["ocorrencias"]),  # type: ignore[arg-type]
            exemplo=str(entrada["exemplo"]),
        )
        for chave, entrada in por_descricao.items()
        if len(entrada["codigos"]) > 1  # type: ignore[arg-type]
        and int(entrada["ocorrencias"]) >= minimo_ocorrencias  # type: ignore[arg-type]
    ]
    achados.sort(key=lambda a: (len(a.codigos), a.ocorrencias), reverse=True)
    return achados
