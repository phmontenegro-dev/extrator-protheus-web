"""
Registro do relatório pronto sd2_saida_com_nfe no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sd2_saida_com_nfe.extrair import extrair_sd2_saida_com_nfe


def _extrair(data_inicio: str, data_fim: str, **_):
    return extrair_sd2_saida_com_nfe(data_inicio, data_fim)


relatorio = RelatorioPronto(
    id="sd2_saida_com_nfe",
    nome="SD2 — Notas de Saída com Chave NFe",
    descricao=(
        "Notas fiscais de saída do período (SD2010 + SF2010) com produto, "
        "quantidade, valor, pedido, cliente, lote e chave NFe pra conciliação "
        "fiscal. Colunas em PT-BR com valores já formatados. Logística/Fiscal."
    ),
    filtros="periodo",
    extrair=_extrair,
)
