"""
Compras — SD1010 (Protheus) unificado com Entradas_EXPRESSO.

Protheus (SD1010 + SB1010 + SA2010):
    Entradas do grupo '0015' nas filiais '0101001' e '0101006', excluindo
    TES '116'. Idêntico ao SD1010_Compras_Conforme_Enviado.sql do Pedro.

EXPRESSO (entradas.xlsx):
    Entradas antigas do sistema legado. Colunas: Data, N. Fiscal/Série,
    Produto, Descrição do Produto, Unid, Grupo, Descrição do Grupo,
    Fabric., Descrição do Fabricante, Lote, Qtde Lote Ton.

Decisões do Pedro:
    - Coluna SISTEMA em cada linha.
    - FILIAL '0101001' fixa no EXPRESSO.
    - "N. Fiscal/Série" ("86340/1") separado em NUMERO_NF ("86340") e
      SERIE ("1"). Protheus já tem D1_DOC + D1_SERIE separados.
    - Fabric. (EXPRESSO) → COD_FORNECEDOR; Descrição do Fabricante → FORNECEDOR.
    - GRUPO_PRODUTO do EXPRESSO descartado (não bate com o '0015').
    - TES, ITEM_NF_COMPRA vazios no EXPRESSO.
    - "Qtde Lote Ton." × 1000 vira QUANTIDADE_KG (bate com o CASE do Protheus).
    - QUANTIDADE (na unid. original) do EXPRESSO = o valor direto da Qtde Lote Ton.
    - EXPRESSO filtrado pelo mesmo período via coluna "Data".
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    read_sql_com_heartbeat, fmt_data_protheus, bater_heartbeat,
    carregar_entradas, filtrar_por_data, ts_para_yyyymmdd,
    coluna_sem_decimal, to_str_sem_decimal,
)

log = logging.getLogger(__name__)


_SQL_PROTHEUS = """
SELECT
    SD1.D1_FILIAL AS "FILIAL",
    SD1.D1_DOC AS "NUMERO_NF",
    SD1.D1_SERIE AS "SERIE",
    SD1.D1_ITEM AS "ITEM_NF_COMPRA",
    RTRIM(SD1.D1_COD) AS "CODIGO_PRODUTO",
    RTRIM(SB1.B1_DESC) AS "DESCRICAO_PRODUTO",
    RTRIM(SB1.B1_GRUPO) AS "GRUPO_PRODUTO",
    SD1.D1_UM AS "UNIDADE_MEDIDA",
    SD1.D1_QUANT AS "QUANTIDADE",
    CASE RTRIM(SD1.D1_UM)
        WHEN 'TN' THEN SD1.D1_QUANT * 1000
        WHEN 'KG' THEN SD1.D1_QUANT
        ELSE NULL
    END AS "QUANTIDADE_KG",
    SD1.D1_FORNECE AS "COD_FORNECEDOR",
    SA2.A2_NOME AS "FORNECEDOR",
    SD1.D1_TES AS "TES",
    SD1.D1_EMISSAO AS "DATA_EMISSAO",
    SD1.D1_LOTECTL AS "LOTE"
FROM SD1010 SD1
INNER JOIN SB1010 SB1 ON SB1.B1_COD = SD1.D1_COD
INNER JOIN SA2010 SA2 ON SA2.A2_COD = SD1.D1_FORNECE
WHERE SD1.D_E_L_E_T_ = ' '
  AND SB1.D_E_L_E_T_ = ' '
  AND SB1.B1_GRUPO = '0015'
  AND SD1.D1_TES <> '116'
  AND SD1.D1_FILIAL IN ('0101001','0101002','0101006')
  AND SD1.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


