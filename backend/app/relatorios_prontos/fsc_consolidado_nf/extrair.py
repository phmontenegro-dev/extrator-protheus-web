"""
Consolidado FSC — Rastreio por NF.

Pra cada linha de SD2 (venda FSC) do período, rastreia a cadeia:
    SD2.LOTE  ──→  SH6.LOTE_APONTADO  (produção)
                       └→ SH6.LOTE_LIDO  ──→  SD1.LOTE  (entrada de MP)

E classifica cada linha em 1 de 6 situações, segundo a regra do Pedro:

    1. Venda → OP → NF de compra   (rastreio completo, com fornecedor)
    2. Ligada à compra sem apontamento
       (não tem produção; o próprio LOTE da NF bate direto com SD1)
    3. Origem em entrada sem NF do fabricante
       (tem OP, tem lote lido, tem entrada em SD1 mas sem fornecedor)
    4. Produção sem ligação completa com a compra
       (tem OP mas o lote lido não aparece em SD1, ou OP sem lote lido)
    5. Lote sem registro de produção nem de entrada
       (lote preenchido, mas não acha em SH6 nem em SD1)
    6. NF sem lote

Fontes de dados:
    - Vendas (base, só Protheus):  sd2_vendas_fsc do período.
    - SH6 (Protheus + EXPRESSO):   filtrado pelos lotes vendidos (apontado).
    - SD1 (Protheus + EXPRESSO):   filtrado por união (lotes vendidos +
                                   lotes lidos achados em SH6).

Período filtra SÓ a base de vendas (decisão do Pedro). SH6 e SD1 são
abertos: precisamos bater o lote mesmo quando ele foi produzido/comprado
muito antes.

Saída: 1 linha por venda. Múltiplas OPs/lotes lidos/fornecedores viram
celulas concatenadas por ", ".
"""
from __future__ import annotations

import logging
import time
from typing import Iterable

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    read_sql_com_heartbeat, fmt_data_protheus, bater_heartbeat,
    carregar_op_lote, carregar_entradas, concat_unicos,
    to_str_sem_decimal, coluna_sem_decimal, ts_para_yyyymmdd,
)
from app.relatorios_prontos.sd2_vendas_fsc.extrair import extrair_sd2_vendas_fsc

log = logging.getLogger(__name__)


# Oracle aguenta até 1000 valores por cláusula IN — divido a lista pra garantir.
_CHUNK_IN = 900


# ============================================================================
# Queries SQL: SH6 e SD1 filtrados por lista de lotes
# ============================================================================

_SQL_SH6_POR_LOTE = """
SELECT
    RTRIM(H6.H6_FILIAL) AS "FILIAL",
    RTRIM(H6.H6_OP) AS "OP",
    RTRIM(H6.H6_PRODUTO) AS "CODIGO_PRODUTO",
    TRIM(H6.H6_LOTECTL) AS "LOTE_APONTADO",
    TRIM(H6.H6_XLOTELI) AS "LOTE_LIDO",
    H6.H6_QTDPROD AS "QUANTIDADE",
    H6.H6_DTAPONT AS "DATA_APONT_RAW"
FROM SH6010 H6
WHERE H6.D_E_L_E_T_ = ' '
  AND H6.H6_FILIAL IN ('0101001','0101002')
  AND TRIM(H6.H6_LOTECTL) IN ({placeholders})
"""

_SQL_SD1_POR_LOTE = """
SELECT
    RTRIM(SD1.D1_FILIAL) AS "FILIAL",
    SD1.D1_DOC AS "NUMERO_NF",
    SD1.D1_SERIE AS "SERIE",
    RTRIM(SD1.D1_COD) AS "CODIGO_PRODUTO",
    TRIM(SD1.D1_LOTECTL) AS "LOTE",
    SD1.D1_FORNECE AS "COD_FORNECEDOR",
    SA2.A2_NOME AS "FORNECEDOR",
    SD1.D1_EMISSAO AS "DATA_EMISSAO_RAW"
FROM SD1010 SD1
LEFT JOIN SA2010 SA2
    ON SA2.A2_COD = SD1.D1_FORNECE
   AND SA2.A2_LOJA = SD1.D1_LOJA
   AND SA2.D_E_L_E_T_ = ' '
WHERE SD1.D_E_L_E_T_ = ' '
  AND SD1.D1_FILIAL IN ('0101001','0101002','0101006')
  AND SD1.D1_TES <> '116'
  AND TRIM(SD1.D1_LOTECTL) IN ({placeholders})
"""


