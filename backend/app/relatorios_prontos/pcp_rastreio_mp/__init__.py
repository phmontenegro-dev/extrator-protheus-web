"""PCP Rastreio MP — ponta-a-ponta dos lotes de matéria-prima."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.pcp_rastreio_mp.extrair import extrair_pcp_rastreio_mp


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_pcp_rastreio_mp(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="pcp_rastreio_mp",
    nome="PCP — Rastreio por Lote (MP)",
    descricao=(
        "Rastreio dos lotes de matéria-prima da filial 0101001: NF de "
        "entrada (SD1), OPs onde foi consumido (SD3 CF RE1/RE2/RE9), lotes "
        "produzidos a partir dele e cadeia descendente até PA + NF de venda."
    ),
    filtros="periodo",
    extrair=_extrair,
)
