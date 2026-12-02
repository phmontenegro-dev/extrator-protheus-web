"""Registro do relatório pronto sd2_vendas_fsc no auto-descoberta."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sd2_vendas_fsc.extrair import extrair_sd2_vendas_fsc


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_sd2_vendas_fsc(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="sd2_vendas_fsc",
    nome="SD2 - Vendas FSC (Protheus)",
    descricao=(
        "Vendas (SD2010) do período para a lista fixa de clientes FSC do "
        "grupo '0015', filial 0101001. Protheus puro — sem EXPRESSO."
    ),
    filtros="periodo",
    extrair=_extrair,
)