def _chunks(lista: list, n: int) -> Iterable[list]:
    for i in range(0, len(lista), n):
        yield lista[i:i+n]


def _buscar_oracle_por_lotes(conn, sql_template: str, lotes: list[str],
                             ctx, nome: str, tag: str) -> pd.DataFrame:
    """
    Executa o SQL em chunks de 900 lotes por IN. Retorna um DataFrame
    concatenado de todos os chunks.
    """
    if not lotes:
        return pd.DataFrame()

    partes = []
    for i, chunk in enumerate(_chunks(lotes, _CHUNK_IN), 1):
        placeholders = ",".join(f":l{j}" for j in range(len(chunk)))
        params = {f"l{j}": v for j, v in enumerate(chunk)}
        sql = sql_template.format(placeholders=placeholders)
        df = read_sql_com_heartbeat(conn, sql, params, ctx,
                                    nome=f"{nome}.chunk{i}", tag=tag)
        partes.append(df)
        bater_heartbeat(ctx)

    if not partes:
        return pd.DataFrame()
    return pd.concat(partes, ignore_index=True)


# ============================================================================
# Carga do SH6 (Protheus + EXPRESSO) filtrado pelos lotes vendidos
# ============================================================================

def _carregar_sh6(lotes_vendidos: set[str], ctx) -> pd.DataFrame:
    """
    Devolve as linhas de SH6 (Protheus) + op_lote.xlsx (EXPRESSO) cujo
    LOTE_APONTADO está em `lotes_vendidos`.

    Colunas finais: FILIAL, OP, CODIGO_PRODUTO, LOTE_APONTADO, LOTE_LIDO,
    QUANTIDADE, DATA_APONTAMENTO (DD/MM/AAAA).
    """
    lotes_list = sorted(lotes_vendidos)

    # --- Protheus ---
    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        sh6_p = _buscar_oracle_por_lotes(conn, _SQL_SH6_POR_LOTE, lotes_list,
                                         ctx, "sh6", "FSCCF")
        log.warning("[FSCCF DIAG] sh6 protheus: %d linhas em %.1fs",
                    len(sh6_p), time.monotonic() - t)
    finally:
        conn.close()

    if not sh6_p.empty:
        sh6_p["SISTEMA"] = "PROTHEUS"
        sh6_p["DATA_APONTAMENTO"] = sh6_p["DATA_APONT_RAW"].apply(fmt_data_protheus)
        for c in ["FILIAL", "OP", "LOTE_APONTADO", "LOTE_LIDO", "CODIGO_PRODUTO"]:
            sh6_p[c] = sh6_p[c].fillna("").astype(str).str.strip()
    else:
        sh6_p = pd.DataFrame(columns=["FILIAL", "OP", "CODIGO_PRODUTO",
                                      "LOTE_APONTADO", "LOTE_LIDO",
                                      "QUANTIDADE", "DATA_APONTAMENTO", "SISTEMA"])

    # --- EXPRESSO ---
    exp = carregar_op_lote()
    if not exp.empty:
        lote_saida_exp = exp["Lote Saída"].fillna("").astype(str).str.strip()
        mask = lote_saida_exp.isin(lotes_vendidos)
        exp = exp[mask].copy()
        log.warning("[FSCCF DIAG] sh6 expresso: %d linhas (de %d)", len(exp), len(carregar_op_lote()))
    if not exp.empty:
        sh6_e = pd.DataFrame()
        sh6_e["FILIAL"] = exp["Filial"].astype(str).str.strip().values
        sh6_e["OP"] = coluna_sem_decimal(exp["O.P."])
        sh6_e["CODIGO_PRODUTO"] = coluna_sem_decimal(exp["Produto"])
        sh6_e["LOTE_APONTADO"] = coluna_sem_decimal(exp["Lote Saída"])
        sh6_e["LOTE_LIDO"] = coluna_sem_decimal(exp["Lote Entrada"])
        sh6_e["QUANTIDADE"] = pd.to_numeric(exp["Qtde"], errors="coerce").values
        sh6_e["DATA_APONTAMENTO"] = exp["Encerramento"].apply(ts_para_yyyymmdd).values
        sh6_e["SISTEMA"] = "EXPRESSO"
    else:
        sh6_e = pd.DataFrame(columns=sh6_p.columns)

    sh6 = pd.concat([sh6_p[["FILIAL", "OP", "CODIGO_PRODUTO", "LOTE_APONTADO",
                            "LOTE_LIDO", "QUANTIDADE", "DATA_APONTAMENTO", "SISTEMA"]],
                     sh6_e], ignore_index=True)
    return sh6


