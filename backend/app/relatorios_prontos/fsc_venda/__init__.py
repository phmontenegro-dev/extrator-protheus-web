"""
Registro do relatório pronto fsc_venda no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.fsc_venda.extrair import extrair_fsc_venda


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_fsc_venda(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="fsc_venda",
    nome="FSC - Relatório de Venda",
    descricao=(
        "Vendas (SD2010) do período com produto, descrição, grupo, cliente "
        "e OPs de produção associadas ao lote (concatenadas). Qualidade/FSC."
    ),
    filtros="periodo",
    extrair=_extrair,
)
