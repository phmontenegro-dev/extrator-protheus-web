"""
Registro do relatório pronto sc7_pedidos_compra no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sc7_pedidos_compra.extrair import extrair_sc7_pedidos_compra


def _extrair(**_):
    return extrair_sc7_pedidos_compra()


relatorio = RelatorioPronto(
    id="sc7_pedidos_compra",
    nome="SC7 — Pedidos de Compra",
    descricao=(
        "Pedidos de compra em aberto OU emitidos nos últimos 12 meses "
        "(SC7010 + SA2010): saldo, preço, fornecedor, aprovação, SC vinculada. Compras."
    ),
    filtros="nenhum",
    extrair=_extrair,
)