# ============================================================================
# Carga do SD1 (Protheus + EXPRESSO) filtrado pelos lotes queridos
# ============================================================================

def _carregar_sd1(lotes_queridos: set[str], ctx) -> pd.DataFrame:
    """
    Devolve linhas de SD1 (Protheus) + Entradas_EXPRESSO cujo LOTE está
    em `lotes_queridos`.

    Colunas: FILIAL, NUMERO_NF, SERIE, CODIGO_PRODUTO, LOTE,
    COD_FORNECEDOR, FORNECEDOR, DATA_EMISSAO (DD/MM/AAAA).
    """
    lotes_list = sorted(lotes_queridos)

    # --- Protheus ---
    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        sd1_p = _buscar_oracle_por_lotes(conn, _SQL_SD1_POR_LOTE, lotes_list,
                                         ctx, "sd1", "FSCCF")
        log.warning("[FSCCF DIAG] sd1 protheus: %d linhas em %.1fs",
                    len(sd1_p), time.monotonic() - t)
    finally:
        conn.close()

    if not sd1_p.empty:
        sd1_p["DATA_EMISSAO"] = sd1_p["DATA_EMISSAO_RAW"].apply(fmt_data_protheus)
        for c in ["FILIAL", "LOTE", "CODIGO_PRODUTO", "FORNECEDOR",
                  "NUMERO_NF", "SERIE", "COD_FORNECEDOR"]:
            if c in sd1_p.columns:
                sd1_p[c] = sd1_p[c].fillna("").astype(str).str.strip()
    else:
        sd1_p = pd.DataFrame(columns=["FILIAL", "NUMERO_NF", "SERIE",
                                      "CODIGO_PRODUTO", "LOTE",
                                      "COD_FORNECEDOR", "FORNECEDOR",
                                      "DATA_EMISSAO"])

    # --- EXPRESSO ---
    exp = carregar_entradas()
    if not exp.empty:
        lote_exp = exp["Lote"].fillna("").astype(str).str.strip()
        mask = lote_exp.isin(lotes_queridos)
        exp = exp[mask].copy()
        log.warning("[FSCCF DIAG] sd1 expresso: %d linhas", len(exp))
    if not exp.empty:
        # NF/Serie no EXPRESSO vem "86340/1" → separa
        def _sep(valor):
            s = str(valor).strip() if valor is not None else ""
            if not s or s.lower() in ("nan", "none"):
                return "", ""
            if "/" in s:
                a, b = s.split("/", 1)
                return to_str_sem_decimal(a), to_str_sem_decimal(b)
            return to_str_sem_decimal(s), ""
        nf_ser = exp["N. Fiscal/Série"].apply(_sep)
        nfs = nf_ser.apply(lambda t: t[0]).values
        sers = nf_ser.apply(lambda t: t[1]).values

        sd1_e = pd.DataFrame()
        sd1_e["FILIAL"] = exp["Filial"].astype(str).str.strip().values
        sd1_e["NUMERO_NF"] = nfs
        sd1_e["SERIE"] = sers
        sd1_e["CODIGO_PRODUTO"] = coluna_sem_decimal(exp["Produto"])
        sd1_e["LOTE"] = coluna_sem_decimal(exp["Lote"])
        sd1_e["COD_FORNECEDOR"] = coluna_sem_decimal(exp["Fabric."])
        sd1_e["FORNECEDOR"] = exp["Descrição do Fabricante"].fillna("").astype(str).str.strip().values
        sd1_e["DATA_EMISSAO"] = exp["Data"].apply(ts_para_yyyymmdd).values
    else:
        sd1_e = pd.DataFrame(columns=sd1_p.columns)

    sd1 = pd.concat([sd1_p[["FILIAL", "NUMERO_NF", "SERIE", "CODIGO_PRODUTO",
                            "LOTE", "COD_FORNECEDOR", "FORNECEDOR",
                            "DATA_EMISSAO"]],
                     sd1_e], ignore_index=True)
    return sd1


