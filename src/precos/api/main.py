"""API HTTP de consulta de preco de referencia.

A API nao calcula nada: traduz HTTP para o servico de aplicacao e de volta.
Toda regra vive em ``precos.estimativa``.

Executar:
    uvicorn precos.api.main:app --reload --port 8000
Documentacao interativa: http://localhost:8000/docs
"""

from __future__ import annotations

import unicodedata
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from precos.dominio.erros import ItemNaoEncontrado
from precos.dominio.modelos import Estimativa
from precos.estimativa.gold import ler_clusters, resumo_clusters
from precos.estimativa.servico import ServicoEstimativa

app = FastAPI(
    title="Estimativa de preco de referencia",
    description=(
        "Estima faixa de preco de referencia para contratacoes publicas a partir "
        "de dados abertos. Subsidio tecnico: nao substitui a analise do setor "
        "requisitante nem a pesquisa de precos prevista na legislacao."
    ),
    version="0.1.0",
)

_servico = ServicoEstimativa()

ESTATICOS = Path(__file__).parent / "static"


def _nome_de_arquivo(texto: str, limite: int = 60) -> str:
    """Nome seguro para o cabecalho HTTP.

    Cabecalho HTTP e latin-1: um acento no filename derruba a resposta com
    UnicodeDecodeError. Normalizamos para ASCII antes de montar o cabecalho.
    """
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    limpo = "".join(c if c.isalnum() or c in " -_" else "" for c in sem_acento)
    return "-".join(limpo.split())[:limite] or "item"


@app.get("/", include_in_schema=False)
def pagina_inicial() -> FileResponse:
    """Interface web. A raiz e a pagina de consulta, nao a documentacao."""
    return FileResponse(ESTATICOS / "index.html")


@app.get("/saude", tags=["infra"])
def saude() -> dict:
    """Checagem de disponibilidade e de base carregada."""
    _servico.carregar()
    clusters = ler_clusters(_servico.config.gold)
    return {
        "status": "ok" if _servico.pronto else "base_vazia",
        "clusters": len(clusters),
        "base_sintetica": _servico.base_sintetica,
        "resumo": resumo_clusters(clusters),
    }


@app.get("/estimativa", response_model=Estimativa, tags=["consulta"])
def estimativa(
    descricao: str = Query(..., min_length=5, description="Descricao do item a cotar"),
    uf: str | None = Query(None, min_length=2, max_length=2, description="UF da contratacao"),
    data_referencia: date | None = Query(None, description="Data-base da correcao monetaria"),
    limiar: float = Query(0.45, ge=0.0, le=1.0, description="Similaridade minima aceita"),
) -> Estimativa:
    """Faixa de preco estimada, com as fontes que a embasaram."""
    try:
        resultado = _servico.consultar(
            descricao, uf=uf, data_referencia=data_referencia, limiar_similaridade=limiar
        )
    except ItemNaoEncontrado as erro:
        raise HTTPException(status_code=503, detail=str(erro)) from erro
    return resultado.estimativa


@app.get("/estimativa/relatorio", response_class=PlainTextResponse, tags=["consulta"])
def relatorio(
    descricao: str = Query(..., min_length=5),
    uf: str | None = Query(None, min_length=2, max_length=2),
    data_referencia: date | None = Query(None),
    download: bool = Query(False, description="Devolve como arquivo para download"),
) -> PlainTextResponse:
    """Relatorio em Markdown, pronto para juntar ao processo administrativo."""
    try:
        resultado = _servico.consultar(descricao, uf=uf, data_referencia=data_referencia)
    except ItemNaoEncontrado as erro:
        raise HTTPException(status_code=503, detail=str(erro)) from erro

    texto = _servico.relatorio_markdown(resultado)
    cabecalhos = {}
    if download:
        cabecalhos["Content-Disposition"] = (
            f'attachment; filename="estimativa-{_nome_de_arquivo(descricao)}.md"'
        )
    return PlainTextResponse(
        texto, media_type="text/markdown; charset=utf-8", headers=cabecalhos
    )


# Montado por ultimo: as rotas acima tem precedencia sobre os arquivos.
app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")
