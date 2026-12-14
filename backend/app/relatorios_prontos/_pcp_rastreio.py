"""
Rastreio de lote PCP (SD3-based) — core compartilhado pelos 4 relatórios:
  pcp_rastreio_mp, pcp_rastreio_pi, pcp_rastreio_pa, pcp_rastreio_consolidado

Objetivo
--------
Pra cada lote do SB8 (filial 0101001) do tipo MP/PI/PA, mostrar:
  - Origem:
      * Se MP: NF de entrada (SD1) + fornecedor
      * Se PI/PA: OP que produziu (SD3 CF='PR0') + MPs consumidas na mesma OP
                 (SD3 CF IN ('RE1','RE2','RE9'))
  - Destino:
      * Se MP ou PI: OPs onde foi consumido + lotes produzidos a partir dele
      * Se PA: NF de venda (SD2) + cliente
  - Cadeia:
      * CAMINHO RASTREIO (string legível)
      * PROFUNDIDADE
      * LOTES DESCENDENTES (todos os PIs/PAs resultantes, recursivamente até PA)
      * NFS DE VENDA DESCENDENTES + CLIENTES DESCENDENTES

Estratégia de performance
-------------------------
  - Oracle só traz dados crus em 5 queries simples/indexadas
  - Pandas vetorizado faz TODOS os joins, BFS da cadeia e agregações
  - Lookups O(1) via dicts
  - Expansão BFS iterativa (sem recursão Python)
  - Heartbeat entre cada fase pro watchdog
"""
from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from app.oracle import get_oracle_connection
from app.relatorios_prontos._helpers import (
    bater_heartbeat, concat_unicos, fmt_data_protheus, read_sql_com_heartbeat,
)

log = logging.getLogger(__name__)


# ============================================================================
# Config
# ============================================================================

FILIAL = "0101001"

CFS_PRODUCAO = ("PR0",)
CFS_CONSUMO = ("RE1", "RE2", "RE9")
UM_RELEVANTES = ("TN", "FL", "KG")
TIPOS_VALIDOS = ("MP", "PI", "PA")

PROFUNDIDADE_MAX = 10          # anti-loop
CONCAT_LIMITE = 20             # itens máx por célula (concatenada)

MAPEAMENTO_TIPO_CONSUMO = {
    "RE1": "DIRETO",
    "RE2": "INDIRETO",
    "RE9": "SEM CUSTO",
}


# ============================================================================
# Queries SQL — simples, indexadas, uma por tabela/propósito
# ============================================================================

# SB8 + SB1 + SBF: base de lotes com dimensões/gramaturas e endereço.
# Filtro de tipo é parametrizado (:tipo1, :tipo2, ... até 3).
_SQL_SB8_BASE = """
SELECT
    B8.B8_FILIAL AS "FILIAL",
    B8.B8_PRODUTO AS "COD_PRODUTO",
    RTRIM(B1.B1_TIPO) AS "TIPO_PRODUTO",
    RTRIM(B1.B1_DESC) AS "DESC_PRODUTO",
    B1.B1_UM AS "UNIDADE_MEDIDA",
    B8.B8_LOTECTL AS "LOTE",
    B8.B8_LOCAL AS "ARMAZEM",
    BF.BF_LOCALIZ AS "ENDERECO",
    B8.B8_SALDO AS "SALDO_LOTE",
    B8.B8_EMPENHO AS "QNTD_EMPENHADA",
    B8.B8_QTDORI AS "QNTD_ORIGINAL",
    B1.B1_XLARG AS "LARGURA_FINAL",
    B1.B1_XCOMP AS "COMPRIMENTO",
    NVL(B1.B1_XGRAM1, 0) + NVL(B1.B1_XGRAM2, 0) + NVL(B1.B1_XGRAM3, 0) AS "GRAMATURA_FINAL",
    B1.B1_XGRAM1 AS "GRAM_PE1",
    B1.B1_XGRAM2 AS "GRAM_PE2",
    B1.B1_XGRAM3 AS "GRAM_PE3",
    CASE B1.B1_UM WHEN 'FL' THEN 'FOLHA' ELSE 'BOBINA' END AS "FOLHA_BOBINA"
FROM SB8010 B8
INNER JOIN SB1010 B1
    ON B1.B1_COD = B8.B8_PRODUTO
   AND B1.D_E_L_E_T_ = ' '
LEFT JOIN SBF010 BF
    ON BF.BF_FILIAL = B8.B8_FILIAL
   AND BF.BF_PRODUTO = B8.B8_PRODUTO
   AND BF.BF_LOCAL = B8.B8_LOCAL
   AND BF.BF_LOTECTL = B8.B8_LOTECTL
   AND BF.D_E_L_E_T_ = ' '
WHERE B8.D_E_L_E_T_ = ' '
  AND B8.B8_FILIAL = :filial
  AND RTRIM(B1.B1_TIPO) IN ({tipos_in})
  AND NVL(LTRIM(B1.B1_DESC), 'X') NOT LIKE 'POLIETILENO%'
  AND TRIM(B8.B8_LOTECTL) NOT LIKE 'AUTO%'
  AND TRIM(B8.B8_LOCAL) <> 'BL'
"""


