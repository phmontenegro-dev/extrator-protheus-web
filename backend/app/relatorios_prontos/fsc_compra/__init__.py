"""
Registro do relatório pronto fsc_compra no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.fsc_compra.extrair import extrair_fsc_compra


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_fsc_compra(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="fsc_compra",
    nome="FSC - Relatório de Compra",
    descricao=(
        "Compras (SD1010) do período com produto, descrição, grupo e "
        "fornecedor. Qualidade/FSC."
    ),
    filtros="periodo",
    extrair=_extrair,
)
