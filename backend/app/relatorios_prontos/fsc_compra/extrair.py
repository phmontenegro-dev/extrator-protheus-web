"""
Extração — FSC Compra (Qualidade/FSC).

Portou a agregação pesada do Oracle (CTEs `Produtos` e `Fornecedores` com
DENSE_RANK) para pandas. Oracle só devolve dados crus de 3 queries
indexadas; Python agrega, cruza, formata.

Mesma estratégia do fsc_producao e fsc_venda. Semântica preservada.
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection

log = logging.getLogger(__name__)

_FETCH_BATCH = 5_000

GRUPO_FSC = "0015"


# ============================================================================
# Queries SQL
# ============================================================================

_SQL_MOVIMENTOS = """
SELECT D.D1_FILIAL  AS "Filial",
       D.D1_EMISSAO AS "EmissaoRaw",
       D.D1_DOC     AS "NotaFiscal",
       D.D1_COD     AS "Produto",
       D.D1_UM      AS "UM",
       D.D1_LOTECTL AS "Lote",
       D.D1_QUANT   AS "Quantidade",
       D.D1_FORNECE AS "Fornecedor",
       D.D1_LOJA    AS "Loja"
FROM SD1010 D
WHERE D.D_E_L_E_T_ = ' '
  AND D.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
  AND EXISTS (
      SELECT 1 FROM SB1010 B
      WHERE B.B1_COD = D.D1_COD
        AND B.B1_GRUPO = :grupo
        AND B.D_E_L_E_T_ = ' '
  )
"""

_SQL_PRODUTOS = """
SELECT TRIM(B1_FILIAL) AS "Filial",
       B1_COD          AS "Codigo",
       RTRIM(B1_DESC)  AS "Descricao",
       B1_GRUPO        AS "Grupo",
       R_E_C_N_O_      AS "Recno"
FROM SB1010
WHERE D_E_L_E_T_ = ' '
  AND B1_GRUPO = :grupo
"""

_SQL_FORNECEDORES = """
SELECT TRIM(A2_FILIAL) AS "Filial",
       A2_COD          AS "Codigo",
       A2_LOJA         AS "Loja",
       A2_NOME         AS "Nome",
       R_E_C_N_O_      AS "Recno"
FROM SA2010
WHERE D_E_L_E_T_ = ' '
  AND EXISTS (
      SELECT 1 FROM SD1010 D, SB1010 B
      WHERE D.D1_FORNECE = A2_COD
        AND D.D1_LOJA = A2_LOJA
        AND D.D_E_L_E_T_ = ' '
        AND D.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
        AND B.B1_COD = D.D1_COD
        AND B.B1_GRUPO = :grupo
        AND B.D_E_L_E_T_ = ' '
  )
