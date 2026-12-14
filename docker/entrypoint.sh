#!/bin/sh
# Ponto de entrada do container.
#
#   api       (padrao) sobe a API. Se a base estiver vazia, instala a que
#             PRECOS_BASE_URL apontar; se nao houver e PRECOS_SEED_SINTETICO=1,
#             gera a sintetica
#   pipeline  roda bronze -> silver -> gold e encerra
#   coleta    coleta precos praticados por classe CATMAT e encerra
#   coleta-pncp  coleta pelas contratacoes do PNCP (fonte de cobertura)
#   avaliacao roda o backtesting e encerra
#
# Separar API de trabalho em lote e deliberado: a API e um processo longo e
# somente leitura; coleta e pipeline sao tarefas agendadas que terminam.

set -eu

GOLD="${PRECOS_DATA_DIR:-/dados}/gold/clusters.json"
PORTA="${PORT:-8000}"
TRABALHADORES="${PRECOS_WORKERS:-2}"

baixar_base_publicada() {
    # A base pronta mora numa release do repositorio, nao num disco. Isso
    # dispensa volume persistente, versiona a base junto com o codigo e deixa
    # a API subir em plano gratuito com dados reais - e nao sinteticos.
    [ -n "${PRECOS_BASE_URL:-}" ] || return 1
    [ ! -f "$GOLD" ] || return 0

    # Python em vez de curl: a imagem nao precisa de um binario a mais so
    # para isto, e o passo nao pode depender de pacote ausente no boot.
    python scripts/instalar_base.py "$PRECOS_BASE_URL" "${PRECOS_DATA_DIR:-/dados}" \
        || { echo "[entrypoint] seguindo sem a base publicada" >&2; return 1; }
    return 0
}

semear_se_vazio() {
    if [ ! -f "$GOLD" ] && [ "${PRECOS_SEED_SINTETICO:-0}" = "1" ]; then
        echo "[entrypoint] base vazia e PRECOS_SEED_SINTETICO=1: gerando base sintetica"
        python scripts/gerar_dados_sinteticos.py --n-contratacoes "${PRECOS_SEED_CONTRATACOES:-1200}"
        python scripts/rodar_pipeline.py
    fi
}

case "${1:-api}" in
    api)
        baixar_base_publicada || true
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
        exec python scripts/coletar_precos.py "$@"
        ;;
    coleta-pncp)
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
