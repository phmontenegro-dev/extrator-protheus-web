"""Registro do relatório pronto sh6_lotes_apontados no auto-descoberta."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sh6_lotes_apontados.extrair import extrair_sh6_lotes_apontados


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_sh6_lotes_apontados(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="sh6_lotes_apontados",
    nome="SH6 - Lotes Apontados (Protheus + EXPRESSO)",
    descricao=(
        "Apontamentos de lotes de OPs do grupo '0015', filial 0101001 "
        "(SH6010 do Protheus) unificados com OP_LOTE_EXPRESSO. Qtde em "
        "TN convertida pra KG. LOTE_APONTADO = lote produzido; "
        "LOTE_LIDO = lote de MP consumido. Coluna SISTEMA marca a origem."
    ),
    filtros="periodo",
    extrair=_extrair,
)
