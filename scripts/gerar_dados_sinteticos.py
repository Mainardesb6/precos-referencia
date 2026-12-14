#!/usr/bin/env python3
"""Gera uma base sintetica de itens homologados, com os defeitos dos dados reais.

Serve para: (a) desarrollar e testar o pipeline sem depender das APIs publicas,
(b) ter verdade conhecida - o preco "real" de cada item e sorteado de um valor
base conhecido, o que permite medir o erro do estimador contra o alvo
verdadeiro, e nao apenas contra uma amostra.

Defeitos reproduzidos de proposito: descricoes em variantes e abreviacoes,
embalagens diferentes para o mesmo item, codigo de catalogo ausente, unidade
ausente, erro de digitacao de preco (x100 e /100) e deriva inflacionaria.

Uso:
    python scripts/gerar_dados_sinteticos.py --n-contratacoes 1200 --seed 42
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from precos.config import carregar_config  # noqa: E402
from precos.dominio.modelos import Fonte, ItemContratado, TipoCatalogo  # noqa: E402
from precos.ingestao.bronze import gravar_bronze  # noqa: E402

# (codigo, nome, unidade, preco_base, fatores_embalagem, variantes de descricao)
CATALOGO: list[tuple[str, str, str, float, tuple[int, ...], tuple[str, ...]]] = [
    ("150001", "luva de procedimento", "CAIXA", 45.00, (100,), (
        "LUVA PROCEDIMENTO NAO CIRURGICA TAM {tam}, CX C/ {emb} UN",
        "Luva de procedimento em latex, tamanho {tam}, caixa com {emb} unidades",
        "luva proced. descartavel tam {tam} cx {emb}un",
        "LUVA PARA PROCEDIMENTO, LATEX, TAMANHO {tam}, EMBALAGEM {emb} UNIDADES",
    )),
    ("150002", "papel sulfite a4", "RESMA", 24.50, (500,), (
        "PAPEL SULFITE A-4 75 G/M2 RESMA {emb} FOLHAS",
        "Papel A4 branco 75g, resma c/ {emb} fl",
        "papel sulfite branco a4 75 gramas resma {emb} folhas",
        "PAPEL OFICIO A4, ALCALINO, 75G/M2, PCT {emb} FOLHAS",
    )),
    ("150003", "alcool etilico 70", "FRASCO", 9.80, (1,), (
        "ALCOOL ETILICO HIDRATADO 70% FRASCO 1 LITRO",
        "Alcool 70 INPM, frasco de 1L",
        "alcool etilico 70% liquido fr 1000ml",
    )),
    ("150004", "mascara pff2", "CAIXA", 62.00, (50,), (
        "MASCARA DE PROTECAO RESPIRATORIA PFF2 N-95, CAIXA C/ {emb}",
        "Mascara PFF2 sem valvula, cx {emb} un",
        "mascara respirador pff2 n95 caixa com {emb} unidades",
    )),
    ("150005", "caneta esferografica azul", "CAIXA", 28.00, (50,), (
        "CANETA ESFEROGRAFICA AZUL CORPO TRANSPARENTE CX {emb} UN",
        "Caneta esferografica, tinta azul, caixa com {emb} unidades",
        "caneta esferog. azul escrita media cx c/ {emb}",
    )),
    ("150006", "cafe torrado e moido", "PACOTE", 21.90, (1,), (
        "CAFE TORRADO E MOIDO, EMBALAGEM 500G, TIPO TRADICIONAL",
        "Cafe em po torrado e moido pct 500 gramas",
        "cafe torrado moido 500g pacote almofada",
    )),
    ("150007", "detergente neutro", "FRASCO", 3.40, (1,), (
        "DETERGENTE LIQUIDO NEUTRO FRASCO 500ML",
        "Detergente neutro 500 ml fr",
        "detergente liquido lava loucas neutro 500ml",
    )),
    ("150008", "seringa descartavel 10ml", "CAIXA", 38.50, (100,), (
        "SERINGA DESCARTAVEL 10ML COM AGULHA, CX {emb} UN",
        "Seringa 10 ml descartavel c/ agulha caixa {emb}",
        "seringa desc. 10ml s/ agulha cx c/ {emb} unidades",
    )),
    ("150009", "toner impressora laser", "UNIDADE", 310.00, (1,), (
        "TONER PARA IMPRESSORA LASER, RENDIMENTO 3000 PAGINAS",
        "Cartucho de toner compativel, 3.000 paginas, unidade",
        "toner laser preto 3000 pag un",
    )),
    ("150010", "cadeira giratoria", "UNIDADE", 680.00, (1,), (
        "CADEIRA GIRATORIA COM BRACOS, ASSENTO ESTOFADO, BASE 5 RODIZIOS",
        "Cadeira de escritorio giratoria c/ bracos, estofada",
        "cadeira giratoria executiva com apoio de braco",
    )),
    ("150011", "agua mineral 20l", "UNIDADE", 14.00, (1,), (
        "AGUA MINERAL NATURAL SEM GAS GALAO 20 LITROS",
        "Agua mineral galao 20L (vasilhame nao incluso)",
        "agua mineral s/ gas gl 20 litros",
    )),
    ("150012", "papel toalha interfolhado", "FARDO", 72.00, (1000,), (
        "PAPEL TOALHA INTERFOLHADO 2 DOBRAS, FARDO {emb} FOLHAS",
        "Papel toalha interfolha branco fd c/ {emb} fl",
        "papel toalha interfolhado 100% celulose fardo {emb} folhas",
    )),
    ("150013", "cimento portland", "UNIDADE", 42.00, (1,), (
        "CIMENTO PORTLAND CP-II-Z-32, SACO 50 KG",
        "Cimento portland composto saco 50kg",
        "cimento cp ii 32 sc 50 kg",
    )),
    ("150014", "tinta acrilica", "UNIDADE", 265.00, (1,), (
        "TINTA ACRILICA FOSCA PREMIUM, LATA 18 LITROS, COR BRANCO",
        "Tinta acrilica branca fosca lata 18L",
        "tinta acrilica premium 18 litros branco neve",
    )),
    ("150015", "lampada led 18w", "UNIDADE", 19.50, (1,), (
        "LAMPADA LED TUBULAR 18W BIVOLT 6500K",
        "Lampada led tubular 18 w bivolt branca",
        "lamp. led tubular t8 18w 6500k bivolt",
    )),
]

TAMANHOS = ("P", "M", "G")
UFS = (("PR", 0.98), ("SP", 1.04), ("SC", 1.01), ("RS", 1.00), ("MG", 1.02))
MODALIDADES = ("Pregao Eletronico", "Dispensa Eletronica", "Concorrencia Eletronica")
ORGAOS = [(f"{10_000_000 + i * 1111:08d}000199", f"Orgao Publico {i:02d}") for i in range(18)]

INFLACAO_ANUAL = 0.055
PROB_SEM_CATALOGO = 0.12
PROB_SEM_UNIDADE = 0.18
PROB_ERRO_DIGITACAO = 0.015
PROB_VARIACAO_EMBALAGEM = 0.25


def _ruido_digitacao(texto: str, gerador: np.random.Generator) -> str:
    """Introduz ruido tipografico leve, como nos dados reais."""
    if gerador.random() > 0.15 or len(texto) < 12:
        return texto
    posicao = int(gerador.integers(4, len(texto) - 2))
    return texto[:posicao] + texto[posicao + 1 :]


def gerar(
    n_contratacoes: int, semente: int, inicio: date, fim: date
) -> tuple[list[ItemContratado], dict]:
    gerador = np.random.default_rng(semente)
    itens: list[ItemContratado] = []
    verdade: dict[str, dict] = {}
    dias = (fim - inicio).days

    for n in range(n_contratacoes):
        orgao_cnpj, orgao_nome = ORGAOS[int(gerador.integers(0, len(ORGAOS)))]
        uf, fator_uf = UFS[int(gerador.integers(0, len(UFS)))]
        modalidade = MODALIDADES[int(gerador.integers(0, len(MODALIDADES)))]
        data_resultado = inicio + timedelta(days=int(gerador.integers(0, dias + 1)))
        id_contratacao = f"SIN-{data_resultado.year}-{n:06d}"

        for sequencial in range(1, int(gerador.integers(1, 6))):
            codigo, nome, unidade, preco_base, embalagens, variantes = CATALOGO[
                int(gerador.integers(0, len(CATALOGO)))
            ]

            emb = int(embalagens[0])
            if emb > 1 and gerador.random() < PROB_VARIACAO_EMBALAGEM:
                emb = int(emb * float(gerador.choice([0.5, 2.0])))

            variante = variantes[int(gerador.integers(0, len(variantes)))]
            descricao = variante.format(emb=emb, tam=TAMANHOS[int(gerador.integers(0, 3))])
            descricao = _ruido_digitacao(descricao, gerador)

            # Deriva inflacionaria desde o inicio da serie.
            meses = (data_resultado.year - inicio.year) * 12 + (
                data_resultado.month - inicio.month
            )
            fator_tempo = (1 + INFLACAO_ANUAL) ** (meses / 12)

            quantidade = float(gerador.choice([10, 20, 50, 100, 200, 500, 1000]))
            # Desconto por escala, limitado a 12%.
            fator_escala = float(max(0.88, 1.0 - 0.02 * np.log10(max(quantidade, 1))))

            preco_unidade = preco_base / float(embalagens[0])
            preco_verdadeiro = (
                preco_unidade * emb * fator_uf * fator_tempo * fator_escala
            )
            preco = preco_verdadeiro * float(gerador.lognormal(0.0, 0.09))

            if gerador.random() < PROB_ERRO_DIGITACAO:
                preco *= float(gerador.choice([100.0, 0.01]))

            id_externo = f"sintetico:{id_contratacao}:{sequencial}"
            itens.append(
                ItemContratado(
                    id_externo=id_externo,
                    fonte=Fonte.SINTETICO,
                    id_contratacao=id_contratacao,
                    descricao=descricao,
                    codigo_catalogo=None if gerador.random() < PROB_SEM_CATALOGO else codigo,
                    tipo_catalogo=TipoCatalogo.MATERIAL,
                    grupo_catalogo=codigo[:4],
                    unidade_medida=None if gerador.random() < PROB_SEM_UNIDADE else unidade,
                    quantidade=quantidade,
                    preco_unitario=Decimal(str(round(preco, 4))),
                    data_resultado=data_resultado,
                    uf=uf,
                    municipio=None,
                    orgao_cnpj=orgao_cnpj,
                    orgao_nome=orgao_nome,
                    modalidade=modalidade,
                    fornecedor_cnpj=f"{90_000_000 + int(gerador.integers(0, 40)) * 7:08d}000188",
                )
            )
            verdade[id_externo] = {
                "codigo": codigo,
                "nome": nome,
                "preco_verdadeiro_embalagem": round(preco_verdadeiro, 6),
                "preco_verdadeiro_unidade": round(preco_verdadeiro / emb, 6),
                "fator_embalagem": emb,
            }

    return itens, verdade


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera base sintetica de itens homologados")
    parser.add_argument("--n-contratacoes", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--inicio", default="2024-01-01")
    parser.add_argument("--fim", default="2026-11-30")
    args = parser.parse_args()

    config = carregar_config()
    itens, verdade = gerar(
        args.n_contratacoes,
        args.seed,
        date.fromisoformat(args.inicio),
        date.fromisoformat(args.fim),
    )

    caminhos = gravar_bronze(itens, config.bronze, Fonte.SINTETICO)
    destino_verdade = config.bronze / "verdade_sintetica.json"
    destino_verdade.write_text(json.dumps(verdade, ensure_ascii=False), encoding="utf-8")

    print(f"{len(itens)} itens gerados em {len(caminhos)} arquivo(s)")
    print(f"verdade conhecida: {destino_verdade}")


if __name__ == "__main__":
    main()
