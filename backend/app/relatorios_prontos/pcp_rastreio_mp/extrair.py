"""Wrapper fino — delega pro core com filtro tipos=('MP',)."""
import pandas as pd

from app.relatorios_prontos._pcp_rastreio import extrair_rastreio


def extrair_pcp_rastreio_mp(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    return extrair_rastreio(data_inicio, data_fim, tipos=("MP",), ctx=ctx)
