"""Registro do relatório pronto sd1_compras no auto-descoberta."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sd1_compras.extrair import extrair_sd1_compras


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_sd1_compras(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="sd1_compras",
    nome="SD1 - Compras (Protheus + EXPRESSO)",
    descricao=(
        "Compras/entradas do grupo '0015' nas filiais 0101001 e 0101006 "
        "(Protheus, TES != 116) unificadas com Entradas_EXPRESSO. Qtde em "
        "TN convertida pra KG. NF/Série separados em duas colunas. Coluna "
        "SISTEMA marca a origem de cada linha."
    ),
    filtros="periodo",
    extrair=_extrair,
)
