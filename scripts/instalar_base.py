#!/usr/bin/env python3
"""Instala no diretorio de dados uma base previamente publicada.

    python scripts/instalar_base.py https://github.com/.../base-2026.12.tar.gz

Serve ao desenho em que a base pronta mora numa release do repositorio, e nao
num disco persistente: a API baixa no boot, roda com dados reais em plano
gratuito e a base fica versionada junto com o codigo que a produziu. Em troca,
perde-se escrita - o que nao custa nada aqui, porque a API so le.

Usa a biblioteca padrao de proposito: a imagem nao precisa de curl so para
isto, e o passo nao pode depender de pacote que falte no contexto de boot.
"""

from __future__ import annotations

import os
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

TEMPO_LIMITE = 60
MEMBROS_PERMITIDOS = ("bronze/", "silver/", "gold/")


def _seguro(tar: tarfile.TarFile, destino: Path) -> list[tarfile.TarInfo]:
    """Membros que ficam dentro do destino e nas camadas esperadas.

    Um .tar.gz baixado da rede e dado nao confiavel, mesmo vindo da propria
    release: caminho com '..' ou absoluto escreveria fora do destino.
    """
    permitidos: list[tarfile.TarInfo] = []
    raiz = destino.resolve()
    for membro in tar.getmembers():
        if membro.isdev() or membro.issym() or membro.islnk():
            continue
        nome = membro.name.lstrip("./")
        if not nome.startswith(MEMBROS_PERMITIDOS):
            continue
        alvo = (raiz / nome).resolve()
        if not alvo.is_relative_to(raiz):
            continue
        permitidos.append(membro)
    return permitidos


def instalar(url: str, destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    print(f"[base] baixando {url}")
    try:
        with (
            urllib.request.urlopen(url, timeout=TEMPO_LIMITE) as resposta,  # noqa: S310
            tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as arquivo,
        ):
            arquivo.write(resposta.read())
            caminho = Path(arquivo.name)
    except (urllib.error.URLError, TimeoutError, OSError) as erro:
        print(f"[base] download falhou: {erro}", file=sys.stderr)
        return 1

    try:
        with tarfile.open(caminho, "r:gz") as tar:
            membros = _seguro(tar, destino)
            if not membros:
                print("[base] nada instalavel no arquivo", file=sys.stderr)
                return 1
            tar.extractall(destino, members=membros, filter="data")
    except (tarfile.TarError, OSError) as erro:
        print(f"[base] arquivo ilegivel: {erro}", file=sys.stderr)
        return 1
    finally:
        caminho.unlink(missing_ok=True)

    print(f"[base] {len(membros)} membro(s) instalado(s) em {destino}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    padrao = os.environ.get("PRECOS_DATA_DIR", "/dados")
    destino = Path(sys.argv[2] if len(sys.argv) > 2 else padrao)
    return instalar(sys.argv[1], destino)


if __name__ == "__main__":
    raise SystemExit(main())
