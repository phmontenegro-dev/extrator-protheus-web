"""PCP Rastreio Consolidado — MP + PI + PA numa saída única."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.pcp_rastreio_consolidado.extrair import (
    extrair_pcp_rastreio_consolidado,
)


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_pcp_rastreio_consolidado(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="pcp_rastreio_consolidado",
    nome="PCP — Rastreio por Lote (Consolidado)",
    descricao=(
        "Rastreio unificado dos lotes MP, PI e PA da filial 0101001 na "
        "mesma saída, com coluna TIPO DO PRODUTO discriminando o papel de "
        "cada linha na cadeia."
    ),
    filtros="periodo",
    extrair=_extrair,
)