# SD3 do período: produção + consumos (CFs relevantes, UMs relevantes).
# Vai pra memória inteira e Python faz a dança.
_SQL_SD3 = """
SELECT
    D3.D3_FILIAL AS "FILIAL",
    D3.D3_OP AS "OP",
    D3.D3_COD AS "COD_PRODUTO",
    D3.D3_LOTECTL AS "LOTE",
    D3.D3_CF AS "CF",
    D3.D3_TM AS "TM",
    D3.D3_UM AS "UM",
    D3.D3_QUANT AS "QUANTIDADE",
    D3.D3_EMISSAO AS "DATA_EMISSAO"
FROM SD3010 D3
WHERE D3.D_E_L_E_T_ = ' '
  AND D3.D3_FILIAL = :filial
  AND D3.D3_OP <> ' '
  AND D3.D3_CF IN ('PR0', 'RE1', 'RE2', 'RE9')
  AND D3.D3_UM IN ('TN', 'FL', 'KG')
  AND TRIM(D3.D3_LOTECTL) NOT LIKE 'AUTO%'
  AND D3.D3_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


# SD1: NF entrada por lote (fornecedor + data + qtde recebida).
_SQL_SD1 = """
SELECT
    D1.D1_FILIAL AS "FILIAL",
    D1.D1_COD AS "COD_PRODUTO",
    D1.D1_LOTECTL AS "LOTE",
    D1.D1_DOC AS "NF_ENTRADA",
    D1.D1_SERIE AS "SERIE_ENTRADA",
    D1.D1_ITEM AS "ITEM_NF_ENTRADA",
    D1.D1_FORNECE AS "FORNECEDOR_COD",
    A2.A2_NOME AS "FORNECEDOR_NOME",
    D1.D1_PEDIDO AS "PEDIDO_COMPRA",
    D1.D1_TIPO AS "TIPO_ENTRADA",
    D1.D1_QUANT AS "QNTD_RECEBIDA",
    D1.D1_EMISSAO AS "DATA_EMISSAO_ENTRADA"
FROM SD1010 D1
LEFT JOIN SA2010 A2
    ON A2.A2_COD = D1.D1_FORNECE
   AND A2.D_E_L_E_T_ = ' '
WHERE D1.D_E_L_E_T_ = ' '
  AND D1.D1_FILIAL = :filial
  AND D1.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


# SD2: NF saída por lote (cliente + data + qtde faturada + valor).
_SQL_SD2 = """
SELECT
    D2.D2_FILIAL AS "FILIAL",
    D2.D2_COD AS "COD_PRODUTO",
    D2.D2_LOTECTL AS "LOTE",
    D2.D2_DOC AS "NF_SAIDA",
    D2.D2_SERIE AS "SERIE_SAIDA",
    D2.D2_ITEM AS "ITEM_NF_SAIDA",
    D2.D2_PEDIDO AS "PEDIDO_VENDA",
    D2.D2_ITEMPV AS "ITEM_PEDIDO_VENDA",
    D2.D2_CLIENTE AS "CLIENTE_COD",
    RTRIM(A1.A1_NOME) AS "CLIENTE_NOME",
    D2.D2_LOJA AS "CLIENTE_LOJA",
    D2.D2_QUANT AS "QNTD_FATURADA",
    D2.D2_EMISSAO AS "DATA_EMISSAO_SAIDA",
    D2.D2_TOTAL AS "VALOR_VENDA",
    D2.D2_CF AS "CODIGO_FISCAL",
    D2.D2_CUSTO1 AS "CUSTO"
FROM SD2010 D2
LEFT JOIN SA1010 A1
    ON A1.A1_COD = D2.D2_CLIENTE
   AND A1.A1_LOJA = D2.D2_LOJA
   AND A1.D_E_L_E_T_ = ' '
WHERE D2.D_E_L_E_T_ = ' '
  AND D2.D2_FILIAL = :filial
  AND D2.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


# Catálogo de produtos: tipo + descrição de TODOS os produtos envolvidos
# (os da SB8 base + os que só aparecem em SD3 como lotes descendentes).
# Pra evitar trazer SB1 inteiro, filtro só os códigos que sobraram no catálogo.
_SQL_PRODUTOS_CATALOGO = """
SELECT
    RTRIM(B1.B1_COD) AS "COD_PRODUTO",
    RTRIM(B1.B1_TIPO) AS "TIPO_PRODUTO",
    RTRIM(B1.B1_DESC) AS "DESC_PRODUTO"
