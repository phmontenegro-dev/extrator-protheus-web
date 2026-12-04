"""
Lotes Apontados — SH6010 (Protheus) unificado com OP_LOTE_EXPRESSO.

Protheus (SH6010 + SB1010):
    Apontamentos de lotes de OP do grupo '0015', filial '0101001', no
    período. Idêntico ao SH6010_Lotes_Apontados_Conforme_Enviado.sql.

EXPRESSO (op_lote.xlsx):
    Lotes antigos do sistema legado. Colunas: O.P., Produto, Descrição do
    Produto, Unidade, Lote Entrada, Lote Saída, Qtde, Encerramento.

Decisões do Pedro:
    - Coluna SISTEMA em cada linha.
    - FILIAL '0101001' fixa no EXPRESSO.
    - LOTE_APONTADO (Protheus H6_LOTECTL = lote produzido) e LOTE_LIDO
      (H6_XLOTELI = lote de MP consumido) mapeados 1-pra-1 com "Lote Saída"
      e "Lote Entrada" do EXPRESSO respectivamente.
    - GRUPO_PRODUTO, OPERACAO vazios no EXPRESSO.
    - QUANTIDADE_KG: converte TN×1000 pra bater com o CASE do Protheus.
    - DATA_ENCERRAMENTO: coluna única que recebe H6_DTAPONT (Protheus) e
      "Encerramento" (EXPRESSO). Semanticamente são datas diferentes, mas
      o Pedro pediu pra unificar com esse nome.
    - EXPRESSO filtrado pelo mesmo período via coluna "Encerramento".
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    read_sql_com_heartbeat, fmt_data_protheus, bater_heartbeat,
    carregar_op_lote, filtrar_por_data, ts_para_yyyymmdd,
    coluna_sem_decimal,
)

log = logging.getLogger(__name__)


_SQL_PROTHEUS = """
WITH APONTAMENTOS AS (
    SELECT
        H6.H6_FILIAL, H6.H6_OP, H6.H6_PRODUTO,
        H6.H6_LOTECTL, H6.H6_NUMLOTE, H6.H6_XLOTELI,
        H6.H6_QTDPROD, H6.H6_DTAPONT, H6.R_E_C_N_O_
    FROM SH6010 H6
    WHERE H6.D_E_L_E_T_ = ' '
      AND TRIM(H6.H6_LOTECTL) IS NOT NULL
      AND H6.H6_DTAPONT BETWEEN :data_inicio AND :data_fim
      AND H6.H6_FILIAL IN ('0101001', '0101002')
),
PRODUTOS AS (
    SELECT
        K.H6_FILIAL, K.H6_PRODUTO,
        B1.B1_DESC, B1.B1_GRUPO, B1.B1_UM,
        ROW_NUMBER() OVER (
            PARTITION BY K.H6_FILIAL, K.H6_PRODUTO
            ORDER BY CASE WHEN B1.B1_FILIAL = K.H6_FILIAL THEN 0 ELSE 1 END,
                     B1.R_E_C_N_O_ DESC
        ) AS ORDEM_CADASTRO
    FROM (SELECT DISTINCT H6_FILIAL, H6_PRODUTO FROM APONTAMENTOS) K
    INNER JOIN SB1010 B1
        ON B1.B1_COD = K.H6_PRODUTO
       AND (B1.B1_FILIAL = K.H6_FILIAL OR TRIM(B1.B1_FILIAL) IS NULL)
       AND B1.D_E_L_E_T_ = ' '
)
SELECT
    RTRIM(A.H6_FILIAL) AS "FILIAL",
    RTRIM(A.H6_OP) AS "OP",
    RTRIM(A.H6_PRODUTO) AS "CODIGO_PRODUTO",
    RTRIM(P.B1_DESC) AS "DESCRICAO_PRODUTO",
    RTRIM(P.B1_GRUPO) AS "GRUPO_PRODUTO",
    RTRIM(P.B1_UM) AS "UNIDADE_MEDIDA",
    TRIM(A.H6_LOTECTL) AS "LOTE_APONTADO",
    TRIM(A.H6_XLOTELI) AS "LOTE_LIDO",
    A.H6_QTDPROD AS "QUANTIDADE",
    CASE RTRIM(P.B1_UM)
        WHEN 'TN' THEN A.H6_QTDPROD * 1000
        WHEN 'KG' THEN A.H6_QTDPROD
        ELSE NULL
    END AS "QUANTIDADE_KG",
    A.H6_DTAPONT AS "DATA_ENCERRAMENTO_RAW"
