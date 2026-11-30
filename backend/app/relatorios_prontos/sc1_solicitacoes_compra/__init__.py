"""
Registro do relatório pronto sc1_solicitacoes_compra no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sc1_solicitacoes_compra.extrair import (
    extrair_sc1_solicitacoes_compra,
)


def _extrair(data_inicio: str, data_fim: str, **_):
    return extrair_sc1_solicitacoes_compra(data_inicio, data_fim)


relatorio = RelatorioPronto(
    id="sc1_solicitacoes_compra",
    nome="SC1 — Solicitações de Compra",
    descricao=(
        "Solicitações de compra do período (SC1010) com saldo, solicitante, "
        "aprovação, OP vinculada e referência a pedido/cotação. Compras."
    ),
    filtros="periodo",
    extrair=_extrair,
)
