"""
Extração — FSC Relatório de Produção (Produção).

Portou toda a agregação pesada do Oracle (CTEs `Produtos` com DENSE_RANK,
`OrigensCompra` com DISTINCT em JOIN de SD1010, `Empenhos` com SUM
agregado) para pandas/numpy vetorizado. Oracle agora só faz 4 consultas
simples indexadas e devolve dados crus; Python agrega, cruza, formata.

Mesma estratégia que resolveu CT2010 (6min+ → 10s) e op_produtivo (6h+ → segs).

Pipeline:
  1. Oracle devolve 4 datasets crus:
     - Movimentos (SH6010 do período, só produtos do grupo FSC fixo)
     - Produtos (SB1010 do grupo FSC, pra ranking de descrição)
     - Origens (SD1010 das compras cujo lote aparece em algum movimento)
     - Empenhos (SD4010 agregado por Filial+OP+Lote)
  2. Python rankeia descrição por filial (prefere específica sobre genérica)
  3. Python agrega origens por (Filial, Lote) concatenando NFs/datas/MPs
     — mesmo padrão do _consolidar_nfs do CT2010
  4. Python junta tudo e calcula PERDA_PERCENTUAL/APROVEITAMENTO_PERCENTUAL

Semântica preservada em relação ao SQL original. Mudança intencional: no
original cada origem gerava uma linha nova (movimento duplicado); aqui
cada movimento é 1 linha e as origens múltiplas são concatenadas em uma
única célula separada por ", ".

Filtro de grupo FIXO: B1_GRUPO = '0015' (configurável mudando GRUPO_FSC).
"""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection

log = logging.getLogger(__name__)


# Filtro fixo pedido pelo Pedro — grupo de produto FSC.
GRUPO_FSC = "0015"

# Tamanho do batch de fetchmany (libera o GIL entre lotes + bate heartbeat).
_FETCH_BATCH = 5_000


# ============================================================================
# Queries SQL — simples, indexadas, nenhuma com DENSE_RANK ou DISTINCT pesado
# ============================================================================

# Query 1: Movimentos do período, só pra produtos do grupo FSC.
# EXISTS em SB1010 garante que o Oracle usa índice de B1_COD + B1_GRUPO.
_SQL_MOVIMENTOS = """
SELECT H.H6_FILIAL  AS "Filial",
       H.H6_OP      AS "OP",
       H.H6_PRODUTO AS "Produto",
       H.H6_LOTECTL AS "Lote",
       H.H6_XLOTELI AS "LoteOrigem",
       H.H6_QTDPROD AS "QtdProd",
       H.H6_QTDPERD AS "QtdPerd",
       H.H6_DATAFIN AS "DataOpRaw"
FROM SH6010 H
WHERE H.D_E_L_E_T_ = ' '
  AND H.H6_DATAFIN BETWEEN :data_inicio AND :data_fim
  AND EXISTS (
      SELECT 1 FROM SB1010 B
      WHERE B.B1_COD = H.H6_PRODUTO
        AND B.B1_GRUPO = :grupo
        AND B.D_E_L_E_T_ = ' '
  )
"""

# Query 2: Produtos do grupo FSC (SB1010). Devolve todos os matches
# — Python faz o ranking por filial depois.
_SQL_PRODUTOS_GRUPO = """
SELECT TRIM(B1_FILIAL) AS "Filial",
       B1_COD          AS "Codigo",
       RTRIM(B1_DESC)  AS "Descricao",
       B1_GRUPO        AS "Grupo",
       TRIM(B1_UM)     AS "UM",
       R_E_C_N_O_      AS "Recno"
FROM SB1010
WHERE D_E_L_E_T_ = ' '
  AND B1_GRUPO = :grupo
"""