FROM SB1010 B1
WHERE B1.D_E_L_E_T_ = ' '
"""


# ============================================================================
# Loader: dispara as 5 queries e devolve DataFrames normalizados
# ============================================================================

def _carregar_dados_oracle(data_inicio: str, data_fim: str,
                          tipos: Sequence[str], ctx) -> dict[str, pd.DataFrame]:
    """Executa as 5 queries. Retorna um dict {'sb8','sd3','sd1','sd2','catalogo'}."""

    def _marco(nome, t0, qtd=None):
        dt = time.monotonic() - t0
        log.warning("[PCPR] %s em %.1fs%s", nome, dt,
                    f" ({qtd} linhas)" if qtd is not None else "")

    # Monta IN dinâmico pros tipos (máx 3: MP, PI, PA)
    tipos_tuple = tuple(tipos)
    assert all(t in TIPOS_VALIDOS for t in tipos_tuple), tipos_tuple
    binds_tipo = {f"tipo{i}": v for i, v in enumerate(tipos_tuple)}
    tipos_in = ",".join(f":tipo{i}" for i in range(len(tipos_tuple)))
    sql_sb8 = _SQL_SB8_BASE.format(tipos_in=tipos_in)

    conn = get_oracle_connection()
    try:
        t = time.monotonic()
        sb8 = read_sql_com_heartbeat(
            conn, sql_sb8, {"filial": FILIAL, **binds_tipo},
            ctx, "sb8_base", "PCPR",
        )
        _marco("sql.sb8", t, len(sb8))
        bater_heartbeat(ctx)

        t = time.monotonic()
        sd3 = read_sql_com_heartbeat(
            conn, _SQL_SD3,
            {"filial": FILIAL, "data_inicio": data_inicio, "data_fim": data_fim},
            ctx, "sd3", "PCPR",
        )
        _marco("sql.sd3", t, len(sd3))
        bater_heartbeat(ctx)

        t = time.monotonic()
        sd1 = read_sql_com_heartbeat(
            conn, _SQL_SD1,
            {"filial": FILIAL, "data_inicio": data_inicio, "data_fim": data_fim},
            ctx, "sd1", "PCPR",
        )
        _marco("sql.sd1", t, len(sd1))
        bater_heartbeat(ctx)

        t = time.monotonic()
        sd2 = read_sql_com_heartbeat(
            conn, _SQL_SD2,
            {"filial": FILIAL, "data_inicio": data_inicio, "data_fim": data_fim},
            ctx, "sd2", "PCPR",
        )
        _marco("sql.sd2", t, len(sd2))
        bater_heartbeat(ctx)

        t = time.monotonic()
        catalogo = read_sql_com_heartbeat(
            conn, _SQL_PRODUTOS_CATALOGO, {},
            ctx, "catalogo", "PCPR",
        )
        _marco("sql.catalogo", t, len(catalogo))
        bater_heartbeat(ctx)
    finally:
        conn.close()

    # Normalização (strip) nas chaves que participam de JOIN em pandas.
    for col in ("LOTE", "COD_PRODUTO", "ARMAZEM"):
        if col in sb8.columns:
            sb8[col] = sb8[col].fillna("").astype(str).str.strip()
    for col in ("OP", "LOTE", "COD_PRODUTO", "CF", "UM"):
        if col in sd3.columns:
            sd3[col] = sd3[col].fillna("").astype(str).str.strip()
    for col in ("LOTE", "COD_PRODUTO", "NF_ENTRADA", "FORNECEDOR_COD"):
        if col in sd1.columns:
            sd1[col] = sd1[col].fillna("").astype(str).str.strip()
    for col in ("LOTE", "COD_PRODUTO", "NF_SAIDA", "CLIENTE_COD"):
        if col in sd2.columns:
            sd2[col] = sd2[col].fillna("").astype(str).str.strip()
    for col in ("COD_PRODUTO", "TIPO_PRODUTO"):
        if col in catalogo.columns:
            catalogo[col] = catalogo[col].fillna("").astype(str).str.strip()

    return {"sb8": sb8, "sd3": sd3, "sd1": sd1, "sd2": sd2, "catalogo": catalogo}


# ============================================================================
# Índices e mapas auxiliares
# ============================================================================

def _concat_limitado(serie, sep: str = ", ", limite: int = CONCAT_LIMITE) -> str:
    """concat_unicos com limite — depois de `limite` itens, adiciona '... e mais N'."""
    vistos: list[str] = []
    excesso = 0
    for v in serie:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            continue
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none"):
            continue
        if s in vistos:
            continue
        if len(vistos) >= limite:
            excesso += 1
            continue
        vistos.append(s)
    saida = sep.join(vistos)
    if excesso > 0:
        saida += f" … e mais {excesso}"
    return saida


def _montar_indices(sd3_producao: pd.DataFrame,
                    sd3_consumo: pd.DataFrame) -> dict[str, dict]:
    """
    Pré-calcula 4 mapas dict pra lookup O(1) na fase BFS:
      - mapa_consumo_lote_para_ops: lote → OPs onde foi consumido
      - mapa_producao_op_para_lotes: OP → lotes produzidos
      - mapa_origem_producao: lote → OP de produção (uma só; se múltiplas, a última por data)
      - mapa_consumo_op_para_lotes: OP → lotes consumidos
    """
    t = time.monotonic()

    mapa_consumo_lote_para_ops = (
        sd3_consumo.groupby("LOTE")["OP"]
        .agg(lambda x: list(dict.fromkeys(x)))  # únicos preservando ordem
        .to_dict()
    )
    mapa_producao_op_para_lotes = (
        sd3_producao.groupby("OP")["LOTE"]
        .agg(lambda x: list(dict.fromkeys(x)))
        .to_dict()
    )
    # Origem: pra cada lote produzido, pegamos a OP (ou a primeira que aparece).
    mapa_origem_producao = (
        sd3_producao.drop_duplicates("LOTE", keep="last")
        .set_index("LOTE")["OP"].to_dict()
    )
    mapa_consumo_op_para_lotes = (
        sd3_consumo.groupby("OP")["LOTE"]
        .agg(lambda x: list(dict.fromkeys(x)))
        .to_dict()
    )

    log.warning("[PCPR] índices montados em %.1fs (consumo=%d, producao=%d)",
                time.monotonic() - t,
                len(mapa_consumo_lote_para_ops),
                len(mapa_producao_op_para_lotes))

    return {
        "consumo_lote_para_ops": mapa_consumo_lote_para_ops,
        "producao_op_para_lotes": mapa_producao_op_para_lotes,
        "origem_producao": mapa_origem_producao,
        "consumo_op_para_lotes": mapa_consumo_op_para_lotes,
    }


# ============================================================================
# BFS: expande cadeia MP/PI → PA
# ============================================================================

def _expandir_cadeia_descendente(
    lotes_base: Iterable[str],
    mapa_consumo_lote_para_ops: dict[str, list[str]],
    mapa_producao_op_para_lotes: dict[str, list[str]],
    tipo_lote: dict[str, str],
) -> dict[str, dict]:
    """
    Pra cada lote base, expande a cadeia descendente (BFS).
    Retorna: {lote_base: {
        'lotes_descendentes': [...],
        'profundidade': int,
        'observacoes': str,
    }}

    BFS iterativo sem recursão Python. A cada nível:
      1. Pega lotes atuais
      2. Busca OPs onde foram consumidos
      3. Busca lotes produzidos nessas OPs
      4. Adiciona lotes novos à fronteira (anti-loop via set visitados)
    """
    t = time.monotonic()
    resultado: dict[str, dict] = {}

    for lote_base in lotes_base:
        descendentes: list[str] = []
        visitados = {lote_base}
        fronteira = [lote_base]
        profundidade = 0
        obs = ""

        while fronteira and profundidade < PROFUNDIDADE_MAX:
            nova_fronteira: list[str] = []
            for lote_atual in fronteira:
                ops_consumo = mapa_consumo_lote_para_ops.get(lote_atual, [])
                for op in ops_consumo:
                    lotes_prod = mapa_producao_op_para_lotes.get(op, [])
                    for l_prod in lotes_prod:
                        if l_prod in visitados:
                            continue
                        visitados.add(l_prod)
                        descendentes.append(l_prod)
                        tipo_prod = tipo_lote.get(l_prod, "")
                        # Se é PA, não precisa expandir mais (fim da cadeia)
                        if tipo_prod != "PA":
                            nova_fronteira.append(l_prod)
            fronteira = nova_fronteira
            profundidade += 1

        if profundidade >= PROFUNDIDADE_MAX and fronteira:
            obs = f"Cadeia truncada em {PROFUNDIDADE_MAX} níveis"

        resultado[lote_base] = {
            "lotes_descendentes": descendentes,
            "profundidade": profundidade,
            "observacoes": obs,
        }

    log.warning("[PCPR] BFS cadeia de %d lotes em %.1fs",
                len(resultado), time.monotonic() - t)
    return resultado


# ============================================================================
# Enriquecimento: colunas de origem, destino, cadeia pra cada lote base
# ============================================================================

def _enriquecer(
    base: pd.DataFrame,
    sd3_producao: pd.DataFrame,
    sd3_consumo: pd.DataFrame,
    sd1: pd.DataFrame,
    sd2: pd.DataFrame,
    tipo_lote: dict[str, str],
    desc_produto: dict[str, str],
    cadeia_desc: dict[str, dict],
    mapas: dict[str, dict],
) -> pd.DataFrame:
    """
    Pra cada linha de `base` (1 lote SB8), adiciona todas as colunas de
    rastreio. Todos os merges são vetorizados em pandas.
    """
    t_total = time.monotonic()

    df = base.copy()

    # -------------------- Origem — entrada fiscal (MP) --------------------
    # Agrega SD1 por lote: concatena NFs/fornecedores/datas; soma qtd.
    t = time.monotonic()
    if not sd1.empty:
        sd1_fmt = sd1.copy()
        sd1_fmt["DATA_FMT"] = sd1_fmt["DATA_EMISSAO_ENTRADA"].apply(fmt_data_protheus)
        sd1_agg = sd1_fmt.groupby("LOTE").agg(
            NF_ENTRADA_AGG=("NF_ENTRADA", _concat_limitado),
            SERIE_ENTRADA_AGG=("SERIE_ENTRADA", _concat_limitado),
            ITEM_NF_ENTRADA_AGG=("ITEM_NF_ENTRADA", _concat_limitado),
            PEDIDO_COMPRA_AGG=("PEDIDO_COMPRA", _concat_limitado),
            FORNECEDOR_COD_AGG=("FORNECEDOR_COD", _concat_limitado),
            FORNECEDOR_NOME_AGG=("FORNECEDOR_NOME", _concat_limitado),
            TIPO_ENTRADA_AGG=("TIPO_ENTRADA", _concat_limitado),
            DATA_ENTRADA_AGG=("DATA_FMT", _concat_limitado),
            QNTD_RECEBIDA_AGG=("QNTD_RECEBIDA", "sum"),
        ).reset_index()
        df = df.merge(sd1_agg, on="LOTE", how="left")
    else:
        for c in ["NF_ENTRADA_AGG", "SERIE_ENTRADA_AGG", "ITEM_NF_ENTRADA_AGG",
                  "PEDIDO_COMPRA_AGG", "FORNECEDOR_COD_AGG", "FORNECEDOR_NOME_AGG",
                  "TIPO_ENTRADA_AGG", "DATA_ENTRADA_AGG", "QNTD_RECEBIDA_AGG"]:
            df[c] = None
    log.warning("[PCPR] merge SD1 em %.1fs", time.monotonic() - t)

    # -------------------- Origem — produção (PI/PA) --------------------
    # Pra PIs e PAs: SD3 PR0 WHERE D3_LOTECTL = lote → OP origem
    t = time.monotonic()
    prod = sd3_producao.copy()
    prod["DATA_FMT"] = prod["DATA_EMISSAO"].apply(fmt_data_protheus)
    if not prod.empty:
        producao_agg = prod.groupby("LOTE").agg(
            OP_PRODUCAO=("OP", _concat_limitado),
            DATA_APONTAMENTO=("DATA_FMT", _concat_limitado),
            QUANTIDADE_PRODUZIDA=("QUANTIDADE", "sum"),
        ).reset_index()
        df = df.merge(producao_agg, on="LOTE", how="left")
    else:
        df["OP_PRODUCAO"] = None
        df["DATA_APONTAMENTO"] = None
        df["QUANTIDADE_PRODUZIDA"] = None
    log.warning("[PCPR] merge produção em %.1fs", time.monotonic() - t)

    # -------------------- MP consumida na OP de origem --------------------
    # Pra PI/PA: ache a OP em OP_PRODUCAO (primeira), e liste os lotes consumidos
    # na mesma OP via SD3 CFs de consumo.
    t = time.monotonic()
    mapa_consumo_op = mapas["consumo_op_para_lotes"]
    # Mapa OP → lotes consumidos (já temos). Agora preciso dos detalhes:
    # produtos consumidos, quantidades, tipos (DIRETO/INDIRETO/SEM CUSTO), datas.
    cons = sd3_consumo.copy()
    cons["DATA_FMT"] = cons["DATA_EMISSAO"].apply(fmt_data_protheus)
    cons["TIPO_CONSUMO"] = cons["CF"].map(MAPEAMENTO_TIPO_CONSUMO).fillna("")
    cons_por_op = cons.groupby("OP").agg(
        LOTES_MP_OP=("LOTE", _concat_limitado),
        PRODUTOS_MP_OP=("COD_PRODUTO", _concat_limitado),
        QTDS_MP_OP=("QUANTIDADE", "sum"),
        TIPOS_CONS_MP_OP=("TIPO_CONSUMO", _concat_limitado),
        DATAS_CONS_MP_OP=("DATA_FMT", _concat_limitado),
    ).reset_index()

    # Pra cada lote base, pega a PRIMEIRA OP de produção (se tiver). Isso é
    # determinístico e cobre a grande maioria dos casos.
    def _primeira_op(valor):
        if valor is None or (isinstance(valor, float) and pd.isna(valor)):
            return ""
        s = str(valor).strip()
        if not s:
            return ""
        return s.split(",")[0].strip()

    df["_OP_PRIM"] = df["OP_PRODUCAO"].apply(_primeira_op) if "OP_PRODUCAO" in df.columns else ""
    df = df.merge(cons_por_op.rename(columns={"OP": "_OP_PRIM"}),
                  on="_OP_PRIM", how="left")
    df.drop(columns=["_OP_PRIM"], inplace=True)
    log.warning("[PCPR] merge MPs consumidas na OP em %.1fs", time.monotonic() - t)

    # -------------------- Destino — consumo seguinte (MP/PI) --------------------
    # Consumos do PRÓPRIO lote (lote como insumo em alguma OP).
    t = time.monotonic()
    cons_do_lote = cons.groupby("LOTE").agg(
        OPS_CONSUMO=("OP", _concat_limitado),
        DATAS_CONSUMO=("DATA_FMT", _concat_limitado),
        QTDS_CONSUMO=("QUANTIDADE", "sum"),
        TIPOS_CONSUMO=("TIPO_CONSUMO", _concat_limitado),
    ).reset_index()
    df = df.merge(cons_do_lote, on="LOTE", how="left")
    log.warning("[PCPR] merge destino consumo em %.1fs", time.monotonic() - t)

    # Lotes produzidos a partir deste: via mapa_producao_op_para_lotes nas OPs
    # onde este lote foi consumido.
    t = time.monotonic()
    mapa_cons_lote = mapas["consumo_lote_para_ops"]
    mapa_prod_op = mapas["producao_op_para_lotes"]

    def _lotes_produzidos_a_partir(lote):
        ops = mapa_cons_lote.get(lote, [])
        lotes: list[str] = []
        for op in ops:
            for l in mapa_prod_op.get(op, []):
                if l != lote and l not in lotes:
                    lotes.append(l)
                    if len(lotes) >= CONCAT_LIMITE + 5:
                        break
            if len(lotes) >= CONCAT_LIMITE + 5:
                break
        return lotes

    df["_LOTES_PROD_DIRETOS"] = df["LOTE"].apply(_lotes_produzidos_a_partir)
    df["LOTES_PRODUZIDOS_A_PARTIR"] = df["_LOTES_PROD_DIRETOS"].apply(
        lambda L: _concat_limitado(L)
    )
    df["TIPOS_LOTES_PRODUZIDOS"] = df["_LOTES_PROD_DIRETOS"].apply(
        lambda L: _concat_limitado([tipo_lote.get(l, "") for l in L])
    )
    df["PRODUTOS_LOTES_PRODUZIDOS"] = df["_LOTES_PROD_DIRETOS"].apply(
        lambda L: _concat_limitado([desc_produto.get(l, "") for l in L])
    )
    df.drop(columns=["_LOTES_PROD_DIRETOS"], inplace=True)
    log.warning("[PCPR] lotes produzidos a partir de cada lote em %.1fs",
                time.monotonic() - t)

    # -------------------- Destino — venda (PA) --------------------
    t = time.monotonic()
    if not sd2.empty:
        sd2_fmt = sd2.copy()
        sd2_fmt["DATA_FMT"] = sd2_fmt["DATA_EMISSAO_SAIDA"].apply(fmt_data_protheus)
        sd2_agg = sd2_fmt.groupby("LOTE").agg(
            NF_SAIDA_AGG=("NF_SAIDA", _concat_limitado),
            SERIE_SAIDA_AGG=("SERIE_SAIDA", _concat_limitado),
            ITEM_NF_SAIDA_AGG=("ITEM_NF_SAIDA", _concat_limitado),
            PEDIDO_VENDA_AGG=("PEDIDO_VENDA", _concat_limitado),
            CLIENTE_COD_AGG=("CLIENTE_COD", _concat_limitado),
            CLIENTE_NOME_AGG=("CLIENTE_NOME", _concat_limitado),
            CLIENTE_LOJA_AGG=("CLIENTE_LOJA", _concat_limitado),
            DATA_SAIDA_AGG=("DATA_FMT", _concat_limitado),
            QNTD_FATURADA_AGG=("QNTD_FATURADA", "sum"),
            VALOR_VENDA_AGG=("VALOR_VENDA", "sum"),
            CODIGO_FISCAL_AGG=("CODIGO_FISCAL", _concat_limitado),
            CUSTO_AGG=("CUSTO", "sum"),
        ).reset_index()
        df = df.merge(sd2_agg, on="LOTE", how="left")
    else:
        for c in ["NF_SAIDA_AGG", "SERIE_SAIDA_AGG", "ITEM_NF_SAIDA_AGG",
                  "PEDIDO_VENDA_AGG", "CLIENTE_COD_AGG", "CLIENTE_NOME_AGG",
                  "CLIENTE_LOJA_AGG", "DATA_SAIDA_AGG", "QNTD_FATURADA_AGG",
                  "VALOR_VENDA_AGG", "CODIGO_FISCAL_AGG", "CUSTO_AGG"]:
            df[c] = None
    log.warning("[PCPR] merge SD2 em %.1fs", time.monotonic() - t)

    # -------------------- Cadeia (BFS) --------------------
    t = time.monotonic()
    def _get_desc(lote, chave):
        c = cadeia_desc.get(lote)
        if c is None:
            return "" if chave != "profundidade" else 0
        return c.get(chave, "" if chave != "profundidade" else 0)

    df["LOTES_DESCENDENTES"] = df["LOTE"].apply(
        lambda l: _concat_limitado(_get_desc(l, "lotes_descendentes") or [])
    )
    df["PROFUNDIDADE_CADEIA"] = df["LOTE"].apply(
        lambda l: _get_desc(l, "profundidade")
    )
    df["OBSERVACOES_RASTREIO"] = df["LOTE"].apply(
        lambda l: _get_desc(l, "observacoes")
    )

    # NFs de venda e clientes descendentes: do SD2 pelos lotes descendentes
    mapa_sd2_por_lote = {}
    if not sd2.empty:
        for lote_val, grupo in sd2.groupby("LOTE"):
            mapa_sd2_por_lote[lote_val] = (
                list(dict.fromkeys(grupo["NF_SAIDA"].astype(str))),
                list(dict.fromkeys(grupo["CLIENTE_NOME"].astype(str))),
            )

    def _nfs_descendentes(lote):
        descs = _get_desc(lote, "lotes_descendentes") or []
        nfs: list[str] = []
        for l in descs:
            entry = mapa_sd2_por_lote.get(l)
            if entry:
                for nf in entry[0]:
                    if nf and nf not in nfs:
                        nfs.append(nf)
        return _concat_limitado(nfs)

    def _clientes_descendentes(lote):
        descs = _get_desc(lote, "lotes_descendentes") or []
        clis: list[str] = []
        for l in descs:
            entry = mapa_sd2_por_lote.get(l)
            if entry:
                for c in entry[1]:
                    if c and c not in clis:
                        clis.append(c)
        return _concat_limitado(clis)

    df["NFS_VENDA_DESCENDENTES"] = df["LOTE"].apply(_nfs_descendentes)
    df["CLIENTES_DESCENDENTES"] = df["LOTE"].apply(_clientes_descendentes)

    # CAMINHO RASTREIO: string legível MP/PI → OP → lote → ... → NF
    def _caminho(lote):
        tipo = tipo_lote.get(lote, "?")
        partes = [f"{lote} ({tipo})"]
        descs = _get_desc(lote, "lotes_descendentes") or []
        if not descs:
            # Se é PA e tem venda
            entry = mapa_sd2_por_lote.get(lote)
            if entry and entry[0]:
                partes.append(f"NF {entry[0][0]}")
            return " → ".join(partes)
        for l in descs[:5]:  # limita a 5 passos na string pra não poluir
            partes.append(f"{l} ({tipo_lote.get(l, '?')})")
        entry_final = mapa_sd2_por_lote.get(descs[-1]) if descs else None
        if entry_final and entry_final[0]:
            partes.append(f"NF {entry_final[0][0]}")
        if len(descs) > 5:
            partes.append("…")
        return " → ".join(partes)

    df["CAMINHO_RASTREIO"] = df["LOTE"].apply(_caminho)
    log.warning("[PCPR] colunas de cadeia em %.1fs", time.monotonic() - t)

    log.warning("[PCPR] enriquecimento TOTAL em %.1fs",
                time.monotonic() - t_total)
    return df


# ============================================================================
# Tratamento (formato de datas, números, renomeação final)
# ============================================================================

RENOMEAR = {
    "FILIAL": "FILIAL",
    "COD_PRODUTO": "CÓDIGO DO PRODUTO",
    "DESC_PRODUTO": "DESCRIÇÃO DO PRODUTO",
    "TIPO_PRODUTO": "TIPO DO PRODUTO",
    "UNIDADE_MEDIDA": "UNIDADE DE MEDIDA",
    "LOTE": "LOTE",
    "ARMAZEM": "ARMAZÉM",
    "ENDERECO": "ENDEREÇO",
    "SALDO_LOTE": "SALDO DO LOTE",
    "QNTD_EMPENHADA": "QUANTIDADE EMPENHADA",
    "QNTD_ORIGINAL": "QUANTIDADE ORIGINAL",
    "LARGURA_FINAL": "LARGURA FINAL",
    "COMPRIMENTO": "COMPRIMENTO",
    "GRAMATURA_FINAL": "GRAMATURA FINAL",
    "GRAM_PE1": "GRAMATURA PE1 FINAL",
    "GRAM_PE2": "GRAMATURA PE2 FINAL",
    "GRAM_PE3": "GRAMATURA PE3 FINAL",
    "FOLHA_BOBINA": "FOLHA OU BOBINA",
    # Origem — entrada (MP)
    "NF_ENTRADA_AGG": "NF DE ENTRADA",
    "SERIE_ENTRADA_AGG": "SÉRIE NF ENTRADA",
    "ITEM_NF_ENTRADA_AGG": "ITEM NF ENTRADA",
    "PEDIDO_COMPRA_AGG": "PEDIDO DE COMPRA",
    "FORNECEDOR_COD_AGG": "CÓDIGO DO FORNECEDOR",
    "FORNECEDOR_NOME_AGG": "FORNECEDOR",
    "TIPO_ENTRADA_AGG": "TIPO DE ENTRADA",
    "DATA_ENTRADA_AGG": "DATA DE EMISSÃO DA NF DE ENTRADA",
    "QNTD_RECEBIDA_AGG": "QUANTIDADE RECEBIDA",
    # Origem — produção (PI/PA)
    "OP_PRODUCAO": "OP DE PRODUÇÃO",
    "DATA_APONTAMENTO": "DATA DE APONTAMENTO",
    "QUANTIDADE_PRODUZIDA": "QUANTIDADE PRODUZIDA",
    # MPs consumidas na OP de origem
    "LOTES_MP_OP": "LOTES MP CONSUMIDOS NA OP",
    "PRODUTOS_MP_OP": "PRODUTOS MP CONSUMIDOS NA OP",
    "QTDS_MP_OP": "QUANTIDADE MP CONSUMIDA NA OP",
    "TIPOS_CONS_MP_OP": "TIPOS DE CONSUMO MP NA OP",
    "DATAS_CONS_MP_OP": "DATAS DE CONSUMO MP NA OP",
    # Destino — consumo seguinte (MP/PI)
    "OPS_CONSUMO": "OPS ONDE FOI CONSUMIDO",
    "DATAS_CONSUMO": "DATAS DE CONSUMO",
    "QTDS_CONSUMO": "QUANTIDADE CONSUMIDA",
    "TIPOS_CONSUMO": "TIPOS DE CONSUMO",
    "LOTES_PRODUZIDOS_A_PARTIR": "LOTES PRODUZIDOS A PARTIR DESTE",
    "TIPOS_LOTES_PRODUZIDOS": "TIPOS DOS LOTES PRODUZIDOS",
    "PRODUTOS_LOTES_PRODUZIDOS": "PRODUTOS DOS LOTES PRODUZIDOS",
    # Destino — venda (PA)
    "NF_SAIDA_AGG": "NF DE SAÍDA",
    "SERIE_SAIDA_AGG": "SÉRIE NF SAÍDA",
    "ITEM_NF_SAIDA_AGG": "ITEM NF SAÍDA",
    "PEDIDO_VENDA_AGG": "PEDIDO DE VENDA",
    "CLIENTE_COD_AGG": "CÓDIGO DO CLIENTE",
    "CLIENTE_NOME_AGG": "NOME DO CLIENTE",
    "CLIENTE_LOJA_AGG": "LOJA DO CLIENTE",
    "DATA_SAIDA_AGG": "DATA DE EMISSÃO DA NF DE SAÍDA",
    "QNTD_FATURADA_AGG": "QUANTIDADE FATURADA",
    "VALOR_VENDA_AGG": "VALOR DA VENDA",
    "CODIGO_FISCAL_AGG": "CÓDIGO FISCAL",
    "CUSTO_AGG": "CUSTO",
    # Cadeia
    "CAMINHO_RASTREIO": "CAMINHO RASTREIO",
    "PROFUNDIDADE_CADEIA": "PROFUNDIDADE DA CADEIA",
    "LOTES_DESCENDENTES": "LOTES DESCENDENTES",
    "NFS_VENDA_DESCENDENTES": "NFS DE VENDA DESCENDENTES",
    "CLIENTES_DESCENDENTES": "CLIENTES DESCENDENTES",
    "OBSERVACOES_RASTREIO": "OBSERVAÇÕES RASTREIO",
}

COLS_NUMERICAS = {
    "SALDO DO LOTE", "QUANTIDADE EMPENHADA", "QUANTIDADE ORIGINAL",
    "LARGURA FINAL", "COMPRIMENTO", "GRAMATURA FINAL",
    "GRAMATURA PE1 FINAL", "GRAMATURA PE2 FINAL", "GRAMATURA PE3 FINAL",
    "QUANTIDADE RECEBIDA", "QUANTIDADE PRODUZIDA",
    "QUANTIDADE MP CONSUMIDA NA OP", "QUANTIDADE CONSUMIDA",
    "QUANTIDADE FATURADA", "VALOR DA VENDA", "CUSTO",
}

ORDEM_FINAL = list(RENOMEAR.values())


def _fmt_num(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    try:
        d = Decimal(str(v))
    except Exception:
        return str(v)
    texto = format(d, "f")
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return texto.replace(".", ",")


def tratar_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica RENOMEAR + formatação PT-BR + ordenação final."""
    df = df.copy()
    df = df.rename(columns=RENOMEAR)

    # Formata números
    for col in COLS_NUMERICAS:
        if col in df.columns:
            df[col] = df[col].map(_fmt_num)

    # Strip nas colunas texto
    for col in df.select_dtypes(include=["object", "string"]).columns:
        if col not in COLS_NUMERICAS:
            df[col] = df[col].fillna("").astype(str).str.strip()

    # Seleciona + ordena colunas finais
    cols_presentes = [c for c in ORDEM_FINAL if c in df.columns]
    df = df[cols_presentes]
    return df.reset_index(drop=True)