"""


COLUNAS_FINAIS = [
    "FILIAL", "DATA", "NOTA_FISCAL", "PRODUTO", "DESCRICAO_PRODUTO",
    "UNIDADE_MEDIDA", "LOTE", "QUANTIDADE", "GRUPO_PRODUTO",
    "FORNECEDOR", "DECLARACAO_FSC",
]


# ============================================================================
# Helpers (iguais aos do fsc_venda — duplicados pra manter cada relatório
# auto-contido; o _ no início do nome do módulo evita a auto-descoberta).
# ============================================================================

def _read_sql_com_heartbeat(conn, sql, params, ctx, nome):
    cur = conn.cursor()
    try:
        cur.arraysize = _FETCH_BATCH
        cur.prefetchrows = _FETCH_BATCH + 1
    except Exception:
        pass
    t_exec = time.monotonic()
    cur.execute(sql, params or {})
    colunas = [d[0] for d in cur.description] if cur.description else []
    log.warning(
        "[FSC_C DIAG] %s.execute() voltou em %.1fs (%d colunas)",
        nome, time.monotonic() - t_exec, len(colunas),
    )
    if ctx is not None:
        try: ctx.heartbeat()
        except Exception: pass

    batches, total, batch_num = [], 0, 0
    t_fetch = time.monotonic()
    while True:
        t_batch = time.monotonic()
        lote = cur.fetchmany(_FETCH_BATCH)
        dt = time.monotonic() - t_batch
        if not lote:
            break
        batch_num += 1
        total += len(lote)
        batches.append(lote)
        if dt > 5.0 or batch_num % 20 == 0:
            log.warning(
                "[FSC_C DIAG] %s.fetchmany #%d: %d linhas em %.2fs (acum: %d / %.1fs)",
                nome, batch_num, len(lote), dt, total, time.monotonic() - t_fetch,
            )
        if ctx is not None:
            try: ctx.heartbeat()
            except Exception: pass
    log.warning(
        "[FSC_C DIAG] %s.fetch total: %d batches / %d linhas / %.1fs",
        nome, batch_num, total, time.monotonic() - t_fetch,
    )

    if batches:
        linhas = [row for lote in batches for row in lote]
        df = pd.DataFrame(linhas, columns=colunas)
    else:
        df = pd.DataFrame(columns=colunas)
    return df


def _fmt_data_yyyymmdd(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


def _fmt_num_br(x, casas: int = 3) -> str:
    """Arredonda e devolve string com vírgula decimal, pro Excel BR interpretar."""
    if x is None:
        return ""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return ""
    if np.isnan(f):
        return ""
    return f"{f:.{casas}f}".replace(".", ",")


def _rankear_por_filial(chaves: pd.DataFrame, fonte: pd.DataFrame,
                        chaves_cols: list[str], return_cols: list[str]) -> pd.DataFrame:
    """Idêntico ao fsc_venda — rank por (chaves + Filial) preferindo específica."""
    if fonte.empty or chaves.empty:
        out = chaves.copy()
        for c in return_cols:
            out[c] = None
        return out

    fonte = fonte.copy()
    fonte["Filial_s"] = fonte["Filial"].fillna("").astype(str).str.strip()
    for c in chaves_cols:
        fonte[c + "_s"] = fonte[c].astype(str).str.rstrip()

    ch = chaves.copy()
    ch["Filial_s"] = ch["Filial"].astype(str).str.strip()
    for c in chaves_cols:
        ch[c + "_s"] = ch[c].astype(str).str.rstrip()

    fil_cols = [c + "_s" for c in chaves_cols]

    f_fil = fonte[fonte["Filial_s"] != ""].sort_values("Recno", ascending=False)
    f_fil = f_fil.drop_duplicates(subset=fil_cols + ["Filial_s"], keep="first")
    m1 = ch.merge(f_fil[fil_cols + ["Filial_s"] + return_cols],
                  on=fil_cols + ["Filial_s"], how="left")

    f_gen = fonte[fonte["Filial_s"] == ""].sort_values("Recno", ascending=False)
    f_gen = f_gen.drop_duplicates(subset=fil_cols, keep="first")
    m2 = ch.merge(f_gen[fil_cols + return_cols], on=fil_cols, how="left",
                  suffixes=("", "_gen"))

    out = chaves.copy()
    for c in return_cols:
        valores = m1[c].copy()
        mask_null = valores.isna()
        valores.loc[mask_null] = m2[c].values[mask_null]
        out[c] = valores.values
    return out


# ============================================================================
# Função principal
# ============================================================================

def extrair_fsc_compra(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    def _bater():
        if ctx is not None:
            try: ctx.heartbeat()
            except Exception: pass

    def _marco(nome, t0, qtd=None):
        dt = time.monotonic() - t0
        if qtd is None:
            log.warning("[FSC_C DIAG] %s em %.1fs", nome, dt)
        else:
            log.warning("[FSC_C DIAG] %s em %.1fs (%d linhas)", nome, dt, qtd)

    params_periodo = {"data_inicio": data_inicio, "data_fim": data_fim}
    params_mov = {**params_periodo, "grupo": GRUPO_FSC}
    params_prod = {"grupo": GRUPO_FSC}
    params_forn = {**params_periodo, "grupo": GRUPO_FSC}

    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        mov = _read_sql_com_heartbeat(conn, _SQL_MOVIMENTOS, params_mov, ctx, "sql.movimentos")
        _marco("sql.movimentos", t, len(mov))
        _bater()

        if mov.empty:
            return pd.DataFrame(columns=COLUNAS_FINAIS)

        t = time.monotonic()
        prods = _read_sql_com_heartbeat(conn, _SQL_PRODUTOS, params_prod, ctx, "sql.produtos")
        _marco("sql.produtos", t, len(prods))
        _bater()

        t = time.monotonic()
        forn = _read_sql_com_heartbeat(conn, _SQL_FORNECEDORES, params_forn, ctx, "sql.fornecedores")
        _marco("sql.fornecedores", t, len(forn))
        _bater()
    finally:
        conn.close()

    # Normalizar chaves (strip) ANTES de qualquer merge/rank, pra não perder
    # matches por padding de CHAR do Oracle. Mesmo bug do fsc_producao.
    for c in ["Filial", "Produto", "Lote", "Fornecedor", "Loja"]:
        if c in mov.columns:
            mov[c] = mov[c].astype(str).str.strip()

    # Rank produtos
    t = time.monotonic()
    chaves_prod = mov[["Filial", "Produto"]].drop_duplicates()
    prod_rank = _rankear_por_filial(
        chaves_prod.rename(columns={"Produto": "Codigo"}),
        prods, chaves_cols=["Codigo"], return_cols=["Descricao", "Grupo"],
    ).rename(columns={"Codigo": "Produto",
                      "Descricao": "DESCRICAO_PRODUTO", "Grupo": "GRUPO_PRODUTO"})
    _marco("rank_produtos", t, len(prod_rank))
    _bater()

    # Rank fornecedores
    t = time.monotonic()
    chaves_forn = mov[["Filial", "Fornecedor", "Loja"]].drop_duplicates()
    forn_rank = _rankear_por_filial(
        chaves_forn.rename(columns={"Fornecedor": "Codigo"}),
        forn, chaves_cols=["Codigo", "Loja"], return_cols=["Nome"],
    ).rename(columns={"Codigo": "Fornecedor", "Nome": "FORNECEDOR"})
    _marco("rank_fornecedores", t, len(forn_rank))
    _bater()

    # Monta output
    t = time.monotonic()
    df = mov.copy()

    df = df.merge(prod_rank, on=["Filial", "Produto"], how="left")
    df = df.merge(forn_rank, on=["Filial", "Fornecedor", "Loja"], how="left")

    # Quantidade: TN × 1000 e vira KG; resto mantém. Formato BR (vírgula).
    um_orig = df["UM"].fillna("").astype(str).str.strip()
    qtd = pd.to_numeric(df["Quantidade"], errors="coerce")
    qtd_conv = np.where(um_orig == "TN", qtd * 1000, qtd)
    um_final = np.where(um_orig == "TN", "KG", um_orig)

    df["FILIAL"] = df["Filial"]
    df["DATA"] = df["EmissaoRaw"].apply(_fmt_data_yyyymmdd)
    df["NOTA_FISCAL"] = df["NotaFiscal"]
    df["PRODUTO"] = df["Produto"]
    df["UNIDADE_MEDIDA"] = um_final
    df["LOTE"] = df["Lote"]
    df["QUANTIDADE"] = pd.Series(qtd_conv).apply(lambda x: _fmt_num_br(x, 3))
    df["FORNECEDOR"] = df["FORNECEDOR"].fillna("")
    df["DECLARACAO_FSC"] = ""  # placeholder (igual original CAST(NULL AS VARCHAR2))

    df_out = df[COLUNAS_FINAIS].reset_index(drop=True)
    _marco("montar_output", t, len(df_out))
    return df_out
