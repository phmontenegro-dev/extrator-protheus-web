"""
LOG — Produção Noturna.

Apontamentos de SH6010 da virada noturna entre as datas escolhidas:
  - Data inicial = dia que começa a produção (filtro a partir das 18:00)
  - Data final   = dia seguinte (filtro até as 06:00)

Horários fixos (18:00 → 06:00). O usuário escolhe só as datas no form.
"""
from app.relatorios_prontos.base import RelatorioPronto
from app.relatorios_prontos.log_producao_noturna.extrair import (
    extrair_log_producao_noturna,
)


def _extrair(data_inicio: str, data_fim: str, **_):
    return extrair_log_producao_noturna(data_inicio, data_fim)


relatorio = RelatorioPronto(
    id="log_producao_noturna",
    nome="LOG — Produção Noturna",
    descricao=(
        "Apontamentos de produção (SH6010) da janela noturna: começados a "
        "partir das 18:00 do primeiro dia escolhido ou até às 06:00 do "
        "segundo. Horários fixos; só as datas são parâmetros. Filial 0101001."
    ),
    filtros="periodo",
    extrair=_extrair,
)