# ============================================================================
# Classificação (6 situações) e montagem do rastreio
# ============================================================================

# Textos oficiais das 6 situações, como o Pedro passou na imagem.
SITUACOES = {
    1: "1. Venda → OP → NF de compra",
    2: "2. Ligada à compra sem apontamento",
    3: "3. Origem em entrada sem NF do fabricante",
    4: "4. Produção sem ligação completa com a compra",
    5: "5. Lote sem registro de produção nem de entrada",
    6: "6. NF sem lote",
}


# Colunas do CSV final (reproduz o Conf_FSC.xlsx / Rastreio por NF).
COLUNAS_FINAIS = [
    "NF", "Item", "Emissão", "Cliente", "Produto", "Descrição",
    "Un", "Quantidade", "Peso (t)", "Lote na NF",
    "Cód. situação", "Situação", "Método de ligação",
    "OPs", "Data produção", "Lote de origem", "Tipo de origem",
    "NF de entrada", "Fornecedor", "Data entrada",
    "Ponto de quebra", "Alertas",
]


def _agregar_sh6_por_lote_vendido(sh6: pd.DataFrame) -> pd.DataFrame:
    """
    Agrega SH6 por LOTE_APONTADO: múltiplas OPs/lotes lidos/datas viram
    valores concatenados numa única linha.
    """
    if sh6.empty:
        return pd.DataFrame(columns=["LOTE_APONTADO", "OPs", "LOTES_LIDOS",
                                     "DATA_PRODUCAO"])

    g = sh6.groupby("LOTE_APONTADO", sort=False, as_index=False).agg(
        OPs=("OP", concat_unicos),
        LOTES_LIDOS=("LOTE_LIDO", concat_unicos),
        DATA_PRODUCAO=("DATA_APONTAMENTO", concat_unicos),
    )
    return g


def _agregar_sd1_por_lote(sd1: pd.DataFrame) -> pd.DataFrame:
    """
    Agrega SD1 por LOTE: concatena NFs, fornecedores e datas.
    """
    if sd1.empty:
        return pd.DataFrame(columns=["LOTE", "NFS_ENTRADA", "FORNECEDORES",
                                     "DATAS_ENTRADA", "TEM_FORNECEDOR"])

    g = sd1.groupby("LOTE", sort=False, as_index=False).agg(
        NFS_ENTRADA=("NUMERO_NF", concat_unicos),
        FORNECEDORES=("FORNECEDOR", concat_unicos),
        DATAS_ENTRADA=("DATA_EMISSAO", concat_unicos),
    )
    # Flag: ao menos UM fornecedor preenchido em qualquer linha do lote.
    tem_forn = sd1.copy()
    tem_forn["_tem"] = (
        tem_forn["FORNECEDOR"].fillna("").astype(str).str.strip() != ""
    )
    tf = tem_forn.groupby("LOTE", sort=False, as_index=False)["_tem"].any()
    tf = tf.rename(columns={"_tem": "TEM_FORNECEDOR"})
    g = g.merge(tf, on="LOTE", how="left")
    return g


