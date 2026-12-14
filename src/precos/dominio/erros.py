"""Excecoes do dominio."""


class ErroDominio(Exception):
    """Base para erros previsiveis do dominio."""


class DadosInsuficientes(ErroDominio):
    """Nao ha observacoes suficientes para estimar com responsabilidade."""


class FonteIndisponivel(ErroDominio):
    """A fonte externa nao respondeu de forma utilizavel."""


class ItemNaoEncontrado(ErroDominio):
    """Nenhum cluster corresponde a descricao consultada."""
