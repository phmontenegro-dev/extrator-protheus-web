"""
OP Consolidada — SC2010 (Protheus) unificado com OP_CONSOLIDADO_EXPRESSO.

Protheus (SC2010 + SH6010 + SB1010 + SD4010):
    Produção por OP do grupo '0015' da filial '0101001', com perda
    (lotes AUTO%), matéria-prima e polietileno (lista fixa de códigos).

EXPRESSO (op_consolidado.xlsx):
    OPs antigas do sistema legado. Só temos: OP, produto, descrição,
    unidade, quantidade produzida, data de encerramento.

Vínculo decidido com o Pedro:
    - Coluna SISTEMA ("PROTHEUS" ou "EXPRESSO") em cada linha.
    - FILIAL fixa '0101001' nas linhas do EXPRESSO.
    - GRUPO_PRODUTO, QUANTIDADE_PERDA, _MATERIA_PRIMA, _POLIETILENO
      ficam em branco nas linhas do EXPRESSO.
    - "Data O.P." do EXPRESSO é descartada (Protheus não tem equivalente).
    - EXPRESSO é filtrado pelo mesmo período via "Encerramento".
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    read_sql_com_heartbeat, fmt_data_protheus, bater_heartbeat,
    carregar_op_consolidado, filtrar_por_data, ts_para_yyyymmdd,
    coluna_sem_decimal,
)

log = logging.getLogger(__name__)


# Códigos de polietileno — lista fixa do SQL do Pedro.
_POLIETILENO = (
    "'101.020.626','101.007.336','101.507.336','101.005.870',"
    "'101.039.849','101.040.050','101.041.908','101.005.861',"
    "'101.005.314','101.041.837','101.014.251','101.002.537',"
    "'5861','101.007.723','101.037.408','101.037.395',"
    "'101.020.892','101.022.682','405','101.000.405','101.000.035'"
)

_SQL_PROTHEUS = f"""
WITH ORDENS AS (
    SELECT C2.C2_FILIAL, C2.C2_OP, C2.C2_PRODUTO, C2.C2_DATRF
    FROM SC2010 C2
    WHERE C2.D_E_L_E_T_ = ' '
      AND TRIM(C2.C2_OP) IS NOT NULL
      AND C2.C2_DATRF BETWEEN :data_inicio AND :data_fim
      AND C2.C2_FILIAL IN ('0101001', '0101002')
),
PRODUTOS AS (
    SELECT
        K.C2_FILIAL, K.C2_PRODUTO,
        B1.B1_DESC, B1.B1_GRUPO, B1.B1_UM,
        ROW_NUMBER() OVER (
            PARTITION BY K.C2_FILIAL, K.C2_PRODUTO
            ORDER BY CASE WHEN B1.B1_FILIAL = K.C2_FILIAL THEN 0 ELSE 1 END,
                     B1.R_E_C_N_O_ DESC
        ) AS ORDEM_CADASTRO
    FROM (SELECT DISTINCT C2_FILIAL, C2_PRODUTO FROM ORDENS) K
    INNER JOIN SB1010 B1
        ON B1.B1_COD = K.C2_PRODUTO
       AND (B1.B1_FILIAL = K.C2_FILIAL OR TRIM(B1.B1_FILIAL) IS NULL)
       AND B1.D_E_L_E_T_ = ' '
),
APONTAMENTOS AS (
    SELECT
        O.C2_FILIAL AS FILIAL,
        O.C2_OP AS OP,
        O.C2_PRODUTO AS CODIGO_PRODUTO,
        P.B1_DESC AS DESCRICAO_PRODUTO,
        P.B1_GRUPO AS GRUPO_PRODUTO,
        P.B1_UM AS UNIDADE_MEDIDA,
        SUM(CASE WHEN TRIM(H6.H6_LOTECTL) LIKE 'AUTO%' THEN 0
                 ELSE NVL(H6.H6_QTDPROD, 0) END) AS QUANTIDADE_PRODUZIDA,
        SUM(CASE WHEN TRIM(H6.H6_LOTECTL) LIKE 'AUTO%' THEN NVL(H6.H6_QTDPROD, 0)
                 ELSE 0 END) AS QUANTIDADE_PERDA,
        O.C2_DATRF AS DATA_ENCERRAMENTO
    FROM ORDENS O
    INNER JOIN PRODUTOS P
        ON P.C2_FILIAL = O.C2_FILIAL
       AND P.C2_PRODUTO = O.C2_PRODUTO
       AND P.ORDEM_CADASTRO = 1
       AND P.B1_GRUPO = '0015'
    INNER JOIN SH6010 H6
        ON H6.H6_FILIAL = O.C2_FILIAL
       AND H6.H6_OP = O.C2_OP
       AND H6.H6_PRODUTO = O.C2_PRODUTO
       AND H6.D_E_L_E_T_ = ' '
    GROUP BY O.C2_FILIAL, O.C2_OP, O.C2_PRODUTO, O.C2_DATRF,
             P.B1_DESC, P.B1_GRUPO, P.B1_UM
),
EMPENHOS AS (
    SELECT
        D4.D4_FILIAL AS FILIAL,
        D4.D4_OP AS OP,
        SUM(NVL(D4.D4_QTDEORI, 0)) AS QUANTIDADE_TOTAL,
        SUM(CASE WHEN RTRIM(D4.D4_COD) IN ({_POLIETILENO})
                 THEN NVL(D4.D4_QTDEORI, 0) ELSE 0 END) AS QUANTIDADE_POLIETILENO
    FROM SD4010 D4
    INNER JOIN (SELECT DISTINCT FILIAL, OP FROM APONTAMENTOS) A
        ON A.FILIAL = D4.D4_FILIAL AND A.OP = D4.D4_OP
    WHERE D4.D_E_L_E_T_ = ' '
    GROUP BY D4.D4_FILIAL, D4.D4_OP
)
SELECT
    RTRIM(A.FILIAL) AS "FILIAL",
    RTRIM(A.OP) AS "OP",
    RTRIM(A.CODIGO_PRODUTO) AS "CODIGO_PRODUTO",
    RTRIM(A.DESCRICAO_PRODUTO) AS "DESCRICAO_PRODUTO",
    RTRIM(A.GRUPO_PRODUTO) AS "GRUPO_PRODUTO",
    RTRIM(A.UNIDADE_MEDIDA) AS "UNIDADE_MEDIDA",
    A.QUANTIDADE_PRODUZIDA AS "QUANTIDADE_PRODUZIDA",
    A.QUANTIDADE_PERDA AS "QUANTIDADE_PERDA",
    NVL(E.QUANTIDADE_TOTAL, 0) - NVL(E.QUANTIDADE_POLIETILENO, 0) AS "QUANTIDADE_MATERIA_PRIMA",
    NVL(E.QUANTIDADE_POLIETILENO, 0) AS "QUANTIDADE_POLIETILENO",
    A.DATA_ENCERRAMENTO AS "DATA_ENCERRAMENTO_RAW"
