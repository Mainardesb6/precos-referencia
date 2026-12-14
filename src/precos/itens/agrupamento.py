"""Resolucao de entidades de item: bloqueio + agrupamento.

O problema: a mesma caneta aparece em centenas de descricoes diferentes. Sem
resolver isso, "mediana do preco da caneta" nao significa nada.

Estrategia em duas etapas, padrao em record linkage:

1. **Bloqueio** - nunca comparar todos contra todos (custo quadratico e fonte
   de falso positivo). Comparamos apenas dentro de um bloco: codigo de
   catalogo quando existe, senao grupo, senao unidade + token mais
   discriminante.
2. **Agrupamento** - dentro do bloco, clustering aglomerativo por distancia de
   cosseno com limiar fixo. Limiar fixo (e nao numero de clusters) e essencial:
   nao se sabe de antemao quantos itens distintos existem no bloco.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering

from precos.dominio.modelos import ClusterItem
from precos.itens.vetorizadores import VetorizadorTfIdf, similaridade_cosseno

log = logging.getLogger(__name__)

COLUNAS_ATRIBUICAO = ["id_externo", "id_cluster", "bloco", "similaridade_ao_medoide"]


def chave_bloqueio(
    codigo_catalogo: object,
    grupo_catalogo: object,
    unidade: object,
    descricao_normalizada: str,
) -> str:
    """Chave de bloqueio, da mais confiavel para a mais fraca."""
    if isinstance(codigo_catalogo, str) and codigo_catalogo.strip():
        return f"cat:{codigo_catalogo.strip()}"
    if codigo_catalogo is not None and not isinstance(codigo_catalogo, float):
        texto = str(codigo_catalogo).strip()
        if texto and texto.lower() != "nan":
            return f"cat:{texto}"
    if isinstance(grupo_catalogo, str) and grupo_catalogo.strip():
        return f"grp:{grupo_catalogo.strip()}"

    tokens = [t for t in descricao_normalizada.split() if not t.isdigit()]
    principal = tokens[0] if tokens else "sem_token"
    unidade_txt = unidade if isinstance(unidade, str) and unidade else "sem_unidade"
    return f"txt:{unidade_txt}:{principal}"


def _id_cluster(bloco: str, rotulo: str) -> str:
    digest = hashlib.sha1(f"{bloco}|{rotulo}".encode()).hexdigest()[:12]
    return f"cl_{digest}"


class AgrupadorAglomerativo:
    """Agrupa itens equivalentes por similaridade textual dentro de cada bloco."""

    nome = "aglomerativo_cosseno"

    def __init__(
        self,
        *,
        limiar: float = 0.35,
        vetorizador: object | None = None,
        min_itens_bloco: int = 1,
    ) -> None:
        """``limiar`` e a distancia de cosseno maxima para unir dois itens.

        0.35 foi calibrado em amostra manual: valores menores fragmentam o mesmo
        item em varios clusters, maiores juntam itens diferentes (por exemplo
        luva de procedimento com luva cirurgica). O capitulo de validacao
        reporta precisao e recall do agrupamento em funcao desse limiar.
        """
        self.limiar = limiar
        self.vetorizador = vetorizador or VetorizadorTfIdf()
        self.min_itens_bloco = min_itens_bloco

    def agrupar_quadro(self, silver: pd.DataFrame) -> tuple[pd.DataFrame, list[ClusterItem]]:
        """Devolve (atribuicao item->cluster, lista de clusters)."""
        if silver.empty:
            return pd.DataFrame(columns=COLUNAS_ATRIBUICAO), []

        quadro = silver.copy()
        quadro["bloco"] = [
            chave_bloqueio(
                linha.codigo_catalogo,
                linha.grupo_catalogo,
                linha.unidade_canonica,
                linha.descricao_normalizada,
            )
            for linha in quadro.itertuples()
        ]

        atribuicoes: list[dict] = []
        clusters: list[ClusterItem] = []

        for bloco, grupo in quadro.groupby("bloco", sort=False):
            if len(grupo) < self.min_itens_bloco:
                continue
            atrib, cls = self._agrupar_bloco(bloco, grupo)
            atribuicoes.extend(atrib)
            clusters.extend(cls)

        log.info(
            "agrupamento: %s itens em %s clusters (%s blocos)",
            len(quadro),
            len(clusters),
            quadro["bloco"].nunique(),
        )
        return pd.DataFrame(atribuicoes, columns=COLUNAS_ATRIBUICAO), clusters

    def _agrupar_bloco(
        self, bloco: str, grupo: pd.DataFrame
    ) -> tuple[list[dict], list[ClusterItem]]:
        descricoes = grupo["descricao_normalizada"].tolist()
        ids = grupo["id_externo"].tolist()

        if len(descricoes) == 1:
            rotulo = grupo["descricao_original"].iloc[0]
            id_cl = _id_cluster(bloco, descricoes[0])
            return (
                [
                    {
                        "id_externo": ids[0],
                        "id_cluster": id_cl,
                        "bloco": bloco,
                        "similaridade_ao_medoide": 1.0,
                    }
                ],
                [
                    ClusterItem(
                        id_cluster=id_cl,
                        rotulo=rotulo,
                        bloco=bloco,
                        ids_itens=ids,
                        tamanho=1,
                        coesao=1.0,
                    )
                ],
            )

        vetores = VetorizadorTfIdf().ajustar_transformar(descricoes)
        similaridade = similaridade_cosseno(vetores)
        distancia = np.clip(1.0 - similaridade, 0.0, None)
        np.fill_diagonal(distancia, 0.0)

        modelo = AgglomerativeClustering(
            n_clusters=None,
            distance_threshold=self.limiar,
            metric="precomputed",
            linkage="average",
        )
        rotulos = modelo.fit_predict(distancia)

        atribuicoes: list[dict] = []
        clusters: list[ClusterItem] = []

        for rotulo_num in np.unique(rotulos):
            indices = np.where(rotulos == rotulo_num)[0]
            sub = similaridade[np.ix_(indices, indices)]

            # Medoide: item mais parecido com todos os demais do cluster.
            medoide_local = int(indices[int(np.argmax(sub.sum(axis=1)))])
            rotulo_texto = str(grupo["descricao_original"].iloc[medoide_local])
            id_cl = _id_cluster(bloco, str(descricoes[medoide_local]))

            if len(indices) > 1:
                triangulo = sub[np.triu_indices(len(indices), k=1)]
                coesao = float(np.mean(triangulo))
            else:
                coesao = 1.0

            ids_cluster = [ids[i] for i in indices]
            clusters.append(
                ClusterItem(
                    id_cluster=id_cl,
                    rotulo=rotulo_texto,
                    bloco=bloco,
                    ids_itens=ids_cluster,
                    tamanho=len(ids_cluster),
                    coesao=round(coesao, 4),
                )
            )
            for i in indices:
                atribuicoes.append(
                    {
                        "id_externo": ids[i],
                        "id_cluster": id_cl,
                        "bloco": bloco,
                        "similaridade_ao_medoide": float(similaridade[i, medoide_local]),
                    }
                )

        return atribuicoes, clusters

    # ---- porta Agrupador (lista de ItemNormalizado) ------------------------
    def agrupar(self, itens: Sequence[object]) -> list[ClusterItem]:  # pragma: no cover
        quadro = pd.DataFrame([i.model_dump() for i in itens])  # type: ignore[attr-defined]
        _, clusters = self.agrupar_quadro(quadro)
        return clusters


def localizar_cluster(
    consulta: str,
    clusters: Sequence[ClusterItem],
    *,
    limiar_minimo: float = 0.45,
) -> tuple[ClusterItem | None, float]:
    """Encontra o cluster mais parecido com uma descricao consultada.

    Abaixo de ``limiar_minimo`` devolve ``None``: e melhor o sistema se abster
    do que indicar preco de item diferente.
    """
    if not clusters:
        return None, 0.0

    from precos.transformacao.normalizacao import limpar, tokenizar

    consulta_normalizada = " ".join(tokenizar(limpar(consulta)))
    corpus = [c.rotulo for c in clusters]

    vetorizador = VetorizadorTfIdf()
    base = vetorizador.ajustar_transformar(
        [" ".join(tokenizar(limpar(texto))) for texto in corpus]
    )
    alvo = vetorizador.transformar([consulta_normalizada])

    normas_base = np.linalg.norm(base, axis=1, keepdims=True)
    normas_base[normas_base == 0] = 1.0
    norma_alvo = np.linalg.norm(alvo)
    if norma_alvo == 0:
        return None, 0.0

    similaridades = ((base / normas_base) @ (alvo.T / norma_alvo)).ravel()
    melhor = int(np.argmax(similaridades))
    escore = float(similaridades[melhor])

    if escore < limiar_minimo:
        return None, escore
    return clusters[melhor], escore


class IndiceClusters:
    """Indice de busca de cluster por descricao livre, ajustado uma unica vez.

    ``localizar_cluster`` reajusta o vetorizador a cada chamada, o que e aceitavel
    em uma consulta isolada e inviavel no backtest, que faz milhares. Este indice
    ajusta o TF-IDF uma vez e responde cada consulta com uma multiplicacao de
    matriz.
    """

    def __init__(self, clusters: Sequence[ClusterItem], *, limiar_minimo: float = 0.45) -> None:
        from precos.transformacao.normalizacao import limpar, tokenizar

        self.clusters = list(clusters)
        self.limiar_minimo = limiar_minimo
        self._vetorizador = VetorizadorTfIdf()

        if not self.clusters:
            self._base = None
            return

        rotulos = [" ".join(tokenizar(limpar(c.rotulo))) for c in self.clusters]
        matriz = self._vetorizador.ajustar_transformar(rotulos)
        normas = np.linalg.norm(matriz, axis=1, keepdims=True)
        normas[normas == 0] = 1.0
        self._base = matriz / normas

    def buscar(self, descricao: str) -> tuple[ClusterItem | None, float]:
        from precos.transformacao.normalizacao import limpar, tokenizar

        if self._base is None:
            return None, 0.0

        alvo = self._vetorizador.transformar([" ".join(tokenizar(limpar(descricao)))])
        norma = np.linalg.norm(alvo)
        if norma == 0:
            return None, 0.0

        escores = (self._base @ (alvo.T / norma)).ravel()
        melhor = int(np.argmax(escores))
        escore = float(escores[melhor])
        if escore < self.limiar_minimo:
            return None, escore
        return self.clusters[melhor], escore


def unificar_clusters(
    clusters: Sequence[ClusterItem],
    atribuicao: pd.DataFrame,
    *,
    limiar: float = 0.25,
) -> tuple[pd.DataFrame, list[ClusterItem]]:
    """Segunda passada: une clusters equivalentes que cairam em blocos distintos.

    O bloqueio e necessario por custo, mas cria um efeito colateral conhecido: o
    mesmo item se divide entre o bloco do codigo de catalogo (quando a fonte
    informou o codigo) e o bloco textual (quando nao informou). Sem esta passada,
    metade das observacoes de um item fica invisivel para a estatistica.

    Compara apenas os rotulos (medoides) - sao poucos, logo o custo quadratico
    aqui e irrelevante - e une os que estao a menos de ``limiar`` de distancia
    de cosseno.
    """
    if len(clusters) < 2:
        return atribuicao, list(clusters)

    from precos.transformacao.normalizacao import limpar, tokenizar

    rotulos = [" ".join(tokenizar(limpar(c.rotulo))) for c in clusters]
    vetores = VetorizadorTfIdf().ajustar_transformar(rotulos)
    similaridade = similaridade_cosseno(vetores)
    distancia = np.clip(1.0 - similaridade, 0.0, None)
    np.fill_diagonal(distancia, 0.0)

    modelo = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=limiar,
        metric="precomputed",
        linkage="single",
    )
    grupos = modelo.fit_predict(distancia)

    novos: list[ClusterItem] = []
    renomeacao: dict[str, str] = {}

    for numero in np.unique(grupos):
        indices = np.where(grupos == numero)[0]
        membros = [clusters[i] for i in indices]

        # Rotulo do grupo: o cluster mais populoso representa o conjunto.
        principal = max(membros, key=lambda c: c.tamanho)
        ids_itens = [i for m in membros for i in m.ids_itens]
        total = sum(m.tamanho for m in membros)
        coesao = (
            sum(m.coesao * m.tamanho for m in membros) / total if total else principal.coesao
        )
        blocos = sorted({m.bloco for m in membros})

        unificado = ClusterItem(
            id_cluster=principal.id_cluster,
            rotulo=principal.rotulo,
            bloco="+".join(blocos[:3]) + ("+..." if len(blocos) > 3 else ""),
            ids_itens=ids_itens,
            tamanho=total,
            coesao=round(float(coesao), 4),
        )
        novos.append(unificado)
        for m in membros:
            renomeacao[m.id_cluster] = principal.id_cluster

    nova_atribuicao = atribuicao.copy()
    if not nova_atribuicao.empty:
        nova_atribuicao["id_cluster"] = nova_atribuicao["id_cluster"].map(
            lambda c: renomeacao.get(c, c)
        )

    log.info("unificacao: %s clusters -> %s", len(clusters), len(novos))
    return nova_atribuicao, novos