# Query 3: Origens de compra (SD1010) — só pros lotes que aparecem em
# algum movimento do período. EXISTS correlacionado em SH6010.
_SQL_ORIGENS = """
SELECT D.D1_FILIAL   AS "Filial",
       D.D1_LOTECTL  AS "LoteOrigem",
       D.D1_EMISSAO  AS "EmissaoRaw",
       D.D1_DOC      AS "NF",
       D.D1_COD      AS "MateriaPrima",
       D.D1_SERIE    AS "Serie",
       D.D1_FORNECE  AS "Fornecedor",
       D.D1_LOJA     AS "Loja"
FROM SD1010 D
WHERE D.D_E_L_E_T_ = ' '
  AND EXISTS (
      SELECT 1 FROM SH6010 H, SB1010 B
      WHERE H.D_E_L_E_T_ = ' '
        AND B.D_E_L_E_T_ = ' '
        AND B.B1_COD = H.H6_PRODUTO
        AND B.B1_GRUPO = :grupo
        AND H.H6_FILIAL = D.D1_FILIAL
        AND H.H6_XLOTELI = D.D1_LOTECTL
        AND H.H6_DATAFIN BETWEEN :data_inicio AND :data_fim
        AND TRIM(H.H6_XLOTELI) IS NOT NULL
  )
"""

# Query 4: Empenhos (SD4010) agregados por (Filial, OP, Lote) já no Oracle
# (só 1 SUM, barato). Mesmo filtro EXISTS pelos movimentos.
_SQL_EMPENHOS = """
SELECT D.D4_FILIAL  AS "Filial",
       D.D4_OP      AS "OP",
       D.D4_LOTECTL AS "LoteOrigem",
       SUM(D.D4_QTDEORI) AS "QtdEmpenhada"
FROM SD4010 D
WHERE D.D_E_L_E_T_ = ' '
  AND EXISTS (
      SELECT 1 FROM SH6010 H, SB1010 B
      WHERE H.D_E_L_E_T_ = ' '
        AND B.D_E_L_E_T_ = ' '
        AND B.B1_COD = H.H6_PRODUTO
        AND B.B1_GRUPO = :grupo
        AND H.H6_FILIAL = D.D4_FILIAL
        AND H.H6_OP = D.D4_OP
        AND H.H6_XLOTELI = D.D4_LOTECTL
        AND H.H6_DATAFIN BETWEEN :data_inicio AND :data_fim
        AND TRIM(H.H6_XLOTELI) IS NOT NULL
        AND TRIM(H.H6_OP) IS NOT NULL
  )
GROUP BY D.D4_FILIAL, D.D4_OP, D.D4_LOTECTL
"""


# Ordem das colunas no output (mantém nomes do SQL original).
COLUNAS_FINAIS = [
    "FILIAL",
    "DATA_NF_COMPRA",
    "NF_COMPRA",
    "OP",
    "DATA_OP",
    "MATERIA_PRIMA",
    "PRODUTO",
    "DESCRICAO_PRODUTO",
    "GRUPO_PRODUTO",
    "LOTE",
    "QUANTIDADE_PRODUZIDA",
    "QUANTIDADE_EMPENHADA",
    "QUANTIDADE_PERDA",
    "PERDA_PERCENTUAL",
    "QUANTIDADE_POS_PERDA",
    "APROVEITAMENTO_PERCENTUAL",
]


# ============================================================================
# Helpers
# ============================================================================

def _read_sql_com_heartbeat(conn, sql, params, ctx, nome):
    """fetchmany + heartbeat entre batches — mesmo padrão do op_produtivo."""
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
        "[FSC DIAG] %s.execute() voltou em %.1fs (%d colunas)",
        nome, time.monotonic() - t_exec, len(colunas),
    )
    if ctx is not None:
        try:
            ctx.heartbeat()
        except Exception:
            pass

    batches = []
    total = 0
    batch_num = 0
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
                "[FSC DIAG] %s.fetchmany #%d: %d linhas em %.2fs (acum: %d / %.1fs)",
                nome, batch_num, len(lote), dt, total, time.monotonic() - t_fetch,
            )
        if ctx is not None:
            try:
                ctx.heartbeat()
            except Exception:
                pass
    log.warning(
        "[FSC DIAG] %s.fetch total: %d batches / %d linhas / %.1fs",
        nome, batch_num, total, time.monotonic() - t_fetch,
    )

    if batches:
        linhas = [row for lote in batches for row in lote]
        df = pd.DataFrame(linhas, columns=colunas)
    else:
        df = pd.DataFrame(columns=colunas)
    return df