FROM APONTAMENTOS A
LEFT JOIN EMPENHOS E ON E.FILIAL = A.FILIAL AND E.OP = A.OP
"""


COLUNAS_FINAIS = [
    "SISTEMA", "FILIAL", "OP", "CODIGO_PRODUTO", "DESCRICAO_PRODUTO",
    "GRUPO_PRODUTO", "UNIDADE_MEDIDA", "QUANTIDADE_PRODUZIDA",
    "QUANTIDADE_PERDA", "QUANTIDADE_MATERIA_PRIMA",
    "QUANTIDADE_POLIETILENO", "DATA_ENCERRAMENTO_OP",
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
                                    nome="sql.protheus", tag="SC2")
        log.warning("[SC2 DIAG] protheus: %d linhas em %.1fs",
                    len(df), time.monotonic() - t)
    finally:
        conn.close()

    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)

    df["SISTEMA"] = "PROTHEUS"
    df["DATA_ENCERRAMENTO_OP"] = df["DATA_ENCERRAMENTO_RAW"].apply(fmt_data_protheus)
    for col in ["QUANTIDADE_PRODUZIDA", "QUANTIDADE_PERDA",
                "QUANTIDADE_MATERIA_PRIMA", "QUANTIDADE_POLIETILENO"]:
        s = pd.to_numeric(df[col], errors="coerce")
        df[col] = s.apply(lambda x: _fmt_num_br(x, 3))
    return df[COLUNAS_FINAIS]


def _extrair_expresso() -> pd.DataFrame:
    # EXPRESSO é histórico fechado (01/10/2024 a 30/09/2025) — sempre entra
    # inteiro no relatório, sem filtrar por período. Pedro confirmou que o
    # arquivo não muda mais, então não faz sentido descartar linhas por
    # data pedida no front.
    df = carregar_op_consolidado()
    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    log.warning("[SC2 DIAG] expresso: %d linhas (histórico completo)", len(df))

    # Reset do índice do df filtrado — senão alinhamento com o out novo
    # (RangeIndex 0..N) desconfigura as primeiras linhas.
    df = df.reset_index(drop=True)

    out = pd.DataFrame()
    out["SISTEMA"] = ["EXPRESSO"] * len(df)
    # A partir da versão atual do Excel, o EXPRESSO carrega a coluna "Filial"
    # (strings "0101001" ou "0101002"). Antes era hardcoded "0101001".
    out["FILIAL"] = df["Filial"].astype(str).str.strip().values
    out["OP"] = coluna_sem_decimal(df["O.P."])
    out["CODIGO_PRODUTO"] = coluna_sem_decimal(df["Produto"])
    out["DESCRICAO_PRODUTO"] = df["Descrição do Produto"].fillna("").astype(str).str.strip().values
    out["GRUPO_PRODUTO"] = ""       # EXPRESSO não traz (decisão do Pedro)
    out["UNIDADE_MEDIDA"] = df["Unid"].fillna("").astype(str).str.strip().values
    out["QUANTIDADE_PRODUZIDA"] = pd.to_numeric(df["Quantidade"], errors="coerce").apply(
        lambda x: _fmt_num_br(x, 3)
    ).values
    out["QUANTIDADE_PERDA"] = ""           # EXPRESSO não traz
    out["QUANTIDADE_MATERIA_PRIMA"] = ""   # idem
    out["QUANTIDADE_POLIETILENO"] = ""     # idem
    out["DATA_ENCERRAMENTO_OP"] = df["Encerramento"].apply(ts_para_yyyymmdd).values
    return out[COLUNAS_FINAIS].reset_index(drop=True)


def extrair_sc2_op_consolidado(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    df_p = _extrair_protheus(data_inicio, data_fim, ctx)
    bater_heartbeat(ctx)
    df_e = _extrair_expresso()
    bater_heartbeat(ctx)
    log.warning("[SC2 DIAG] unificado: %d protheus + %d expresso", len(df_p), len(df_e))
    if df_p.empty and df_e.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    return pd.concat([df_p, df_e], ignore_index=True)[COLUNAS_FINAIS]
