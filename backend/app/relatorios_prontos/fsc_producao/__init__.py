"""
Registro do relatório pronto fsc_producao no auto-descoberta (Etapa 11.6).
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.fsc_producao.extrair import extrair_fsc_producao


def _extrair(data_inicio: str, data_fim: str, ctx=None, **_):
    return extrair_fsc_producao(data_inicio, data_fim, ctx=ctx)


relatorio = RelatorioPronto(
    id="fsc_producao",
    nome="FSC - Relatório de Produção",
    descricao=(
        "Produção com rastreabilidade da matéria-prima consumida (SH6 + "
        "SB1 + SD1 + SD4), filtrada por período de encerramento da OP e "
        "pelo grupo de produto FSC fixo. Inclui quantidade empenhada, "
        "perda, aproveitamento e NFs de origem concatenadas por lote. Produção."
    ),
    filtros="periodo",
    extrair=_extrair,
)