# ============================================================================
# Função principal — a que os 4 relatórios chamam
# ============================================================================

def extrair_rastreio(
    data_inicio: str,
    data_fim: str,
    tipos: Sequence[str],
    ctx=None,
) -> pd.DataFrame:
    """
    Extrai o rastreio pros tipos pedidos.

    data_inicio, data_fim: AAAAMMDD
    tipos: iterable de B1_TIPO ('MP', 'PI', 'PA' em qualquer combinação)
    """
    t_total = time.monotonic()
    log.warning("[PCPR] >>> INÍCIO tipos=%s período=%s-%s",
                tuple(tipos), data_inicio, data_fim)

    # Fase 1: carrega
    dados = _carregar_dados_oracle(data_inicio, data_fim, tipos, ctx)
    sb8 = dados["sb8"]
    sd3 = dados["sd3"]
    sd1 = dados["sd1"]
    sd2 = dados["sd2"]
    catalogo = dados["catalogo"]
    bater_heartbeat(ctx)

    if sb8.empty:
        log.warning("[PCPR] SB8 vazio — nada pra rastrear")
        return tratar_dataframe(sb8)

    # Catálogo produto → tipo + descrição (pra lotes descendentes)
    catalogo["COD_PRODUTO"] = catalogo["COD_PRODUTO"].astype(str).str.strip()
    desc_produto_global = dict(zip(catalogo["COD_PRODUTO"], catalogo["DESC_PRODUTO"]))
    tipo_produto_global = dict(zip(catalogo["COD_PRODUTO"], catalogo["TIPO_PRODUTO"]))

    # Fase 2: separa SD3 em produção vs consumo
    sd3_producao = sd3[sd3["CF"].isin(CFS_PRODUCAO)].copy()
    sd3_consumo = sd3[sd3["CF"].isin(CFS_CONSUMO)].copy()
    log.warning("[PCPR] SD3 dividido: producao=%d, consumo=%d",
                len(sd3_producao), len(sd3_consumo))
    bater_heartbeat(ctx)

    # Fase 3: mapas pra lookup O(1)
    mapas = _montar_indices(sd3_producao, sd3_consumo)
    bater_heartbeat(ctx)

    # Mapa lote → tipo e lote → descrição produto
    # (prioriza o SB8 base; pra lotes descendentes, consulta SD3+catálogo)
    tipo_lote: dict[str, str] = {}
    desc_lote: dict[str, str] = {}
    for _, row in sb8[["LOTE", "COD_PRODUTO", "TIPO_PRODUTO", "DESC_PRODUTO"]].iterrows():
        tipo_lote[row["LOTE"]] = row["TIPO_PRODUTO"]
        desc_lote[row["LOTE"]] = row["DESC_PRODUTO"]
    # Lotes descendentes: pegue COD_PRODUTO da SD3 (produção) pra inferir tipo
    if not sd3_producao.empty:
        sd3_dedup = sd3_producao.drop_duplicates("LOTE")
        for _, row in sd3_dedup.iterrows():
            lote = row["LOTE"]
            if lote in tipo_lote:
                continue
            cod = row["COD_PRODUTO"]
            tipo_lote[lote] = tipo_produto_global.get(cod, "")
            desc_lote[lote] = desc_produto_global.get(cod, "")

    # Fase 4: BFS pra calcular cadeia descendente
    cadeia_desc = _expandir_cadeia_descendente(
        sb8["LOTE"].tolist(),
        mapas["consumo_lote_para_ops"],
        mapas["producao_op_para_lotes"],
        tipo_lote,
    )
    bater_heartbeat(ctx)

    # Fase 5: enriquece colunas
    df = _enriquecer(
        sb8, sd3_producao, sd3_consumo, sd1, sd2,
        tipo_lote, desc_lote, cadeia_desc, mapas,
    )
    bater_heartbeat(ctx)

    # Fase 6: tratar/formatar
    out = tratar_dataframe(df)

    log.warning("[PCPR] <<< FIM em %.1fs — %d linhas",
                time.monotonic() - t_total, len(out))
    return out
