"""Backtesting temporal da estimativa de preco.

Split aleatorio inflaria o resultado: itens da mesma licitacao cairiam em
treino e teste ao mesmo tempo. Aqui o corte e sempre temporal - treina-se com
o que existia ate a data de corte e preve-se o que foi homologado depois,
exatamente como o sistema seria usado.

Compara dois estimadores:

* ``mediana_catalogo`` (baseline) - mediana do preco historico dos itens com o
  mesmo codigo de catalogo. E o que uma planilha faria.
* ``cluster_robusto`` - agrupamento semantico + estatistica robusta ponderada.

A hipotese do trabalho e que o segundo supera o primeiro. O backtest e o que
confirma ou refuta - inclusive medindo quantas vezes cada um se abstem.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from precos.avaliacao import metricas
from precos.estimativa.baseline import EstimadorRobusto
from precos.itens.agrupamento import (
    AgrupadorAglomerativo,
    IndiceClusters,
    unificar_clusters,
)

log = logging.getLogger(__name__)


@dataclass
class Previsao:
    id_externo: str
    alvo_atipico: bool
    estimador: str
    preco_real: float
    preco_previsto: float | None
    inferior: float | None
    superior: float | None
    n_observacoes: int
    nivel_confianca: str
    abstido: bool
    corte: date


@dataclass
class ResultadoBacktest:
    previsoes: pd.DataFrame
    por_estimador: pd.DataFrame
    por_estimador_alvo_limpo: pd.DataFrame = field(default_factory=pd.DataFrame)
    cortes: list[date] = field(default_factory=list)

    def resumo_texto(self, *, alvo_limpo: bool = False) -> str:
        tabela = self.por_estimador_alvo_limpo if alvo_limpo else self.por_estimador
        titulo = (
            "Backtesting temporal - alvos com erro de lancamento excluidos"
            if alvo_limpo
            else "Backtesting temporal - todos os alvos"
        )
        linhas = [titulo, ""]
        for _, linha in tabela.iterrows():
            linhas.append(
                f"{linha['estimador']:<18} "
                f"n={int(linha['n']):<5} "
                f"abstencao={linha['taxa_abstencao']:.1%}  "
                f"MAPE={linha['mape']:.1%}  "
                f"WMAPE={linha['wmape']:.1%}  "
                f"mediana={linha['mediana_erro_pct']:.1%}  "
                f"vies={linha['vies']:+.1%}  "
                f"cobertura={linha.get('cobertura_intervalo', float('nan')):.1%}"
            )
        return "\n".join(linhas)


def _cortes_temporais(silver: pd.DataFrame, n_cortes: int, horizonte_meses: int) -> list[date]:
    datas = pd.to_datetime(silver["data_resultado"])
    fim = datas.max()
    cortes: list[date] = []
    for i in range(n_cortes, 0, -1):
        corte = (fim - pd.DateOffset(months=horizonte_meses * i)).date().replace(day=1)
        if corte > datas.min().date():
            cortes.append(corte)
    return cortes


def _previsao_mediana_catalogo(
    treino: pd.DataFrame, item: pd.Series, corte: date
) -> Previsao:
    codigo = item.get("codigo_catalogo")
    if codigo is None or pd.isna(codigo):
        historico = treino.iloc[0:0]
    else:
        historico = treino[treino["codigo_catalogo"] == codigo]

    precos = historico["preco_unitario_canonico"].astype(float).to_numpy()
    if len(precos) < 3:
        return Previsao(
            id_externo=str(item["id_externo"]),
            alvo_atipico=bool(item.get("alvo_atipico", False)),
            estimador="mediana_catalogo",
            preco_real=float(item["preco_unitario_canonico"]),
            preco_previsto=None,
            inferior=None,
            superior=None,
            n_observacoes=len(precos),
            nivel_confianca="insuficiente",
            abstido=True,
            corte=corte,
        )

    inferior, superior = np.percentile(precos, [10, 90])
    return Previsao(
        id_externo=str(item["id_externo"]),
        alvo_atipico=bool(item.get("alvo_atipico", False)),
        estimador="mediana_catalogo",
        preco_real=float(item["preco_unitario_canonico"]),
        preco_previsto=float(np.median(precos)),
        inferior=float(inferior),
        superior=float(superior),
        n_observacoes=len(precos),
        nivel_confianca="media",
        abstido=False,
        corte=corte,
    )


def _previsao_cluster(
    treino: pd.DataFrame,
    atribuicao: pd.DataFrame,
    indice: IndiceClusters,
    estimador: EstimadorRobusto,
    item: pd.Series,
    corte: date,
) -> Previsao:
    cluster, _ = indice.buscar(str(item["descricao_original"]))
    if cluster is None:
        return Previsao(
            id_externo=str(item["id_externo"]),
            alvo_atipico=bool(item.get("alvo_atipico", False)),
            estimador="cluster_robusto",
            preco_real=float(item["preco_unitario_canonico"]),
            preco_previsto=None,
            inferior=None,
            superior=None,
            n_observacoes=0,
            nivel_confianca="insuficiente",
            abstido=True,
            corte=corte,
        )

    ids = atribuicao.loc[atribuicao["id_cluster"] == cluster.id_cluster, "id_externo"]
    historico = treino[treino["id_externo"].isin(ids)]

    estimativa = estimador.estimar_de_quadro(
        str(item["descricao_original"]),
        historico,
        cluster=cluster,
        data_referencia=corte,
        uf_alvo=str(item["uf"]) if pd.notna(item.get("uf")) else None,
    )

    abstido = not estimativa.utilizavel
    return Previsao(
        id_externo=str(item["id_externo"]),
        alvo_atipico=bool(item.get("alvo_atipico", False)),
        estimador="cluster_robusto",
        preco_real=float(item["preco_unitario_canonico"]),
        preco_previsto=None if abstido else float(estimativa.mediana),  # type: ignore[arg-type]
        inferior=None if abstido else float(estimativa.intervalo_inferior),  # type: ignore[arg-type]
        superior=None if abstido else float(estimativa.intervalo_superior),  # type: ignore[arg-type]
        n_observacoes=estimativa.n_observacoes_apos_corte,
        nivel_confianca=estimativa.nivel_confianca.value,
        abstido=abstido,
        corte=corte,
    )


def _marcar_alvos_atipicos(
    treino: pd.DataFrame,
    teste: pd.DataFrame,
    atribuicao: pd.DataFrame,
    indice: IndiceClusters,
    *,
    fator: float = 20.0,
) -> pd.DataFrame:
    """Marca itens de teste cujo preco e implausivel frente ao proprio historico.

    Dados abertos contem erro de lancamento - preco total digitado no campo de
    preco unitario, casa decimal deslocada. Quando o **alvo** da avaliacao esta
    errado, nenhuma previsao correta pode acertar, e a metrica mede a qualidade
    do cadastro em vez da qualidade do modelo.

    A marcacao usa apenas informacao de treino (mediana do cluster), portanto
    nao ha vazamento, e e identica para os dois estimadores, preservando a
    comparabilidade. Os itens ficam registrados - nao sao apagados - para que o
    trabalho possa reportar as metricas com e sem eles.
    """
    marcado = teste.copy()
    marcado["alvo_atipico"] = False

    medianas: dict[str, float] = {}
    for id_cluster, grupo in treino.merge(atribuicao, on="id_externo", how="inner").groupby(
        "id_cluster"
    ):
        medianas[str(id_cluster)] = float(grupo["preco_unitario_canonico"].median())

    atipicos = []
    for _, item in marcado.iterrows():
        cluster, _ = indice.buscar(str(item["descricao_original"]))
        if cluster is None:
            atipicos.append(False)
            continue
        referencia = medianas.get(cluster.id_cluster)
        preco = float(item["preco_unitario_canonico"])
        if referencia is None or referencia <= 0:
            atipicos.append(False)
            continue
        razao = preco / referencia
        atipicos.append(bool(razao > fator or razao < 1.0 / fator))

    marcado["alvo_atipico"] = atipicos
    return marcado


def rodar_backtest(
    silver: pd.DataFrame,
    *,
    n_cortes: int = 3,
    horizonte_meses: int = 3,
    limiar_cluster: float = 0.35,
    limiar_unificacao: float = 0.40,
    limiar_similaridade: float = 0.45,
    max_itens_teste: int = 400,
    semente: int = 42,
) -> ResultadoBacktest:
    """Executa o backtest e devolve previsoes e metricas agregadas."""
    if silver.empty:
        return ResultadoBacktest(pd.DataFrame(), pd.DataFrame())

    quadro = silver.copy()
    quadro["data_resultado"] = pd.to_datetime(quadro["data_resultado"])
    cortes = _cortes_temporais(quadro, n_cortes, horizonte_meses)
    if not cortes:
        raise ValueError("historico curto demais para backtesting temporal")

    gerador = np.random.default_rng(semente)
    estimador = EstimadorRobusto()
    previsoes: list[Previsao] = []

    for corte in cortes:
        marco = pd.Timestamp(corte)
        treino = quadro[quadro["data_resultado"] < marco]
        teste = quadro[
            (quadro["data_resultado"] >= marco)
            & (quadro["data_resultado"] < marco + pd.DateOffset(months=horizonte_meses))
        ]
        if treino.empty or teste.empty:
            log.warning("corte %s sem dados suficientes, ignorado", corte)
            continue

        if len(teste) > max_itens_teste:
            indices = gerador.choice(len(teste), size=max_itens_teste, replace=False)
            teste = teste.iloc[np.sort(indices)]

        # Agrupamento ajustado SO no treino: nenhuma informacao do futuro entra.
        agrupador = AgrupadorAglomerativo(limiar=limiar_cluster)
        atribuicao, clusters = agrupador.agrupar_quadro(treino)
        if limiar_unificacao > 0:
            atribuicao, clusters = unificar_clusters(
                clusters, atribuicao, limiar=limiar_unificacao
            )
        indice = IndiceClusters(clusters, limiar_minimo=limiar_similaridade)
        teste = _marcar_alvos_atipicos(treino, teste, atribuicao, indice)

        log.info(
            "corte %s | treino=%s teste=%s clusters=%s",
            corte,
            len(treino),
            len(teste),
            len(clusters),
        )

        for _, item in teste.iterrows():
            previsoes.append(_previsao_mediana_catalogo(treino, item, corte))
            previsoes.append(
                _previsao_cluster(treino, atribuicao, indice, estimador, item, corte)
            )

    tabela = pd.DataFrame([p.__dict__ for p in previsoes])
    return ResultadoBacktest(
        previsoes=tabela,
        por_estimador=_agregar(tabela),
        por_estimador_alvo_limpo=_agregar(tabela[~tabela["alvo_atipico"]]),
        cortes=cortes,
    )


def _agregar(previsoes: pd.DataFrame) -> pd.DataFrame:
    if previsoes.empty:
        return pd.DataFrame()

    linhas = []
    for nome, grupo in previsoes.groupby("estimador"):
        validos = grupo[~grupo["abstido"]]
        resultado = {
            "estimador": nome,
            "n_total": len(grupo),
            "taxa_abstencao": float(grupo["abstido"].mean()),
        }
        if validos.empty:
            resultado.update({"n": 0.0, "mape": float("nan")})
        else:
            resultado.update(
                metricas.resumo(
                    validos["preco_real"].to_numpy(),
                    validos["preco_previsto"].to_numpy(),
                    validos["inferior"].to_numpy(),
                    validos["superior"].to_numpy(),
                )
            )
        linhas.append(resultado)

    return pd.DataFrame(linhas).sort_values("estimador").reset_index(drop=True)
