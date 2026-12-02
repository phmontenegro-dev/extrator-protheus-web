"""
SD2010 — Vendas FSC do grupo 0015.

Protheus puro — não tem contraparte no sistema antigo EXPRESSO. Lista 40
clientes fixos (pedido do Pedro) e FILIAL '0101001'. Período parametrizado.

SQL idêntico ao `SD2010_Vendas_Conforme_Enviado.sql` que o Pedro enviou,
só trocando as datas hard-coded por binds (:data_inicio, :data_fim) e
mantendo a lista de clientes inline — ela é a definição do relatório.
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    read_sql_com_heartbeat, fmt_data_protheus, bater_heartbeat,
)

log = logging.getLogger(__name__)


# Lista fixa de clientes FSC, exatamente como veio no SQL original.
_CLIENTES_FSC = (
    "'01838723','00001696','00001702','00002081','00002201',"
    "'00002117','00002519','00001721','00001392','00001393',"
    "'00001419','00001421','00001422','00001427','00001429',"
    "'00001430','00001758','00001442','00001445','00001650',"
    "'00001651','00001676','00001677','00002287','00002603',"
    "'00001394','00001432','00001441','00001423','00001657',"
    "'00001426','00002630','00001647','00002078','00002120',"
    "'00002170','00002429','00002466','00002051','02914460'"
)

_SQL_VENDAS = f"""
SELECT
    SD2.D2_FILIAL AS "FILIAL",
    SD2.D2_DOC AS "NUMERO_NF",
    SD2.D2_ITEM AS "ITEM_NF_VENDA",
    RTRIM(SD2.D2_COD) AS "CODIGO_PRODUTO",
    RTRIM(SB1.B1_DESC) AS "DESCRICAO_PRODUTO",
    RTRIM(SB1.B1_GRUPO) AS "GRUPO_PRODUTO",
    SD2.D2_UM AS "UNIDADE_MEDIDA",
    SD2.D2_QUANT AS "QUANTIDADE",
    CASE RTRIM(SD2.D2_UM)
        WHEN 'TN' THEN SD2.D2_QUANT * 1000
        WHEN 'KG' THEN SD2.D2_QUANT
        ELSE NULL
    END AS "QUANTIDADE_KG",
    SD2.D2_CLIENTE AS "COD_CLIENTE",
    RTRIM(SA1.A1_NOME) AS "CLIENTE",
    SD2.D2_EMISSAO AS "DATA_EMISSAO",
    SD2.D2_LOTECTL AS "LOTE"
FROM SD2010 SD2
CROSS APPLY (
    SELECT P.B1_DESC, P.B1_GRUPO
    FROM SB1010 P
    WHERE P.B1_COD = SD2.D2_COD
      AND P.D_E_L_E_T_ = ' '
      AND (P.B1_FILIAL = SD2.D2_FILIAL OR TRIM(P.B1_FILIAL) IS NULL)
    ORDER BY CASE WHEN P.B1_FILIAL = SD2.D2_FILIAL THEN 0 ELSE 1 END,
             P.R_E_C_N_O_ DESC
    FETCH FIRST 1 ROW ONLY
) SB1
OUTER APPLY (
    SELECT C.A1_NOME
    FROM SA1010 C
    WHERE C.A1_COD = SD2.D2_CLIENTE
      AND C.D_E_L_E_T_ = ' '
      AND (C.A1_FILIAL = SD2.D2_FILIAL OR TRIM(C.A1_FILIAL) IS NULL)
    ORDER BY CASE WHEN C.A1_FILIAL = SD2.D2_FILIAL THEN 0 ELSE 1 END,
             C.R_E_C_N_O_ DESC
    FETCH FIRST 1 ROW ONLY
) SA1
WHERE SD2.D_E_L_E_T_ = ' '
  AND SB1.B1_GRUPO = '0015'
  AND SD2.D2_CLIENTE IN ({_CLIENTES_FSC})
  AND SD2.D2_TES <> '116'
  AND SD2.D2_FILIAL = '0101001'
  AND SD2.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


COLUNAS_FINAIS = [
    "FILIAL", "NUMERO_NF", "ITEM_NF_VENDA", "CODIGO_PRODUTO",
    "DESCRICAO_PRODUTO", "GRUPO_PRODUTO", "UNIDADE_MEDIDA",
    "QUANTIDADE", "QUANTIDADE_KG", "COD_CLIENTE", "CLIENTE",
    "DATA_EMISSAO", "LOTE",
]


def extrair_sd2_vendas_fsc(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    params = {"data_inicio": data_inicio, "data_fim": data_fim}

    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        df = read_sql_com_heartbeat(conn, _SQL_VENDAS, params, ctx,
                                    nome="sql.vendas", tag="SD2V")
        log.warning("[SD2V DIAG] vendas: %d linhas em %.1fs",
                    len(df), time.monotonic() - t)
    finally:
        conn.close()

    bater_heartbeat(ctx)

    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)

    # Formato de data pra saída
    df["DATA_EMISSAO"] = df["DATA_EMISSAO"].apply(fmt_data_protheus)

    # Colunas numéricas como string PT-BR
    for col, casas in [("QUANTIDADE", 3), ("QUANTIDADE_KG", 3)]:
        s = pd.to_numeric(df[col], errors="coerce")
        df[col] = s.apply(lambda x: "" if pd.isna(x) else f"{float(x):.{casas}f}".replace(".", ","))

    # Garante ordem das colunas
    for c in COLUNAS_FINAIS:
        if c not in df.columns:
            df[c] = ""
    return df[COLUNAS_FINAIS].reset_index(drop=True)
