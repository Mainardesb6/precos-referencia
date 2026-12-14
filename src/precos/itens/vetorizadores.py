"""Vetorizadores de descricao de item.

Duas implementacoes atendem a mesma porta ``Vetorizador``:

* ``VetorizadorTfIdf``  - n-gramas de caractere. Roda em CPU, sem rede, sem
  modelo baixado, e e surpreendentemente forte para texto com abreviacao e erro
  de digitacao, que e o caso de descricao de item de licitacao. E o baseline.
* ``VetorizadorEmbeddings`` - modelo denso multilingue. Captura sinonimia
  ("luva de procedimento" x "luva descartavel"), que o n-grama nao captura.

Ter os dois com a mesma interface e o que permite o capitulo de comparacao:
mesma pipeline, so troca o vetorizador.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

log = logging.getLogger(__name__)


class VetorizadorTfIdf:
    """TF-IDF de n-gramas de caractere, normalizado em L2."""

    nome = "tfidf_char"

    def __init__(self, *, ngramas: tuple[int, int] = (3, 5), min_df: int = 1) -> None:
        self._modelo = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=ngramas,
            min_df=min_df,
            sublinear_tf=True,
            norm="l2",
        )
        self._ajustado = False

    def ajustar(self, descricoes: Sequence[str]) -> None:
        self._modelo.fit(list(descricoes))
        self._ajustado = True

    def transformar(self, descricoes: Sequence[str]) -> np.ndarray:
        if not self._ajustado:
            raise RuntimeError("vetorizador nao ajustado: chame ajustar() primeiro")
        return np.asarray(self._modelo.transform(list(descricoes)).todense(), dtype=np.float32)

    def ajustar_transformar(self, descricoes: Sequence[str]) -> np.ndarray:
        matriz = self._modelo.fit_transform(list(descricoes))
        self._ajustado = True
        return np.asarray(matriz.todense(), dtype=np.float32)


class VetorizadorEmbeddings:
    """Embeddings densos via sentence-transformers (extra ``embeddings``)."""

    nome = "embeddings"

    def __init__(self, modelo: str = "paraphrase-multilingual-MiniLM-L12-v2") -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as erro:  # pragma: no cover
            raise RuntimeError(
                'sentence-transformers nao instalado: pip install -e ".[embeddings]"'
            ) from erro
        self._modelo = SentenceTransformer(modelo)

    def ajustar(self, descricoes: Sequence[str]) -> None:
        """Modelo pre-treinado: nada a ajustar. Mantido para cumprir a porta."""
        return None

    def transformar(self, descricoes: Sequence[str]) -> np.ndarray:  # pragma: no cover
        vetores = self._modelo.encode(
            list(descricoes), normalize_embeddings=True, show_progress_bar=False
        )
        return np.asarray(vetores, dtype=np.float32)

    def ajustar_transformar(self, descricoes: Sequence[str]) -> np.ndarray:  # pragma: no cover
        return self.transformar(descricoes)


def similaridade_cosseno(matriz: np.ndarray) -> np.ndarray:
    """Matriz de similaridade por cosseno de vetores ja normalizados em L2."""
    normas = np.linalg.norm(matriz, axis=1, keepdims=True)
    normas[normas == 0] = 1.0
    unitarios = matriz / normas
    return np.clip(unitarios @ unitarios.T, -1.0, 1.0)
