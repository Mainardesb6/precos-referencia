#!/bin/sh
# Ponto de entrada do container.
#
#   api       (padrao) sobe a API; se o volume estiver vazio e
#             PRECOS_SEED_SINTETICO=1, gera a base sintetica antes
#   pipeline  roda bronze -> silver -> gold e encerra
#   coleta    coleta das APIs publicas e encerra (passe os argumentos)
#   avaliacao roda o backtesting e encerra
#
# Separar API de trabalho em lote e deliberado: a API e um processo longo e
# somente leitura; coleta e pipeline sao tarefas agendadas que terminam.

set -eu

GOLD="${PRECOS_DATA_DIR:-/dados}/gold/clusters.json"
PORTA="${PORT:-8000}"
TRABALHADORES="${PRECOS_WORKERS:-2}"

semear_se_vazio() {
    if [ ! -f "$GOLD" ] && [ "${PRECOS_SEED_SINTETICO:-0}" = "1" ]; then
        echo "[entrypoint] base vazia e PRECOS_SEED_SINTETICO=1: gerando base sintetica"
        python scripts/gerar_dados_sinteticos.py --n-contratacoes "${PRECOS_SEED_CONTRATACOES:-1200}"
        python scripts/rodar_pipeline.py
    fi
}

case "${1:-api}" in
    api)
        semear_se_vazio
        if [ ! -f "$GOLD" ]; then
            echo "[entrypoint] AVISO: $GOLD nao existe." >&2
            echo "[entrypoint] A API vai subir e /saude respondera 'base_vazia'." >&2
            echo "[entrypoint] Rode 'coleta' e 'pipeline' para popular o volume." >&2
        fi
        echo "[entrypoint] subindo API na porta $PORTA com $TRABALHADORES worker(s)"
        exec uvicorn precos.api.main:app \
            --host 0.0.0.0 \
            --port "$PORTA" \
            --workers "$TRABALHADORES" \
            --proxy-headers \
            --forwarded-allow-ips '*'
        ;;
    pipeline)
        exec python scripts/rodar_pipeline.py
        ;;
    coleta)
        shift
        exec python scripts/coletar.py "$@"
        ;;
    avaliacao)
        shift
        exec python scripts/rodar_avaliacao.py "$@"
        ;;
    *)
        exec "$@"
        ;;
esac
