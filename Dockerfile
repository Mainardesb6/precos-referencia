# Imagem da API de estimativa de preco de referencia.
# Multi-stage: as dependencias sao resolvidas em um estagio e copiadas para a
# imagem final, que nao carrega ferramenta de build.

FROM python:3.12-slim AS build

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Camada de dependencias separada do codigo: alterar um .py nao reinstala tudo.
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip \
 && /opt/venv/bin/pip install .


FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    PRECOS_DATA_DIR=/dados

RUN useradd --create-home --uid 10001 precos \
 && mkdir -p /dados/bronze /dados/silver /dados/gold \
 && chown -R precos:precos /dados

COPY --from=build /opt/venv /opt/venv

WORKDIR /app
COPY --chown=precos:precos src ./src
COPY --chown=precos:precos scripts ./scripts
COPY --chown=precos:precos docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

USER precos
EXPOSE 8000

# A base vive em volume, nao na imagem: trocar os dados nao exige novo deploy.
VOLUME ["/dados"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=4).status == 200 else 1)"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["api"]
