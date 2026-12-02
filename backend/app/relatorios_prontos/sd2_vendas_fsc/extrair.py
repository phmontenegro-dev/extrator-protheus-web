"""
SD2010 — Vendas FSC do grupo 0015.

Protheus puro — não tem contraparte no sistema antigo EXPRESSO. Lista 40
clientes fixos (pedido do Pedro) e FILIAL '0101001'. Período parametrizado.

SEMÂNTICA idêntica ao `SD2010_Vendas_Conforme_Enviado.sql` que o Pedro
enviou, mas sem o CROSS APPLY/OUTER APPLY com ORDER BY — aquele padrão
faz o Oracle re-ordenar SB1010 e SA1010 POR LINHA de SD2010, e trava em
períodos grandes. Mesmo problema do CT2010 original.

Em vez disso: 3 CTEs filtradas, 1 pré-rank com ROW_NUMBER(), hash join.
Resultado idêntico, ordens de magnitude mais rápido.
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
WITH VENDAS AS (
    -- Primeiro corte: só o período, filial e clientes FSC. Vendas vai
    -- bater em índice de D2_FILIAL + D2_EMISSAO + D2_CLIENTE.
    SELECT
        D2_FILIAL, D2_DOC, D2_ITEM, D2_COD, D2_UM, D2_QUANT,
        D2_CLIENTE, D2_LOJA, D2_EMISSAO, D2_LOTECTL
    FROM SD2010
    WHERE D_E_L_E_T_ = ' '
      AND D2_FILIAL = '0101001'
      AND D2_EMISSAO BETWEEN :data_inicio AND :data_fim
      AND D2_TES <> '116'
      AND D2_CLIENTE IN ({_CLIENTES_FSC})
),
PRODUTOS_RANK AS (
    -- SB1010 ranqueado UMA vez por B1_COD (sem repetir por linha de SD2).
    -- Prefere a linha com B1_FILIAL = '0101001', depois a genérica, e
    -- desempata por maior Recno. EXISTS limita aos produtos que aparecem
    -- nas vendas. Inclui filtro de grupo pra reduzir ainda mais.
    SELECT B1_COD, B1_DESC, B1_GRUPO, rn
    FROM (
        SELECT
            B1.B1_COD, B1.B1_DESC, B1.B1_GRUPO,
            ROW_NUMBER() OVER (
                PARTITION BY B1.B1_COD
                ORDER BY CASE WHEN B1.B1_FILIAL = '0101001' THEN 0 ELSE 1 END,
                         B1.R_E_C_N_O_ DESC
            ) AS rn
        FROM SB1010 B1
        WHERE B1.D_E_L_E_T_ = ' '
          AND B1.B1_GRUPO = '0015'
          AND (B1.B1_FILIAL = '0101001' OR TRIM(B1.B1_FILIAL) IS NULL)
          AND EXISTS (SELECT 1 FROM VENDAS V WHERE V.D2_COD = B1.B1_COD)
    ) WHERE rn = 1
),
CLIENTES_RANK AS (
    -- Mesma estratégia pra SA1010.
    SELECT A1_COD, A1_LOJA, A1_NOME, rn
    FROM (
        SELECT
            C.A1_COD, C.A1_LOJA, C.A1_NOME,
            ROW_NUMBER() OVER (
                PARTITION BY C.A1_COD, C.A1_LOJA
                ORDER BY CASE WHEN C.A1_FILIAL = '0101001' THEN 0 ELSE 1 END,
                         C.R_E_C_N_O_ DESC
            ) AS rn
        FROM SA1010 C
        WHERE C.D_E_L_E_T_ = ' '
          AND (C.A1_FILIAL = '0101001' OR TRIM(C.A1_FILIAL) IS NULL)
          AND EXISTS (SELECT 1 FROM VENDAS V
                      WHERE V.D2_CLIENTE = C.A1_COD AND V.D2_LOJA = C.A1_LOJA)
    ) WHERE rn = 1
)
SELECT
    V.D2_FILIAL AS "FILIAL",
    V.D2_DOC AS "NUMERO_NF",
    V.D2_ITEM AS "ITEM_NF_VENDA",
    RTRIM(V.D2_COD) AS "CODIGO_PRODUTO",
    RTRIM(P.B1_DESC) AS "DESCRICAO_PRODUTO",
    RTRIM(P.B1_GRUPO) AS "GRUPO_PRODUTO",
    V.D2_UM AS "UNIDADE_MEDIDA",
    V.D2_QUANT AS "QUANTIDADE",
    CASE RTRIM(V.D2_UM)
        WHEN 'TN' THEN V.D2_QUANT * 1000
        WHEN 'KG' THEN V.D2_QUANT
        ELSE NULL
    END AS "QUANTIDADE_KG",
    V.D2_CLIENTE AS "COD_CLIENTE",
    RTRIM(C.A1_NOME) AS "CLIENTE",
    V.D2_EMISSAO AS "DATA_EMISSAO",
    V.D2_LOTECTL AS "LOTE"
FROM VENDAS V
-- INNER JOIN com PRODUTOS_RANK reproduz o filtro B1_GRUPO='0015' do SQL
-- original (CROSS APPLY descartava linhas sem match; INNER JOIN faz igual).
INNER JOIN PRODUTOS_RANK P ON P.B1_COD = V.D2_COD
LEFT JOIN CLIENTES_RANK C ON C.A1_COD = V.D2_CLIENTE AND C.A1_LOJA = V.D2_LOJA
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