FROM APONTAMENTOS A
INNER JOIN PRODUTOS P
    ON P.H6_FILIAL = A.H6_FILIAL
   AND P.H6_PRODUTO = A.H6_PRODUTO
   AND P.ORDEM_CADASTRO = 1
   AND P.B1_GRUPO = '0015'
"""


COLUNAS_FINAIS = [
    "SISTEMA", "FILIAL", "OP", "CODIGO_PRODUTO",
    "DESCRICAO_PRODUTO", "GRUPO_PRODUTO", "UNIDADE_MEDIDA",
    "LOTE_APONTADO", "LOTE_LIDO", "QUANTIDADE", "QUANTIDADE_KG",
    "DATA_ENCERRAMENTO",
]


def _fmt_num_br(x, casas: int = 3) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    try:
        return f"{float(x):.{casas}f}".replace(".", ",")
    except (TypeError, ValueError):
        return ""


def _extrair_protheus(data_inicio, data_fim, ctx) -> pd.DataFrame:
    params = {"data_inicio": data_inicio, "data_fim": data_fim}
    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        df = read_sql_com_heartbeat(conn, _SQL_PROTHEUS, params, ctx,
                                    nome="sql.protheus", tag="SH6")
        log.warning("[SH6 DIAG] protheus: %d linhas em %.1fs",
                    len(df), time.monotonic() - t)
    finally:
        conn.close()

    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)

    df["SISTEMA"] = "PROTHEUS"
    df["DATA_ENCERRAMENTO"] = df["DATA_ENCERRAMENTO_RAW"].apply(fmt_data_protheus)
    for col in ["QUANTIDADE", "QUANTIDADE_KG"]:
        s = pd.to_numeric(df[col], errors="coerce")
        df[col] = s.apply(lambda x: _fmt_num_br(x, 3))
    for col in ["LOTE_APONTADO", "LOTE_LIDO"]:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str).str.strip()
    return df[COLUNAS_FINAIS]


def _extrair_expresso() -> pd.DataFrame:
    # EXPRESSO é histórico fechado — sempre entra inteiro. Ver comentário
    # no sc2_op_consolidado.
    df = carregar_op_lote()
    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    log.warning("[SH6 DIAG] expresso: %d linhas (histórico completo)", len(df))

    # Qtde do EXPRESSO vem em TN (igual OP_CONSOLIDADO). Converte pra KG
    # com a unidade — se Unidade=TN, × 1000; se KG, mantém; outros → vazio.
    um = df["Unidade"].fillna("").astype(str).str.strip().str.upper()
    qtd = pd.to_numeric(df["Qtde"], errors="coerce")
    qtd_kg = np.where(um == "TN", qtd * 1000,
                      np.where(um == "KG", qtd, np.nan))

    out = pd.DataFrame()
    out["SISTEMA"] = ["EXPRESSO"] * len(df)
    # A partir da versão atual do Excel, o EXPRESSO carrega a coluna "Filial"
    # (strings "0101001" ou "0101002"). Antes era hardcoded "0101001".
    out["FILIAL"] = df["Filial"].astype(str).str.strip().values
    out["OP"] = coluna_sem_decimal(df["O.P."])
    out["CODIGO_PRODUTO"] = coluna_sem_decimal(df["Produto"])
    out["DESCRICAO_PRODUTO"] = df["Descrição do Produto"].fillna("").astype(str).str.strip().values
    out["GRUPO_PRODUTO"] = ""
    out["UNIDADE_MEDIDA"] = um.values
    out["LOTE_APONTADO"] = coluna_sem_decimal(df["Lote Saída"])
    out["LOTE_LIDO"] = coluna_sem_decimal(df["Lote Entrada"])
    out["QUANTIDADE"] = qtd.apply(lambda x: _fmt_num_br(x, 3)).values
    out["QUANTIDADE_KG"] = pd.Series(qtd_kg).apply(lambda x: _fmt_num_br(x, 3)).values
    out["DATA_ENCERRAMENTO"] = df["Encerramento"].apply(ts_para_yyyymmdd).values
    return out[COLUNAS_FINAIS].reset_index(drop=True)


def extrair_sh6_lotes_apontados(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    df_p = _extrair_protheus(data_inicio, data_fim, ctx)
    bater_heartbeat(ctx)
    df_e = _extrair_expresso()
    bater_heartbeat(ctx)
    log.warning("[SH6 DIAG] unificado: %d protheus + %d expresso",
                len(df_p), len(df_e))
    if df_p.empty and df_e.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    return pd.concat([df_p, df_e], ignore_index=True)[COLUNAS_FINAIS]
