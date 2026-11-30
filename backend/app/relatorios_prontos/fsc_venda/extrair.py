"""
Extração — FSC Venda (Qualidade/FSC).

Portou a agregação pesada do Oracle (CTEs `Produtos` e `Clientes` com
DENSE_RANK, `OpsPorLote` com LISTAGG) para pandas/numpy. Oracle agora só
devolve dados crus de 4 queries indexadas; Python agrega, cruza, formata.

Mesma estratégia e padrão do fsc_producao. Semântica preservada em relação
ao SQL original.
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection

log = logging.getLogger(__name__)

_FETCH_BATCH = 5_000

# Filtro fixo pedido pelo Pedro — grupo de produto FSC.
GRUPO_FSC = "0015"


# ============================================================================
# Queries SQL
# ============================================================================
# Todos os filtros usam EXISTS correlacionados — Oracle otimiza como SEMI JOIN
# com hash. Mantém volume baixo no cliente.
# Filtro B1_GRUPO=:grupo aplicado em TODAS as queries pra garantir que só
# produtos FSC entrem.

_SQL_MOVIMENTOS = """
SELECT D.D2_FILIAL  AS "Filial",
       D.D2_EMISSAO AS "EmissaoRaw",
       D.D2_DOC     AS "NotaFiscal",
       D.D2_COD     AS "Produto",
       D.D2_UM      AS "UM",
       D.D2_LOTECTL AS "Lote",
       D.D2_QUANT   AS "Quantidade",
       D.D2_CLIENTE AS "Cliente",
       D.D2_LOJA    AS "Loja"
FROM SD2010 D
WHERE D.D_E_L_E_T_ = ' '
  AND D.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
  AND EXISTS (
      SELECT 1 FROM SB1010 B
      WHERE B.B1_COD = D.D2_COD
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

_SQL_CLIENTES = """
SELECT TRIM(A1_FILIAL) AS "Filial",
       A1_COD          AS "Codigo",
       A1_LOJA         AS "Loja",
       A1_NOME         AS "Nome",
       R_E_C_N_O_      AS "Recno"
FROM SA1010
WHERE D_E_L_E_T_ = ' '
  AND EXISTS (
      SELECT 1 FROM SD2010 D, SB1010 B
      WHERE D.D2_CLIENTE = A1_COD
        AND D.D2_LOJA = A1_LOJA
        AND D.D_E_L_E_T_ = ' '
        AND D.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
        AND B.B1_COD = D.D2_COD
        AND B.B1_GRUPO = :grupo
        AND B.D_E_L_E_T_ = ' '
  )
"""

_SQL_OPS_POR_LOTE = """
SELECT DISTINCT H.H6_FILIAL  AS "Filial",
                H.H6_PRODUTO AS "Produto",
                H.H6_LOTECTL AS "Lote",
                H.H6_OP      AS "OP"
FROM SH6010 H
WHERE H.D_E_L_E_T_ = ' '
  AND TRIM(H.H6_OP) IS NOT NULL
  AND EXISTS (
      SELECT 1 FROM SD2010 D, SB1010 B
      WHERE D.D2_FILIAL = H.H6_FILIAL
        AND D.D2_COD = H.H6_PRODUTO
        AND D.D2_LOTECTL = H.H6_LOTECTL
        AND D.D_E_L_E_T_ = ' '
        AND D.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
        AND TRIM(D.D2_LOTECTL) IS NOT NULL
        AND B.B1_COD = D.D2_COD
        AND B.B1_GRUPO = :grupo
        AND B.D_E_L_E_T_ = ' '
  )
"""


COLUNAS_FINAIS = [
    "FILIAL", "DATA", "NOTA_FISCAL", "PRODUTO", "DESCRICAO_PRODUTO",
    "UNIDADE_MEDIDA", "LOTE", "QUANTIDADE", "OP", "GRUPO_PRODUTO",
    "CLIENTE", "DECLARACAO_FSC",
]


# ============================================================================
# Helpers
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
        "[FSC_V DIAG] %s.execute() voltou em %.1fs (%d colunas)",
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
                "[FSC_V DIAG] %s.fetchmany #%d: %d linhas em %.2fs (acum: %d / %.1fs)",
                nome, batch_num, len(lote), dt, total, time.monotonic() - t_fetch,
            )
        if ctx is not None:
            try: ctx.heartbeat()
            except Exception: pass
    log.warning(
        "[FSC_V DIAG] %s.fetch total: %d batches / %d linhas / %.1fs",
        nome, batch_num, total, time.monotonic() - t_fetch,
    )

    if batches:
        linhas = [row for lote in batches for row in lote]
        df = pd.DataFrame(linhas, columns=colunas)
    else:
        df = pd.DataFrame(columns=colunas)
    return df


