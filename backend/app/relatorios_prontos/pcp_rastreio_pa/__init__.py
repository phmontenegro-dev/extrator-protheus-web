"""PCP Rastreio PA — origem até a venda dos lotes acabados."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.pcp_rastreio_pa.extrair import extrair_pcp_rastreio_pa


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_pcp_rastreio_pa(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="pcp_rastreio_pa",
    nome="PCP — Rastreio por Lote (PA)",
    descricao=(
        "Rastreio dos lotes de produto acabado da filial 0101001: OP que "
        "produziu (SD3 PR0), MPs consumidas na OP (SD3 RE1/RE2/RE9) e NF "
        "de venda (SD2) com cliente."
    ),
    filtros="periodo",
    extrair=_extrair,
)