def _concat_unicos(serie) -> str:
    """Concatena valores únicos não-vazios com ', '. Igual CT2010."""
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
    """AAAAMMDD → DD/MM/AAAA. Mantém como estiver se não casar."""
    if v is None:
        return ""
    s = str(v).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


def _fmt_num_br(x, casas: int) -> str:
    """
    Formato número PT-BR (vírgula decimal). Arredonda em `casas` casas pra
    eliminar ruído float (ex: 100.00000000000001 vira "100,00"). Vazio se NaN.

    Força Excel BR a interpretar como número local correto — sem o fix, floats
    tipo "100.0" viram "1.000.000.000.000.000.000.000" porque Excel BR
    interpreta "." como separador de milhares.
    """
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    try:
        return f"{float(x):.{casas}f}".replace(".", ",")
    except (TypeError, ValueError):
        return ""


# ============================================================================
# Função principal
# ============================================================================

def extrair_fsc_producao(
    data_inicio: str, data_fim: str, ctx=None,
) -> pd.DataFrame:
    """
    data_inicio e data_fim em AAAAMMDD. `ctx` opcional pra heartbeat em job.
    """
    def _bater():
        if ctx is not None:
            try:
                ctx.heartbeat()
            except Exception:
                pass

    def _marco(nome, t0, qtd=None):
        dt = time.monotonic() - t0
        if qtd is None:
            log.warning("[FSC DIAG] %s em %.1fs", nome, dt)
        else:
            log.warning("[FSC DIAG] %s em %.1fs (%d linhas)", nome, dt, qtd)

    params_full = {
        "data_inicio": data_inicio,
        "data_fim": data_fim,
        "grupo": GRUPO_FSC,
    }
    params_grupo = {"grupo": GRUPO_FSC}

    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        movimentos = _read_sql_com_heartbeat(conn, _SQL_MOVIMENTOS, params_full, ctx, "sql.movimentos")
        _marco("sql.movimentos", t, len(movimentos))
        _bater()

        if movimentos.empty:
            return pd.DataFrame(columns=COLUNAS_FINAIS)

        t = time.monotonic()
        produtos = _read_sql_com_heartbeat(conn, _SQL_PRODUTOS_GRUPO, params_grupo, ctx, "sql.produtos")
        _marco("sql.produtos", t, len(produtos))
        _bater()

        t = time.monotonic()
        origens = _read_sql_com_heartbeat(conn, _SQL_ORIGENS, params_full, ctx, "sql.origens")
        _marco("sql.origens", t, len(origens))
        _bater()

        t = time.monotonic()
        empenhos = _read_sql_com_heartbeat(conn, _SQL_EMPENHOS, params_full, ctx, "sql.empenhos")
        _marco("sql.empenhos", t, len(empenhos))
        _bater()
    finally:
        conn.close()

    # ============== Normalização de chaves ==============
    # strip() COMPLETO (ambos os lados) em TODAS as chaves usadas em merge,
    # pra evitar que H6_PRODUTO (CHAR com padding) não case com B1_COD
    # (VARCHAR2). Feito uma vez só, antes de qualquer agregação ou merge.
    t = time.monotonic()
    for c in ["Filial", "OP", "Produto", "Lote", "LoteOrigem"]:
        if c in movimentos.columns:
            movimentos[c] = movimentos[c].astype(str).str.strip()
    for c in ["Filial", "Codigo"]:
        if c in produtos.columns:
            produtos[c] = produtos[c].astype(str).str.strip()
    if not origens.empty:
        for c in ["Filial", "LoteOrigem", "MateriaPrima", "NF"]:
            if c in origens.columns:
                origens[c] = origens[c].astype(str).str.strip()
    if not empenhos.empty:
        for c in ["Filial", "OP", "LoteOrigem"]:
            if c in empenhos.columns:
                empenhos[c] = empenhos[c].astype(str).str.strip()
    _marco("normalizar_chaves", t)
    _bater()

    # ============== Ranking de descrição de produto por filial ==============
    t = time.monotonic()
    desc_por_prod = _rankear_produtos(movimentos, produtos)
    _marco("rank_produtos", t, len(desc_por_prod))
    _bater()

    # ============== Agrega origens (concatenação de NFs por lote) ==============
    t = time.monotonic()
    origens_agregadas = _agregar_origens(origens)
    _marco("agregar_origens", t, len(origens_agregadas))
    _bater()

    # ============== Monta output final ==============
    t = time.monotonic()
    df_final = _montar_output(movimentos, desc_por_prod, origens_agregadas, empenhos)
    _marco("montar_output", t, len(df_final))
    _bater()

    return df_final