def _concat_unicos(serie) -> str:
    vistos = []
    for v in serie:
        if v is None:
            continue
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none"):
            continue
        if s not in vistos:
            vistos.append(s)
    return ", ".join(vistos)


def _fmt_data_yyyymmdd(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


def _fmt_num_br(x, casas: int) -> str:
    """
    Formato número PT-BR (vírgula decimal). Arredonda em `casas` casas pra
    eliminar ruído float. Vazio se NaN. Força Excel BR a interpretar como
    número (evita que "." vire separador de milhares).
    """
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    try:
        return f"{float(x):.{casas}f}".replace(".", ",")
    except (TypeError, ValueError):
        return ""


def _rankear_por_filial(chaves: pd.DataFrame, fonte: pd.DataFrame,
                        chaves_cols: list[str], return_cols: list[str]) -> pd.DataFrame:
    """
    Pra cada linha em `chaves`, acha a melhor linha de `fonte` por chaves_cols,
    preferindo filial-específica (coluna "Filial"). Devolve DataFrame com
    `chaves_cols` + `return_cols` (valores da melhor linha).
    """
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

    # Melhor filial-específica
    f_fil = fonte[fonte["Filial_s"] != ""].sort_values("Recno", ascending=False)
    f_fil = f_fil.drop_duplicates(subset=fil_cols + ["Filial_s"], keep="first")
    m1 = ch.merge(f_fil[fil_cols + ["Filial_s"] + return_cols],
                  on=fil_cols + ["Filial_s"], how="left")

    # Melhor genérica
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

def extrair_fsc_venda(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    def _bater():
        if ctx is not None:
            try: ctx.heartbeat()
            except Exception: pass

    def _marco(nome, t0, qtd=None):
        dt = time.monotonic() - t0
        if qtd is None:
            log.warning("[FSC_V DIAG] %s em %.1fs", nome, dt)
        else:
            log.warning("[FSC_V DIAG] %s em %.1fs (%d linhas)", nome, dt, qtd)

    params = {"data_inicio": data_inicio, "data_fim": data_fim, "grupo": GRUPO_FSC}
    params_grupo = {"grupo": GRUPO_FSC}

    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        mov = _read_sql_com_heartbeat(conn, _SQL_MOVIMENTOS, params, ctx, "sql.movimentos")
        _marco("sql.movimentos", t, len(mov))
        _bater()

        if mov.empty:
            return pd.DataFrame(columns=COLUNAS_FINAIS)

        t = time.monotonic()
        prods = _read_sql_com_heartbeat(conn, _SQL_PRODUTOS, params_grupo, ctx, "sql.produtos")
        _marco("sql.produtos", t, len(prods))
        _bater()

        t = time.monotonic()
        cli = _read_sql_com_heartbeat(conn, _SQL_CLIENTES, params, ctx, "sql.clientes")
        _marco("sql.clientes", t, len(cli))
        _bater()

        t = time.monotonic()
        ops = _read_sql_com_heartbeat(conn, _SQL_OPS_POR_LOTE, params, ctx, "sql.ops_por_lote")
        _marco("sql.ops_por_lote", t, len(ops))
        _bater()
    finally:
        conn.close()

    # Normaliza chaves (strip completo) ANTES de qualquer rank/merge.
    # Igual fsc_producao: fundamental pra H6_PRODUTO/B1_COD casarem.
    t = time.monotonic()
    for c in ["Filial", "Produto", "Cliente", "Loja", "Lote"]:
        if c in mov.columns:
            mov[c] = mov[c].astype(str).str.strip()
    for c in ["Filial", "Codigo"]:
        if c in prods.columns:
            prods[c] = prods[c].astype(str).str.strip()
    for c in ["Filial", "Codigo", "Loja"]:
        if c in cli.columns:
            cli[c] = cli[c].astype(str).str.strip()
    if not ops.empty:
        for c in ["Filial", "Produto", "Lote", "OP"]:
            ops[c] = ops[c].astype(str).str.strip()
    _marco("normalizar_chaves", t)
    _bater()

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

    # Rank clientes
    t = time.monotonic()
    chaves_cli = mov[["Filial", "Cliente", "Loja"]].drop_duplicates()
    cli_rank = _rankear_por_filial(
        chaves_cli.rename(columns={"Cliente": "Codigo"}),
        cli, chaves_cols=["Codigo", "Loja"], return_cols=["Nome"],
    ).rename(columns={"Codigo": "Cliente", "Nome": "CLIENTE"})
    _marco("rank_clientes", t, len(cli_rank))
    _bater()

    # Agrega OPs por (Filial, Produto, Lote)
    t = time.monotonic()
    if not ops.empty:
        ops_agg = ops.groupby(["Filial", "Produto", "Lote"], sort=False, as_index=False).agg(
            OP=("OP", _concat_unicos),
        )
    else:
        ops_agg = pd.DataFrame(columns=["Filial", "Produto", "Lote", "OP"])
    _marco("agregar_ops", t, len(ops_agg))
    _bater()

    # Monta output
    t = time.monotonic()
    df = mov.copy()
    df = df.merge(prod_rank, on=["Filial", "Produto"], how="left")
    df = df.merge(cli_rank, on=["Filial", "Cliente", "Loja"], how="left")
    if not ops_agg.empty:
        df = df.merge(ops_agg, on=["Filial", "Produto", "Lote"], how="left")
    else:
        df["OP"] = ""

    # Quantidade: TN × 1000 (converte pra KG — pedido do Pedro), resto mantém
    um = df["UM"].fillna("").astype(str).str.strip()
    qtd = pd.to_numeric(df["Quantidade"], errors="coerce")
    qtd_conv = np.where(um == "TN", qtd * 1000, qtd)
    # Como convertemos TN→KG, UM final vira "KG" nas linhas que eram TN.
    um_final = np.where(um == "TN", "KG", um)

    df["FILIAL"] = df["Filial"]
    df["DATA"] = df["EmissaoRaw"].apply(_fmt_data_yyyymmdd)
    df["NOTA_FISCAL"] = df["NotaFiscal"]
    df["PRODUTO"] = df["Produto"]
    df["UNIDADE_MEDIDA"] = um_final
    df["LOTE"] = df["Lote"]
    df["OP"] = df["OP"].fillna("")
    df["CLIENTE"] = df["CLIENTE"].fillna("")
    df["DECLARACAO_FSC"] = ""  # placeholder (igual original CAST(NULL AS VARCHAR2))
    df["QUANTIDADE"] = pd.Series(qtd_conv).apply(lambda x: _fmt_num_br(x, 3))

    # Garante preenchimento vazio pras colunas de lookup
    for c in ["DESCRICAO_PRODUTO", "GRUPO_PRODUTO"]:
        if c in df.columns:
            df[c] = df[c].fillna("").astype(str).str.rstrip()
        else:
            df[c] = ""

    df_out = df[COLUNAS_FINAIS].reset_index(drop=True)
    _marco("montar_output", t, len(df_out))
    return df_out