def _s(valor) -> str:
    """Normaliza pra string: NaN/None/'nan' viram '', demais vira str strip."""
    if valor is None:
        return ""
    if isinstance(valor, float) and pd.isna(valor):
        return ""
    s = str(valor).strip()
    if s.lower() in ("nan", "none"):
        return ""
    return s


def _classificar(row) -> tuple[int, str]:
    """
    Aplica a árvore de decisão das 6 situações a uma linha de venda já
    enriquecida com SH6 e SD1.
    """
    lote = _s(row.get("Lote na NF"))
    if not lote:
        return 6, SITUACOES[6]

    tem_op = bool(_s(row.get("OPs")))
    tem_lote_lido = bool(_s(row.get("Lote de origem")))

    # Entrada do lote lido (via SH6) em SD1
    tem_sd1_por_lote_lido = bool(_s(row.get("_NFS_LOTE_LIDO")))
    tem_forn_lote_lido = bool(row.get("_TEM_FORN_LOTE_LIDO"))

    # Entrada direta pelo próprio lote da NF
    tem_sd1_direto = bool(_s(row.get("_NFS_LOTE_DIRETO")))

    if tem_op:
        if tem_lote_lido and tem_sd1_por_lote_lido:
            if tem_forn_lote_lido:
                return 1, SITUACOES[1]
            return 3, SITUACOES[3]
        # tem OP mas não conseguiu linkar com compra
        return 4, SITUACOES[4]
    # sem OP
    if tem_sd1_direto:
        return 2, SITUACOES[2]
    return 5, SITUACOES[5]


def _metodo_ligacao(row) -> str:
    """Define o método usado pra achar a origem."""
    cod = row["Cód. situação"]
    if cod == 6:
        return ""
    if cod == 2:
        return "Lote apontado"   # bate direto em SD1 pelo lote da NF
    if cod == 5:
        return "Sem ligação"
    # 1, 3, 4: foi via SH6 → lote lido
    return "Lote lido"


def _tipo_origem(row) -> str:
    """Rotula a origem com base na situação + presença de fornecedor."""
    cod = row["Cód. situação"]
    if cod == 6:
        return ""
    if cod == 5:
        return "Sem origem"
    if cod == 4:
        return "Produção parcial"
    if cod == 3:
        return "Sem fornecedor"
    # 1 ou 2 → tem fornecedor
    return "Fornecedor"


def _ponto_de_quebra(row) -> str:
    """Resume em texto o que impede o rastreio completo."""
    cod = row["Cód. situação"]
    if cod == 1:
        return ""   # rastreio feliz
    base = SITUACOES[cod].split(". ", 1)[-1]
    tipo = _s(row.get("Tipo de origem"))
    if tipo and tipo != "Fornecedor":
        return f"{base} ({tipo})"
    return base


# ============================================================================
# Função principal
# ============================================================================