# ============================================================================
# Ranking de produto (equivalente ao CTE Produtos com DENSE_RANK)
# ============================================================================

def _rankear_produtos(movimentos: pd.DataFrame, produtos: pd.DataFrame) -> pd.DataFrame:
    """
    Pra cada (Filial, Codigo) que aparece nos movimentos, acha a melhor linha
    de SB1010: preferência FILIAL == H6_FILIAL, tiebreak por Recno DESC.
    Devolve DataFrame com Filial, Produto, DESCRICAO_PRODUTO, GRUPO_PRODUTO.
    """
    if produtos.empty:
        log.warning("[FSC DIAG] rank_produtos: SB1010 veio vazio!")
        return pd.DataFrame(columns=["Filial", "Produto", "DESCRICAO_PRODUTO",
                                     "GRUPO_PRODUTO", "UM_PRODUTO"])

    # Chaves usadas nos movimentos — strip COMPLETO (não só rstrip) pra
    # lidar com H6_PRODUTO que pode ter espaços à esquerda e à direita.
    chaves = movimentos[["Filial", "Produto"]].drop_duplicates()
    chaves["Filial_s"] = chaves["Filial"].astype(str).str.strip()
    chaves["Cod_s"] = chaves["Produto"].astype(str).str.strip()

    prod = produtos.copy()
    prod["Filial_s"] = prod["Filial"].fillna("").astype(str).str.strip()
    prod["Cod_s"] = prod["Codigo"].astype(str).str.strip()

    # Diagnóstico: sample de códigos pra comparar formato visual
    log.warning(
        "[FSC DIAG] rank_produtos.input: %d chaves distintas, %d produtos em SB1010",
        len(chaves), len(prod),
    )
    if len(chaves) > 0:
        amostra_mov = chaves["Cod_s"].head(3).tolist()
        log.warning("[FSC DIAG] rank_produtos.amostra_movs: %r", amostra_mov)
    if len(prod) > 0:
        amostra_sb1 = prod["Cod_s"].head(3).tolist()
        log.warning("[FSC DIAG] rank_produtos.amostra_sb1: %r", amostra_sb1)

    # Melhor filial-específica
    prod_fil = prod[prod["Filial_s"] != ""].sort_values("Recno", ascending=False)
    prod_fil = prod_fil.drop_duplicates(subset=["Cod_s", "Filial_s"], keep="first")

    # Melhor genérica
    prod_gen = prod[prod["Filial_s"] == ""].sort_values("Recno", ascending=False)
    prod_gen = prod_gen.drop_duplicates(subset=["Cod_s"], keep="first")

    # Merge filial-específica primeiro
    m1 = chaves.merge(
        prod_fil[["Cod_s", "Filial_s", "Descricao", "Grupo", "UM"]],
        on=["Cod_s", "Filial_s"], how="left",
    )
    # Fallback genérico (Filial em branco)
    m2 = chaves.merge(
        prod_gen[["Cod_s", "Descricao", "Grupo", "UM"]],
        on="Cod_s", how="left", suffixes=("", "_gen"),
    )
    # Fallback terciário: QUALQUER linha do código. Pega a de maior Recno.
    # Cobre o caso do SB1010 compartilhado por empresa (B1_FILIAL="01" por
    # exemplo) quando o movimento é de filial completa ("0101001") — aí nem
    # o match específico nem o genérico casam, mas o código existe.
    prod_qualquer = prod.sort_values("Recno", ascending=False)
    prod_qualquer = prod_qualquer.drop_duplicates(subset=["Cod_s"], keep="first")
    m3 = chaves.merge(
        prod_qualquer[["Cod_s", "Descricao", "Grupo", "UM"]],
        on="Cod_s", how="left", suffixes=("", "_any"),
    )

    out = chaves[["Filial", "Produto"]].copy()
    out["DESCRICAO_PRODUTO"] = m1["Descricao"].values
    mask_null = out["DESCRICAO_PRODUTO"].isna()
    out.loc[mask_null, "DESCRICAO_PRODUTO"] = m2["Descricao"].values[mask_null]
    mask_null = out["DESCRICAO_PRODUTO"].isna()
    out.loc[mask_null, "DESCRICAO_PRODUTO"] = m3["Descricao"].values[mask_null]

    out["GRUPO_PRODUTO"] = m1["Grupo"].values
    mask_null_g = out["GRUPO_PRODUTO"].isna()
    out.loc[mask_null_g, "GRUPO_PRODUTO"] = m2["Grupo"].values[mask_null_g]
    mask_null_g = out["GRUPO_PRODUTO"].isna()
    out.loc[mask_null_g, "GRUPO_PRODUTO"] = m3["Grupo"].values[mask_null_g]

    out["UM_PRODUTO"] = m1["UM"].values
    mask_null_u = out["UM_PRODUTO"].isna()
    out.loc[mask_null_u, "UM_PRODUTO"] = m2["UM"].values[mask_null_u]
    mask_null_u = out["UM_PRODUTO"].isna()
    out.loc[mask_null_u, "UM_PRODUTO"] = m3["UM"].values[mask_null_u]

    # Diagnóstico pós-match
    null_desc = out["DESCRICAO_PRODUTO"].isna().sum()
    null_grp = out["GRUPO_PRODUTO"].isna().sum()
    log.warning(
        "[FSC DIAG] rank_produtos.match: %d/%d sem descricao, %d/%d sem grupo",
        null_desc, len(out), null_grp, len(out),
    )

    return out


