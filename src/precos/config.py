"""Configuracao central da aplicacao, carregada de variaveis de ambiente."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """Parametros de execucao do pipeline.

    Todos os valores podem ser sobrescritos por variaveis de ambiente com o
    prefixo ``PRECOS_`` ou por um arquivo ``.env`` na raiz do projeto.
    """

    model_config = SettingsConfigDict(
        env_prefix="PRECOS_", env_file=".env", extra="ignore"
    )

    data_dir: Path = Field(default=Path("./data"))

    pncp_base_url: str = "https://pncp.gov.br/api/consulta"
    compras_base_url: str = "https://dadosabertos.compras.gov.br"

    http_timeout: float = 30.0
    http_max_retries: int = 5
    page_size: int = 500

    # Resolucao de entidades de item
    limiar_cluster: float = 0.35
    # Calibrado em scripts/calibrar_agrupamento.py: 0.40 maximiza o recall do
    # agrupamento mantendo precisao par a par igual a 1,0 na base rotulada.
    limiar_unificacao: float = 0.40
    min_itens_cluster: int = 3

    # Estatistica robusta
    winsor_inferior: float = 0.05
    winsor_superior: float = 0.95
    iqr_fator: float = 1.5
    janela_meses: int = 24

    @property
    def bronze(self) -> Path:
        return self.data_dir / "bronze"

    @property
    def silver(self) -> Path:
        return self.data_dir / "silver"

    @property
    def gold(self) -> Path:
        return self.data_dir / "gold"

    def preparar_diretorios(self) -> None:
        for caminho in (self.bronze, self.silver, self.gold):
            caminho.mkdir(parents=True, exist_ok=True)


def carregar_config() -> Config:
    cfg = Config()
    cfg.preparar_diretorios()
    return cfg