COLUNAS_FINAIS = [
    "SISTEMA", "FILIAL", "NUMERO_NF", "SERIE", "ITEM_NF_COMPRA",
    "CODIGO_PRODUTO", "DESCRICAO_PRODUTO", "GRUPO_PRODUTO",
    "UNIDADE_MEDIDA", "QUANTIDADE", "QUANTIDADE_KG",
    "COD_FORNECEDOR", "FORNECEDOR", "TES", "DATA_EMISSAO", "LOTE",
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
                                    nome="sql.protheus", tag="SD1")
        log.warning("[SD1 DIAG] protheus: %d linhas em %.1fs",
                    len(df), time.monotonic() - t)
    finally:
        conn.close()

    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)

    df["SISTEMA"] = "PROTHEUS"
    df["DATA_EMISSAO"] = df["DATA_EMISSAO"].apply(fmt_data_protheus)
    for col in ["QUANTIDADE", "QUANTIDADE_KG"]:
        s = pd.to_numeric(df[col], errors="coerce")
        df[col] = s.apply(lambda x: _fmt_num_br(x, 3))
    # normaliza strip pra campos textuais
    for col in ["NUMERO_NF", "SERIE", "ITEM_NF_COMPRA", "COD_FORNECEDOR",
                "FORNECEDOR", "TES", "LOTE"]:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str).str.strip()
    return df[COLUNAS_FINAIS]


def _separar_nf_serie(valor):
    """'86340/1' → ('86340', '1'). Se não tem '/', série fica vazia.
    Normaliza ints salvos como float ('86340.0/1.0' → '86340/1')."""
    if valor is None:
        return "", ""
    s = str(valor).strip()
    if not s or s.lower() in ("nan", "none"):
        return "", ""
    if "/" in s:
        nf, serie = s.split("/", 1)
        return to_str_sem_decimal(nf), to_str_sem_decimal(serie)
    return to_str_sem_decimal(s), ""


def _extrair_expresso() -> pd.DataFrame:
    # EXPRESSO é histórico fechado — sempre entra inteiro. Ver comentário
    # no sc2_op_consolidado.
    df = carregar_entradas()
    if df.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    log.warning("[SD1 DIAG] expresso: %d linhas (histórico completo)", len(df))

    # Separa NF/Série
    nfs_series = df["N. Fiscal/Série"].apply(_separar_nf_serie)
    nfs = nfs_series.apply(lambda t: t[0])
    series = nfs_series.apply(lambda t: t[1])

    # Qtde em TN → QUANTIDADE_KG (× 1000); QUANTIDADE também recebe o valor
    # original pra ser consistente com o Protheus (QUANTIDADE na UM da linha).
    qtd_tn = pd.to_numeric(df["Qtde Lote Ton."], errors="coerce")
    qtd_kg = qtd_tn * 1000

    out = pd.DataFrame()
    out["SISTEMA"] = ["EXPRESSO"] * len(df)
    # A partir da versão atual do Excel, o EXPRESSO carrega a coluna "Filial"
    # (strings "0101001" ou "0101002"). Antes era hardcoded "0101001".
    out["FILIAL"] = df["Filial"].astype(str).str.strip().values
    out["NUMERO_NF"] = nfs.values
    out["SERIE"] = series.values
    out["ITEM_NF_COMPRA"] = ""  # EXPRESSO não tem
    out["CODIGO_PRODUTO"] = coluna_sem_decimal(df["Produto"])
    out["DESCRICAO_PRODUTO"] = df["Descrição do Produto"].fillna("").astype(str).str.strip().values
    out["GRUPO_PRODUTO"] = ""  # EXPRESSO descartado
    out["UNIDADE_MEDIDA"] = df["Unid"].fillna("").astype(str).str.strip().values
    out["QUANTIDADE"] = qtd_tn.apply(lambda x: _fmt_num_br(x, 3)).values
    out["QUANTIDADE_KG"] = qtd_kg.apply(lambda x: _fmt_num_br(x, 3)).values
    out["COD_FORNECEDOR"] = coluna_sem_decimal(df["Fabric."])
    out["FORNECEDOR"] = df["Descrição do Fabricante"].fillna("").astype(str).str.strip().values
    out["TES"] = ""  # EXPRESSO não tem
    out["DATA_EMISSAO"] = df["Data"].apply(ts_para_yyyymmdd).values
    out["LOTE"] = coluna_sem_decimal(df["Lote"])
    return out[COLUNAS_FINAIS].reset_index(drop=True)


def extrair_sd1_compras(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    df_p = _extrair_protheus(data_inicio, data_fim, ctx)
    bater_heartbeat(ctx)
    df_e = _extrair_expresso()
    bater_heartbeat(ctx)
    log.warning("[SD1 DIAG] unificado: %d protheus + %d expresso",
                len(df_p), len(df_e))
    if df_p.empty and df_e.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)
    return pd.concat([df_p, df_e], ignore_index=True)[COLUNAS_FINAIS]
