"""Registro do relatório pronto sc2_op_consolidado no auto-descoberta."""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.sc2_op_consolidado.extrair import extrair_sc2_op_consolidado


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_sc2_op_consolidado(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="sc2_op_consolidado",
    nome="SC2 - OP Consolidada (Protheus + EXPRESSO)",
    descricao=(
        "Ordens de produção encerradas no período (filial 0101001, grupo "
        "'0015'), unificando SC2010/SH6010/SD4010 do Protheus com o "
        "sistema antigo EXPRESSO (op_consolidado.xlsx). Coluna SISTEMA "
        "marca a origem de cada linha."
    ),
    filtros="periodo",
    extrair=_extrair,
)
