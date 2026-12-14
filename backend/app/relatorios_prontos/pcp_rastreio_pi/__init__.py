"""PCP Rastreio PI — origem e destino dos lotes intermediários."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.pcp_rastreio_pi.extrair import extrair_pcp_rastreio_pi


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_pcp_rastreio_pi(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="pcp_rastreio_pi",
    nome="PCP — Rastreio por Lote (PI)",
    descricao=(
        "Rastreio dos lotes de produto intermediário da filial 0101001: "
        "OP de produção (SD3 PR0), MPs consumidas na OP, OPs onde o PI foi "
        "consumido (SD3 RE1/RE2/RE9) e cadeia descendente até PA + NF de venda."
    ),
    filtros="periodo",
    extrair=_extrair,
)