# ============================================================================
# Agregação de origens (concatena múltiplas NFs por lote → 1 linha)
# ============================================================================

def _agregar_origens(origens: pd.DataFrame) -> pd.DataFrame:
    """
    Pra cada (Filial, LoteOrigem), concatena as colunas de NF que podem ter
    várias origens. Padrão idêntico ao _consolidar_nfs do CT2010.
    """
    if origens.empty:
        return pd.DataFrame(columns=["Filial", "LoteOrigem",
                                     "DATA_NF_COMPRA", "NF_COMPRA", "MATERIA_PRIMA"])

    df = origens.copy()
    # Formata data antes de concatenar
    df["DataFmt"] = df["EmissaoRaw"].apply(_fmt_data_yyyymmdd)

    grouped = df.groupby(["Filial", "LoteOrigem"], sort=False, as_index=False).agg(
        DATA_NF_COMPRA=("DataFmt", _concat_unicos),
        NF_COMPRA=("NF", _concat_unicos),
        MATERIA_PRIMA=("MateriaPrima", _concat_unicos),
    )
    return grouped


# ============================================================================
# Monta output final
# ============================================================================

def _montar_output(movimentos, desc_por_prod, origens_agregadas, empenhos) -> pd.DataFrame:
    # Chaves já foram normalizadas (strip) em extrair_fsc_producao, antes
    # do rank_produtos e dos merges. NÃO fazer strip aqui de novo pra não
    # divergir (chaves aqui vs chaves no rank têm que ser idênticas).
    df = movimentos.copy()

    # ============== Redistribuir perda pela OP ==============
    # No Protheus (PCP), a perda é apontada em registros separados de SH6010
    # — normalmente com H6_LOTECTL vazio ou com lote "AUTO…" e H6_QTDPROD=0.
    # Pra mostrar a perda certa por lote, somamos TODA a perda da OP e
    # redistribuímos proporcional à produção de cada lote real.
    #
    # Fórmula:
    #   total_perda_OP = Σ H6_QTDPERD (todas as linhas da OP)
    #   total_prod_OP  = Σ H6_QTDPROD (apenas linhas com QtdProd > 0)
    #   perda_linha    = (QtdProd_linha / total_prod_OP) × total_perda_OP
    # Garante: Σ perda_linha == total_perda_OP (não perde nem duplica perda).
    _qprod_bruto = pd.to_numeric(df["QtdProd"], errors="coerce").fillna(0)
    _qperd_bruto = pd.to_numeric(df["QtdPerd"], errors="coerce").fillna(0)

    totais_op = (
        pd.DataFrame({
            "Filial": df["Filial"].values,
            "OP": df["OP"].values,
            "_qprod": _qprod_bruto.values,
            "_qperd": _qperd_bruto.values,
        })
        .groupby(["Filial", "OP"], sort=False, as_index=False)
        .agg(
            total_qprod_op=pd.NamedAgg("_qprod",
                                       lambda s: s[s > 0].sum()),
            total_qperd_op=pd.NamedAgg("_qperd", "sum"),
        )
    )
    df = df.merge(totais_op, on=["Filial", "OP"], how="left")

    # Agora filtra: só mantém linhas com produção real.
    # Linhas "só de perda" (QtdProd=0 e geralmente sem lote ou com lote AUTO)
    # já tiveram sua perda somada em total_qperd_op e viram parte do rateio.
    log.warning(
        "[FSC DIAG] perda_por_op: antes_filtro=%d linhas", len(df),
    )
    mask_producao = pd.to_numeric(df["QtdProd"], errors="coerce").fillna(0) > 0
    df = df[mask_producao].reset_index(drop=True)
    log.warning(
        "[FSC DIAG] perda_por_op: depois_filtro=%d linhas", len(df),
    )

    # Merge descrição do produto
    df = df.merge(desc_por_prod, on=["Filial", "Produto"], how="left")

    # Merge origens (DATA_NF_COMPRA, NF_COMPRA, MATERIA_PRIMA concatenadas)
    if not origens_agregadas.empty:
        df = df.merge(origens_agregadas, on=["Filial", "LoteOrigem"], how="left")
    else:
        df["DATA_NF_COMPRA"] = ""
        df["NF_COMPRA"] = ""
        df["MATERIA_PRIMA"] = ""

    # Merge empenhos
    if not empenhos.empty:
        df = df.merge(
            empenhos.rename(columns={"QtdEmpenhada": "QUANTIDADE_EMPENHADA"}),
            on=["Filial", "OP", "LoteOrigem"], how="left",
        )
    else:
        df["QUANTIDADE_EMPENHADA"] = np.nan

    # Cálculos numéricos
    qprod = pd.to_numeric(df["QtdProd"], errors="coerce")
    # qperd agora é a parte RATEADA da perda total da OP, proporcional à
    # produção de cada lote. Se total_qprod_op for 0 ou NaN, cai pra qperd
    # original da linha (caso degenerado — não deveria acontecer pós-filtro).
    _qperd_linha = pd.to_numeric(df["QtdPerd"], errors="coerce").fillna(0)
    _total_prod_op = pd.to_numeric(df["total_qprod_op"], errors="coerce").fillna(0)
    _total_perd_op = pd.to_numeric(df["total_qperd_op"], errors="coerce").fillna(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        qperd_rateada = np.where(
            _total_prod_op > 0,
            (qprod.fillna(0) / _total_prod_op) * _total_perd_op,
            _qperd_linha,
        )
    qperd = pd.Series(qperd_rateada, index=df.index)
    qemp = pd.to_numeric(df.get("QUANTIDADE_EMPENHADA"), errors="coerce")

    # Conversão TN → KG (×1000) quando UM do produto for "TN". Afeta só os
    # valores numéricos; o output continua sem coluna UM (não existe no SQL
    # original), mas os números já saem em KG.
    um_prod = df.get("UM_PRODUTO")
    if um_prod is None:
        um_prod = pd.Series([""] * len(df), index=df.index)
    um_prod = um_prod.fillna("").astype(str).str.strip().str.upper()
    fator = np.where(um_prod == "TN", 1000.0, 1.0)
    qprod = qprod * fator
    qperd = qperd * fator
    qemp = qemp * fator

    with np.errstate(divide="ignore", invalid="ignore"):
        perda_pct = np.where(qprod > 0, 100.0 * qperd / qprod, np.nan)
        pos_perda = qprod - qperd
        aprov_pct = np.where(qprod > 0, 100.0 * pos_perda / qprod, np.nan)

    # Formatação final (saída)
    # Todos os números saem como strings PT-BR (vírgula decimal) porque
    # Excel brasileiro interpreta mal floats em notação US — "100.0"
    # vira "100.000.000.000.000.000" porque ele trata "." como separador
    # de milhares. Com vírgula explícita, Excel lê como número local.
    df["FILIAL"] = df["Filial"]
    df["OP"] = df["OP"]
    df["DATA_OP"] = df["DataOpRaw"].apply(_fmt_data_yyyymmdd)
    df["PRODUTO"] = df["Produto"]
    df["LOTE"] = df["Lote"].astype(str).str.strip()
    df["QUANTIDADE_PRODUZIDA"] = pd.Series(qprod).apply(lambda x: _fmt_num_br(x, 3))
    df["QUANTIDADE_EMPENHADA"] = pd.Series(qemp).apply(lambda x: _fmt_num_br(x, 3))
    df["QUANTIDADE_PERDA"] = pd.Series(qperd).apply(lambda x: _fmt_num_br(x, 3))
    df["PERDA_PERCENTUAL"] = pd.Series(perda_pct).apply(lambda x: _fmt_num_br(x, 2))
    df["QUANTIDADE_POS_PERDA"] = pd.Series(pos_perda).apply(lambda x: _fmt_num_br(x, 3))
    df["APROVEITAMENTO_PERCENTUAL"] = pd.Series(aprov_pct).apply(lambda x: _fmt_num_br(x, 2))

    # Fallbacks pra colunas que podem não ter vindo dos merges
    for c in ["DATA_NF_COMPRA", "NF_COMPRA", "MATERIA_PRIMA"]:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].fillna("")

    # Garante que DESCRICAO e GRUPO (podem ter vindo None do rank) viram ""
    for c in ["DESCRICAO_PRODUTO", "GRUPO_PRODUTO"]:
        if c in df.columns:
            df[c] = df[c].fillna("").astype(str).str.rstrip()
        else:
            df[c] = ""

    # Seleciona colunas finais na ordem certa
    df_out = df[COLUNAS_FINAIS].reset_index(drop=True)
    return df_out
