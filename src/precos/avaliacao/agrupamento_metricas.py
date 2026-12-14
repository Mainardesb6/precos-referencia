"""Metricas de qualidade do agrupamento de itens.

Com base rotulada - a base sintetica, ou uma amostra validada manualmente -
e possivel medir o agrupamento como um problema de record linkage:

* **precisao par a par**: dos pares que o sistema juntou, quantos sao de fato
  o mesmo item. Precisao baixa polui a estatistica de preco com item diferente.
* **recall par a par**: dos pares que sao o mesmo item, quantos o sistema
  juntou. Recall baixo joga observacoes fora e reduz o n da estimativa.
* **homogeneidade e completude**: versao entropia das duas acima.

Na pratica administrativa, precisao importa mais que recall: comparar luva
cirurgica com luva de procedimento gera preco de referencia errado, enquanto
perder algumas observacoes apenas reduz a confianca declarada.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from sklearn.metrics import (
    adjusted_rand_score,
    homogeneity_completeness_v_measure,
)


def _pares_mesmo_grupo(rotulos: np.ndarray) -> set[tuple[int, int]]:
    pares: set[tuple[int, int]] = set()
    for valor in np.unique(rotulos):
        indices = np.where(rotulos == valor)[0]
        for i in range(len(indices)):
            for j in range(i + 1, len(indices)):
                pares.add((int(indices[i]), int(indices[j])))
    return pares


def metricas_pares(verdadeiro: Sequence, previsto: Sequence) -> dict[str, float]:
    """Precisao, recall e F1 par a par entre o agrupamento real e o previsto."""
    verdadeiro_arr = np.asarray([str(v) for v in verdadeiro])
    previsto_arr = np.asarray([str(p) for p in previsto])
    if len(verdadeiro_arr) != len(previsto_arr):
        raise ValueError("rotulos de tamanhos diferentes")

    pares_reais = _pares_mesmo_grupo(verdadeiro_arr)
    pares_previstos = _pares_mesmo_grupo(previsto_arr)

    if not pares_previstos:
        precisao = float("nan")
    else:
        precisao = len(pares_reais & pares_previstos) / len(pares_previstos)
    recall = len(pares_reais & pares_previstos) / len(pares_reais) if pares_reais else float("nan")

    f1 = (
        2 * precisao * recall / (precisao + recall)
        if precisao == precisao and recall == recall and (precisao + recall) > 0
        else float("nan")
    )

    homogeneidade, completude, v_medida = homogeneity_completeness_v_measure(
        verdadeiro_arr, previsto_arr
    )

    return {
        "n_itens": float(len(verdadeiro_arr)),
        "n_grupos_reais": float(len(np.unique(verdadeiro_arr))),
        "n_grupos_previstos": float(len(np.unique(previsto_arr))),
        "precisao_pares": float(precisao),
        "recall_pares": float(recall),
        "f1_pares": float(f1),
        "homogeneidade": float(homogeneidade),
        "completude": float(completude),
        "v_medida": float(v_medida),
        "rand_ajustado": float(adjusted_rand_score(verdadeiro_arr, previsto_arr)),
    }
