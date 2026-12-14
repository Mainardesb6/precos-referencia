"""Normalizacao textual e de unidades.

E aqui que o projeto ganha ou perde. O mesmo item aparece como
``CX C/ 100 UN LUVA PROCEDIMENTO TAM M``, ``luva de procedimento m caixa com
100 unidades`` e ``LUVA PROC. NAO CIRURGICA, TAMANHO MEDIO, CAIXA 100``.
Sem padronizar texto, unidade e embalagem, qualquer estatistica de preco
compara coisas diferentes.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

# ---------------------------------------------------------------- dicionarios

ABREVIACOES: dict[str, str] = {
    "cx": "caixa",
    "cxa": "caixa",
    "pct": "pacote",
    "pc": "pacote",
    "un": "unidade",
    "und": "unidade",
    "unid": "unidade",
    "uni": "unidade",
    "pca": "peca",
    "pç": "peca",
    "fr": "frasco",
    "frc": "frasco",
    "amp": "ampola",
    "fl": "folha",
    "flh": "folha",
    "rm": "resma",
    "gl": "galao",
    "lt": "litro",
    "ltr": "litro",
    "kgs": "kg",
    "mts": "metro",
    "mt": "metro",
    "proc": "procedimento",
    "proced": "procedimento",
    "cirurg": "cirurgico",
    "hosp": "hospitalar",
    "desc": "descartavel",
    "tam": "tamanho",
    "ref": "referencia",
    "aprox": "aproximadamente",
    "med": "medio",
    "p": "pequeno",
    "m": "medio",
    "g": "grande",
    "c": "com",
    "s": "sem",
}

# Abreviacoes de uma letra sao ambiguas (``g`` pode ser grama ou grande):
# expandimos apenas quando aparecem isoladas apos ``tamanho``.
AMBIGUAS = {"p", "m", "g", "c", "s"}

UNIDADES_CANONICAS: dict[str, str] = {
    "unidade": "unidade",
    "peca": "unidade",
    "par": "par",
    "caixa": "caixa",
    "pacote": "pacote",
    "fardo": "fardo",
    "resma": "resma",
    "folha": "folha",
    "frasco": "frasco",
    "ampola": "ampola",
    "galao": "galao",
    "litro": "litro",
    "ml": "mililitro",
    "mililitro": "mililitro",
    "kg": "quilograma",
    "quilo": "quilograma",
    "quilograma": "quilograma",
    "g": "grama",
    "grama": "grama",
    "metro": "metro",
    "m2": "metro_quadrado",
    "mes": "mes",
    "hora": "hora",
    "servico": "servico",
    "posto": "posto",
}

STOPWORDS = {
    "de", "da", "do", "das", "dos", "e", "ou", "para", "com", "sem", "em", "no",
    "na", "nos", "nas", "a", "o", "as", "os", "por", "ao", "aos", "tipo",
    "conforme", "referencia", "aproximadamente", "demais", "especificacoes",
    "edital", "termo", "anexo", "cor", "qualidade", "primeira", "linha",
}

# Marcas e expressoes que atrapalham a comparacao de itens equivalentes.
RUIDO = re.compile(
    r"\b(marca|modelo|fabricante|similar|equivalente|ou superior|de melhor qualidade)\b"
)

# Unidades CONTAVEIS: o numero que as acompanha e quantidade de itens na
# embalagem. Massa e volume (g, kg, ml, l) NAO sao contaveis - "embalagem 500 g"
# e meio quilo de cafe, nao 500 pacotes. Confundir os dois multiplica o preco
# por 500 e foi a maior fonte de erro de normalizacao medida na calibracao.
CONTAVEIS = (
    r"unidade|unidades|un|und|unid|folha|folhas|fl|peca|pecas|pc|par|pares"
    r"|ampola|ampolas|comprimido|comprimidos|envelope|envelopes"
    r"|resma|resmas|rolo|rolos|tubo|tubos"
)
NAO_CONTAVEIS = r"g|gr|grama|gramas|kg|mg|ml|l|lt|litro|litros|m|m2|cm|mm|metro|metros"

# "caixa com 100", "cx c/ 50 un", "pacote 500 folhas", "embalagem de 12"
PADRAO_EMBALAGEM = re.compile(
    r"\b(?:caixa|cx|pacote|pct|fardo|embalagem|emb|resma|rolo|kit|blister)\b"
    rf"[^0-9]{{0,12}}(\d{{1,5}})\s*(?:({CONTAVEIS})\b|({NAO_CONTAVEIS})\b|$|[^a-z0-9])"
)
PADRAO_COM_N = re.compile(rf"\bcom\s+(\d{{1,5}})\s*(?:{CONTAVEIS})\b")

_NAO_ALFANUM = re.compile(r"[^a-z0-9\s]")
_ESPACOS = re.compile(r"\s+")
_NUMERO_UNIDADE = re.compile(r"(\d)\s*(ml|l|g|kg|mg|cm|mm|m|un|fl)\b")
# "a-4" -> "a4", "n-95" -> "n95": codigo de especificacao nao deve quebrar.
_CODIGO_HIFEN = re.compile(r"\b([a-z]{1,3})-(\d{1,4})\b")
# Sufixos de genero e numero: "media"/"medio", "folhas"/"folha" devem casar.
_SUFIXOS = ("coes", "cao", "oes", "eis", "ns", "es", "s")


# ------------------------------------------------------------------ funcoes


def remover_acentos(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def limpar(texto: str) -> str:
    """Minusculas, sem acento, sem pontuacao solta, espacos colapsados."""
    base = remover_acentos(texto).lower()
    base = base.replace("c/", " com ").replace("s/", " sem ").replace("p/", " para ")
    base = RUIDO.sub(" ", base)
    base = _CODIGO_HIFEN.sub(r"\1\2", base)
    base = _NAO_ALFANUM.sub(" ", base)
    base = _NUMERO_UNIDADE.sub(r"\1 \2", base)
    return _ESPACOS.sub(" ", base).strip()


def expandir_abreviacoes(tokens: list[str]) -> list[str]:
    expandidos: list[str] = []
    for posicao, token in enumerate(tokens):
        if token in AMBIGUAS:
            anterior = tokens[posicao - 1] if posicao else ""
            if anterior in {"tamanho", "tam"}:
                expandidos.append(ABREVIACOES.get(token, token))
            else:
                expandidos.append(token)
            continue
        expandidos.append(ABREVIACOES.get(token, token))
    return expandidos


def extrair_fator_embalagem(texto_limpo: str) -> float:
    """Quantas unidades vem na embalagem cotada (1.0 quando nao ha indicacao).

    Dividir o preco por esse fator e o que torna ``caixa com 100`` comparavel
    com ``unidade``.
    """
    achado = PADRAO_COM_N.search(texto_limpo)
    if achado:
        valor = int(achado.group(1))
        if 1 < valor <= 100_000:
            return float(valor)

    for achado in PADRAO_EMBALAGEM.finditer(texto_limpo):
        # grupo 3 preenchido = a unidade seguinte e massa ou volume: o numero
        # descreve o conteudo da embalagem, nao a quantidade de itens.
        if achado.group(3):
            continue
        valor = int(achado.group(1))
        if 1 < valor <= 100_000:
            return float(valor)
    return 1.0


def unidade_canonica(unidade_bruta: str | None, texto_limpo: str) -> str | None:
    """Mapeia a unidade declarada para o vocabulario canonico.

    Quando a fonte nao traz unidade, tenta inferir do proprio texto.
    """
    if unidade_bruta:
        chave = limpar(unidade_bruta)
        chave = _ESPACOS.sub(" ", chave).strip()
        chave = ABREVIACOES.get(chave, chave)
        if chave in UNIDADES_CANONICAS:
            return UNIDADES_CANONICAS[chave]
    for token in texto_limpo.split():
        candidato = ABREVIACOES.get(token, token)
        if candidato in UNIDADES_CANONICAS:
            return UNIDADES_CANONICAS[candidato]
    return None


def radicalizar(token: str) -> str:
    """Radicalizacao leve: dobra plural e genero sem dependencia externa.

    Nao e um stemmer linguistico; o objetivo e so garantir que variacoes
    triviais da mesma palavra cheguem ao mesmo token ("folhas" -> "folh").
    Tokens curtos e numericos ficam intactos.
    """
    if len(token) <= 3 or token.isdigit():
        return token
    for sufixo in _SUFIXOS:
        if token.endswith(sufixo) and len(token) - len(sufixo) >= 3:
            token = token[: -len(sufixo)]
            break
    if len(token) > 3 and token[-1] in "aoe":
        token = token[:-1]
    return token


def tokenizar(texto_limpo: str, *, remover_stopwords: bool = True) -> tuple[str, ...]:
    tokens = expandir_abreviacoes(texto_limpo.split())
    if remover_stopwords:
        tokens = [t for t in tokens if t not in STOPWORDS and len(t) > 1]
    tokens = [radicalizar(t) for t in tokens]
    # Ordena para que a mesma descricao em ordem diferente gere a mesma chave,
    # mantendo duplicatas (a repeticao carrega informacao de enfase).
    return tuple(sorted(tokens))


@dataclass(frozen=True)
class ResultadoNormalizacao:
    descricao_limpa: str
    descricao_normalizada: str
    tokens: tuple[str, ...]
    unidade: str | None
    fator_embalagem: float
    preco_canonico: Decimal


def normalizar_item(
    descricao: str,
    unidade_bruta: str | None,
    preco_unitario: Decimal,
) -> ResultadoNormalizacao:
    """Normaliza descricao, unidade e preco de um item."""
    limpo = limpar(descricao)
    fator = extrair_fator_embalagem(limpo)
    unidade = unidade_canonica(unidade_bruta, limpo)
    tokens = tokenizar(limpo)

    preco_canonico = preco_unitario
    if fator > 1:
        preco_canonico = (preco_unitario / Decimal(str(fator))).quantize(Decimal("0.000001"))

    return ResultadoNormalizacao(
        descricao_limpa=limpo,
        descricao_normalizada=" ".join(tokens),
        tokens=tokens,
        unidade=unidade,
        fator_embalagem=fator,
        preco_canonico=preco_canonico,
    )
