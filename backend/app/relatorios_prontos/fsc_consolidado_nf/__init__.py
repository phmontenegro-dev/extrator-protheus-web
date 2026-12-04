"""Registro do relatório fsc_consolidado_nf no auto-descoberta."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.fsc_consolidado_nf.extrair import extrair_fsc_consolidado_nf


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_fsc_consolidado_nf(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="fsc_consolidado_nf",
    nome="FSC - Consolidado por NF (Rastreio por Lote)",
    descricao=(
        "Rastreio completo das vendas FSC do período: pra cada linha do "
        "SD2, busca a OP que produziu o lote (SH6) e a NF de entrada da "
        "matéria-prima (SD1). Inclui Protheus + histórico EXPRESSO nos "
        "lookups de produção/entrada. Classifica cada linha em 1 das 6 "
        "situações: (1) Venda → OP → NF compra; (2) Ligada à compra sem "
        "apontamento; (3) Origem em entrada sem NF do fabricante; "
        "(4) Produção sem ligação completa; (5) Lote sem registro; "
        "(6) NF sem lote."
    ),
    filtros="periodo",
    extrair=_extrair,
)