def extrair_fsc_consolidado_nf(data_inicio: str, data_fim: str, ctx=None) -> pd.DataFrame:
    """
    data_inicio e data_fim em AAAAMMDD. Filtra SÓ a base de vendas (SD2).
    SH6 e SD1 são abertos — buscamos pelos lotes.
    """
    t0 = time.monotonic()

    # 1) Base de vendas FSC do período
    vendas = extrair_sd2_vendas_fsc(data_inicio, data_fim, ctx)
    log.warning("[FSCCF DIAG] vendas base: %d linhas em %.1fs",
                len(vendas), time.monotonic() - t0)
    bater_heartbeat(ctx)

    if vendas.empty:
        return pd.DataFrame(columns=COLUNAS_FINAIS)

    # Normaliza o LOTE da venda pra chave de JOIN
    vendas = vendas.copy()
    vendas["LOTE"] = vendas["LOTE"].fillna("").astype(str).str.strip()

    lotes_vendidos: set[str] = {
        l for l in vendas["LOTE"].tolist() if l and l.lower() != "nan"
    }
    log.warning("[FSCCF DIAG] lotes únicos vendidos: %d", len(lotes_vendidos))

    # 2) SH6 (Protheus + EXPRESSO) por LOTE_APONTADO ∈ lotes_vendidos
    t = time.monotonic()
    sh6 = _carregar_sh6(lotes_vendidos, ctx)
    log.warning("[FSCCF DIAG] sh6 total: %d linhas em %.1fs",
                len(sh6), time.monotonic() - t)
    bater_heartbeat(ctx)

    # Lotes lidos achados na SH6 (matéria-prima dos vendidos)
    lotes_lidos: set[str] = set()
    if not sh6.empty:
        ll = sh6["LOTE_LIDO"].fillna("").astype(str).str.strip()
        lotes_lidos = {l for l in ll.tolist() if l and l.lower() != "nan"}
    log.warning("[FSCCF DIAG] lotes lidos únicos: %d", len(lotes_lidos))

    # 3) SD1 (Protheus + EXPRESSO) por LOTE ∈ (lotes_vendidos ∪ lotes_lidos)
    #    Union pra uma varredura só — depois distinguimos na classificação.
    t = time.monotonic()
    sd1 = _carregar_sd1(lotes_vendidos | lotes_lidos, ctx)
    log.warning("[FSCCF DIAG] sd1 total: %d linhas em %.1fs",
                len(sd1), time.monotonic() - t)
    bater_heartbeat(ctx)

    # 4) Agrega SH6 por LOTE_APONTADO
    t = time.monotonic()
    sh6_agg = _agregar_sh6_por_lote_vendido(sh6)
    # Agrega SD1 por LOTE (único)
    sd1_agg = _agregar_sd1_por_lote(sd1)

    # Dois vistas de SD1: uma pra "lote da NF" (direto), outra pra "lote lido"
    sd1_direto = sd1_agg.rename(columns={
        "LOTE": "LOTE_NF",
        "NFS_ENTRADA": "_NFS_LOTE_DIRETO",
        "FORNECEDORES": "_FORN_LOTE_DIRETO",
        "DATAS_ENTRADA": "_DATAS_LOTE_DIRETO",
        "TEM_FORNECEDOR": "_TEM_FORN_LOTE_DIRETO",
    })
    sd1_via_lido = sd1_agg.rename(columns={
        "LOTE": "LOTE_LIDO_KEY",
        "NFS_ENTRADA": "_NFS_LOTE_LIDO",
        "FORNECEDORES": "_FORN_LOTE_LIDO",
        "DATAS_ENTRADA": "_DATAS_LOTE_LIDO",
        "TEM_FORNECEDOR": "_TEM_FORN_LOTE_LIDO",
    })

    # 5) Merge: vendas ← sh6_agg (por LOTE da NF = LOTE_APONTADO)
    df = vendas.merge(sh6_agg, left_on="LOTE", right_on="LOTE_APONTADO", how="left")
    df.drop(columns=["LOTE_APONTADO"], inplace=True)

    # Merge SD1 direto (pelo lote da NF)
    df = df.merge(sd1_direto, left_on="LOTE", right_on="LOTE_NF", how="left")
    df.drop(columns=["LOTE_NF"], inplace=True)

    # Merge SD1 via lote lido: pega o PRIMEIRO lote lido da lista
    # concatenada (a situação 3 não exige todos; o "ao menos um sem
    # fornecedor" já seria derivado da flag TEM_FORNECEDOR do PRIMEIRO
    # match encontrado — cobertura simples e previsível).
    def _primeiro(valor):
        # LEFT JOIN sem match devolve NaN (float) — precisa tolerar isso,
        # NaN é truthy em Python então `(valor or "")` não resolve.
        if valor is None:
            return ""
        if isinstance(valor, float) and pd.isna(valor):
            return ""
        s = str(valor).strip()
        if not s or s.lower() in ("nan", "none"):
            return ""
        return s.split(",")[0].strip()
    df["_PRIM_LOTE_LIDO"] = df["LOTES_LIDOS"].apply(_primeiro)
    df = df.merge(sd1_via_lido, left_on="_PRIM_LOTE_LIDO",
                  right_on="LOTE_LIDO_KEY", how="left")
    df.drop(columns=["LOTE_LIDO_KEY"], inplace=True)

    log.warning("[FSCCF DIAG] merges em %.1fs", time.monotonic() - t)
    bater_heartbeat(ctx)

    # 6) Monta colunas finais
    out = pd.DataFrame()
    out["NF"] = df["NUMERO_NF"].fillna("").astype(str)
    out["Item"] = df["ITEM_NF_VENDA"].fillna("").astype(str)
    out["Emissão"] = df["DATA_EMISSAO"].fillna("").astype(str)
    out["Cliente"] = df["CLIENTE"].fillna("").astype(str)
    out["Produto"] = df["CODIGO_PRODUTO"].fillna("").astype(str)
    out["Descrição"] = df["DESCRICAO_PRODUTO"].fillna("").astype(str)
    out["Un"] = df["UNIDADE_MEDIDA"].fillna("").astype(str)
    out["Quantidade"] = df["QUANTIDADE"].fillna("").astype(str)
    # Peso (t) = QUANTIDADE_KG / 1000, formato BR
    qkg = (df["QUANTIDADE_KG"].fillna("").astype(str)
           .str.replace(",", ".", regex=False))
    qkg_num = pd.to_numeric(qkg, errors="coerce")
    peso_t = qkg_num / 1000.0
    out["Peso (t)"] = peso_t.apply(
        lambda x: "" if pd.isna(x) else f"{x:.3f}".replace(".", ",")
    )
    out["Lote na NF"] = df["LOTE"].fillna("").astype(str)

    # Colunas do rastreio
    out["OPs"] = df["OPs"].fillna("")
    out["Data produção"] = df["DATA_PRODUCAO"].fillna("")
    out["Lote de origem"] = df["LOTES_LIDOS"].fillna("")
    out["NF de entrada"] = df["_NFS_LOTE_LIDO"].fillna("")
    out["Fornecedor"] = df["_FORN_LOTE_LIDO"].fillna("")
    out["Data entrada"] = df["_DATAS_LOTE_LIDO"].fillna("")

    # Classificação depende dos campos finais já alinhados — passamos tanto
    # as colunas visíveis (OPs, Lote de origem) quanto as auxiliares
    # (_NFS_LOTE_LIDO, _TEM_FORN_LOTE_LIDO, _NFS_LOTE_DIRETO).
    aux = pd.DataFrame({
        "Lote na NF": out["Lote na NF"],
        "OPs": out["OPs"],
        "Lote de origem": out["Lote de origem"],
        "_NFS_LOTE_LIDO": out["NF de entrada"],
        "_TEM_FORN_LOTE_LIDO": df["_TEM_FORN_LOTE_LIDO"].fillna(False),
        "_NFS_LOTE_DIRETO": df["_NFS_LOTE_DIRETO"].fillna(""),
    })
    cods_situs = aux.apply(_classificar, axis=1, result_type="expand")
    out["Cód. situação"] = cods_situs[0].astype(int)
    out["Situação"] = cods_situs[1]
    out["Método de ligação"] = out.apply(_metodo_ligacao, axis=1)
    out["Tipo de origem"] = out.apply(_tipo_origem, axis=1)
    out["Ponto de quebra"] = out.apply(_ponto_de_quebra, axis=1)
    out["Alertas"] = ""

    # Pra situação 2 (compra direta sem apontamento), as colunas "NF de
    # entrada / Fornecedor / Data entrada" não vêm do lote lido — vêm do
    # LOTE direto na SD1. Preenche nesse caso.
    mask_s2 = out["Cód. situação"] == 2
    if mask_s2.any():
        out.loc[mask_s2, "NF de entrada"] = df.loc[mask_s2, "_NFS_LOTE_DIRETO"].fillna("")
        out.loc[mask_s2, "Fornecedor"] = df.loc[mask_s2, "_FORN_LOTE_DIRETO"].fillna("")
        out.loc[mask_s2, "Data entrada"] = df.loc[mask_s2, "_DATAS_LOTE_DIRETO"].fillna("")

    log.warning("[FSCCF DIAG] total em %.1fs — %d linhas finais",
                time.monotonic() - t0, len(out))

    return out[COLUNAS_FINAIS].reset_index(drop=True)
