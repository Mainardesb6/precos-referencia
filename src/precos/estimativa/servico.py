"""Servico de aplicacao: orquestra consulta -> cluster -> estimativa -> relatorio.

E a unica camada que conhece arquivos, configuracao e ordem das etapas. O
dominio nao sabe que existe Parquet; a API nao sabe como se estima preco.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd

from precos.config import Config, carregar_config
from precos.dominio.erros import ItemNaoEncontrado
from precos.dominio.modelos import Estimativa, NivelConfianca
from precos.estimativa.baseline import EstimadorRobusto
from precos.estimativa.gold import ler_atribuicao, ler_clusters
from precos.itens.agrupamento import localizar_cluster
from precos.transformacao.silver import ler_silver

log = logging.getLogger(__name__)


@dataclass
class ResultadoConsulta:
    estimativa: Estimativa
    similaridade_cluster: float


class ServicoEstimativa:
    """Fachada de consulta usada pela API, pela CLI e pela avaliacao."""

    def __init__(self, config: Config | None = None, *, estimador: EstimadorRobusto | None = None):
        self.config = config or carregar_config()
        self.estimador = estimador or EstimadorRobusto(
            iqr_fator=self.config.iqr_fator,
            winsor_inferior=self.config.winsor_inferior,
            winsor_superior=self.config.winsor_superior,
            janela_meses=self.config.janela_meses,
            minimo_observacoes=self.config.min_itens_cluster,
        )
        self._silver: pd.DataFrame | None = None
        self._clusters = None
        self._atribuicao: pd.DataFrame | None = None

    # ------------------------------------------------------------- carregamento
    def carregar(self, *, forcar: bool = False) -> None:
        if self._silver is not None and not forcar:
            return
        self._silver = ler_silver(self.config.silver)
        self._clusters = ler_clusters(self.config.gold)
        self._atribuicao = ler_atribuicao(self.config.gold)
        log.info(
            "servico carregado: %s itens, %s clusters",
            len(self._silver),
            len(self._clusters or []),
        )

    @property
    def pronto(self) -> bool:
        self.carregar()
        return bool(self._silver is not None and len(self._silver) and self._clusters)

    @property
    def base_sintetica(self) -> bool:
        """Se a base carregada veio do gerador sintetico, e nao de dados reais.

        Importa fora do desenvolvimento: uma instancia publica servindo numeros
        inventados como estimativa de preco engana quem consulta. A interface
        usa isto para exibir um aviso impossivel de ignorar.
        """
        self.carregar()
        if self._silver is None or self._silver.empty or "fonte" not in self._silver:
            return False
        return bool((self._silver["fonte"].astype(str) == "sintetico").all())

    # ----------------------------------------------------------------- consulta
    def consultar(
        self,
        descricao: str,
        *,
        uf: str | None = None,
        data_referencia: date | None = None,
        limiar_similaridade: float = 0.45,
    ) -> ResultadoConsulta:
        self.carregar()
        if not self.pronto:
            raise ItemNaoEncontrado(
                "base vazia: execute a coleta e o pipeline antes de consultar"
            )

        cluster, escore = localizar_cluster(
            descricao, self._clusters or [], limiar_minimo=limiar_similaridade
        )
        if cluster is None:
            estimativa = Estimativa(
                consulta=descricao,
                id_cluster=None,
                rotulo_cluster=None,
                unidade_canonica=None,
                n_observacoes=0,
                n_observacoes_apos_corte=0,
                p25=None,
                mediana=None,
                p75=None,
                media_winsorizada=None,
                nivel_confianca=NivelConfianca.INSUFICIENTE,
                data_referencia=data_referencia or date.today(),
                alertas=[
                    "nenhum item do histórico é suficientemente parecido com esta "
                    f"descrição (melhor similaridade = {escore:.2f}); "
                    "detalhe mais a descrição ou faça pesquisa direta ao mercado"
                ],
            )
            return ResultadoConsulta(estimativa=estimativa, similaridade_cluster=escore)

        itens = self._itens_do_cluster(cluster.id_cluster)
        estimativa = self.estimador.estimar_de_quadro(
            descricao,
            itens,
            cluster=cluster,
            data_referencia=data_referencia,
            uf_alvo=uf,
        )
        estimativa = self._converter_para_embalagem(descricao, estimativa)
        return ResultadoConsulta(estimativa=estimativa, similaridade_cluster=escore)

    @staticmethod
    def _converter_para_embalagem(descricao: str, estimativa: Estimativa) -> Estimativa:
        """Devolve tambem o preco na embalagem que o usuario descreveu.

        A estatistica interna trabalha em unidade canonica - por folha, por luva -
        para que itens com embalagens diferentes sejam comparaveis. Mas quem pede
        "resma de 500 folhas" quer o preco da resma, nao o da folha. Sem esta
        conversao a saida esta correta e inutil.
        """
        from precos.transformacao.normalizacao import extrair_fator_embalagem, limpar

        fator = extrair_fator_embalagem(limpar(descricao))
        if estimativa.mediana is None:
            return estimativa.model_copy(update={"fator_embalagem_consulta": fator})

        return estimativa.model_copy(
            update={
                "fator_embalagem_consulta": fator,
                "mediana_embalagem": (
                    estimativa.mediana * Decimal(str(fator))
                ).quantize(Decimal("0.01")),
            }
        )

    def _itens_do_cluster(self, id_cluster: str) -> pd.DataFrame:
        assert self._silver is not None and self._atribuicao is not None
        ids = self._atribuicao.loc[
            self._atribuicao["id_cluster"] == id_cluster, "id_externo"
        ].tolist()
        return self._silver[self._silver["id_externo"].isin(ids)].copy()

    # ---------------------------------------------------------------- relatorio
    def relatorio_markdown(self, resultado: ResultadoConsulta) -> str:
        """Relatorio de pesquisa de precos pronto para juntar ao processo.

        A rastreabilidade e obrigatoria: sem a lista das contratacoes que
        embasaram o calculo, a estimativa nao instrui processo administrativo.
        """
        e = resultado.estimativa
        linhas = [
            "# Relatório de estimativa de preço de referência",
            "",
            f"**Item consultado:** {e.consulta}",
            f"**Data de referência:** {e.data_referencia.strftime('%d/%m/%Y')}",
            f"**Agrupamento identificado:** {e.rotulo_cluster or 'nenhum'}",
            f"**Similaridade da consulta com o agrupamento:** {resultado.similaridade_cluster:.2f}",
            f"**Unidade de referência:** {e.unidade_canonica or 'não identificada'}",
            f"**Nível de confiança:** {e.nivel_confianca.value.upper()}",
            "",
        ]

        if not e.utilizavel:
            linhas += [
                "## Resultado",
                "",
                "Não foi possível estimar o preço de referência com os dados disponíveis.",
                "",
                "### Motivos",
                "",
            ]
            linhas += [f"- {a}" for a in e.alertas]
            return "\n".join(linhas)

        linhas += [
            "## Faixa estimada",
            "",
            "| Medida | Valor (R$) |",
            "| --- | --- |",
            f"| 1º quartil (P25) | {e.p25} |",
            f"| Mediana ponderada | {e.mediana} |",
            f"| 3º quartil (P75) | {e.p75} |",
            f"| Media winsorizada | {e.media_winsorizada} |",
            f"| Intervalo (P10-P90) | {e.intervalo_inferior} a {e.intervalo_superior} |",
            "",
            *(
                [
                    f"Para a embalagem descrita na consulta "
                    f"({e.fator_embalagem_consulta:g} por embalagem), a mediana "
                    f"corresponde a **R$ {e.mediana_embalagem}** por embalagem.",
                    "",
                ]
                if e.fator_embalagem_consulta > 1 and e.mediana_embalagem is not None
                else []
            ),
            f"Observações consideradas: **{e.n_observacoes_apos_corte}** "
            f"(de {e.n_observacoes} encontradas no agrupamento).",
            f"Dispersão relativa (IQR/mediana): **{e.desvio_relativo}**.",
            "",
        ]

        if e.alertas:
            linhas += ["## Ressalvas", ""] + [f"- {a}" for a in e.alertas] + [""]

        linhas += [
            "## Fontes utilizadas",
            "",
            "| Contratação | Descrição na origem | Data | UF | Preço unitário | Corrigido | Peso |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for f in e.fontes:
            descricao = f.descricao[:70].replace("|", "/")
            linhas.append(
                f"| {f.id_contratacao} | {descricao} | "
                f"{f.data_resultado.strftime('%d/%m/%Y')} | {f.uf or '-'} | "
                f"{f.preco_unitario} | {f.preco_deflacionado} | {f.peso} |"
            )

        linhas += [
            "",
            "---",
            "",
            "Estimativa produzida automaticamente a partir de dados abertos de "
            "contratações públicas, com correção monetária e corte de valores "
            "atípicos. **Constitui subsídio técnico e não dispensa a análise do "
            "setor requisitante nem a pesquisa complementar prevista na "
            "legislação aplicável.**",
        ]
        return "\n".join(linhas)


def salvar_relatorio(texto: str, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    return destino
