"""
Registro do relatório pronto sd1_entrada_com_nfe no auto-descoberta.
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sd1_entrada_com_nfe.extrair import extrair_sd1_entrada_com_nfe


def _extrair(data_inicio: str, data_fim: str, **_):
    return extrair_sd1_entrada_com_nfe(data_inicio, data_fim)


relatorio = RelatorioPronto(
    id="sd1_entrada_com_nfe",
    nome="SD1 — Notas de Entrada com Chave NFe",
    descricao=(
        "Notas fiscais de entrada do período (SD1010 + SF1010) com produto, "
        "quantidade, valor, pedido de compra, fornecedor, lote e chave NFe "
        "pra conciliação fiscal. Colunas em PT-BR com valores já formatados. "
        "Logística/Fiscal."
    ),
    filtros="periodo",
    extrair=_extrair,
)
