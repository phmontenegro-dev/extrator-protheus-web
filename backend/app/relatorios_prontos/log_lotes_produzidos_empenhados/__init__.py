"""
LOG — Lotes Produzidos e Empenhados.

Apontamentos de SH6010 na janela escolhida pelo usuário (data+hora inicial
e data+hora final). Exclui lotes com '-F0', '-E0' ou '-H0' no código.
Filial 0101001.
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.log_lotes_produzidos_empenhados.extrair import (
    extrair_log_lotes_produzidos_empenhados,
)


def _extrair(
    data_inicio: str, hora_inicio: str,
    data_fim: str, hora_fim: str,
    **_,
):
    return extrair_log_lotes_produzidos_empenhados(
        data_inicio, hora_inicio, data_fim, hora_fim,
    )


relatorio = RelatorioPronto(
    id="log_lotes_produzidos_empenhados",
    nome="LOG — Lotes Produzidos e Empenhados",
    descricao=(
        "Apontamentos de produção (SH6010) da filial 0101001 iniciados "
        "dentro da janela escolhida (data + hora inicial e final). Exclui "
        "lotes com '-F0', '-E0' ou '-H0' no código."
    ),
    filtros="datahora_periodo",
    extrair=_extrair,
)
