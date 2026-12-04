"""
Helpers compartilhados pros relatórios prontos:
  - `_read_sql_com_heartbeat`: fetchmany + heartbeat (mesmo padrão dos fsc_*),
    evita watchdog matar o job em consultas longas.
  - Loaders do EXPRESSO (op_consolidado.xlsx, entradas.xlsx, op_lote.xlsx).
  - Helpers de data (conversão YYYYMMDD ↔ Timestamp + filtro por período).

O prefixo `_` tira esse módulo do auto-descoberta (base.py pula qualquer
módulo top-level que comece com underscore).

Os 3 .xlsx do EXPRESSO vivem fixos em `backend/data/expresso/`. Carregados
uma vez por processo e cacheados em memória. Se o arquivo não existir,
devolve DataFrame vazio e logga aviso — o relatório não quebra, só não
traz dado do EXPRESSO.
"""
from __future__ import annotations

import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pandas as pd

log = logging.getLogger(__name__)

_FETCH_BATCH = 5_000

# backend/data/expresso/ — resolvido a partir deste arquivo.
# __file__ = backend/app/relatorios_prontos/_expresso_loader.py
#   parents[0] = relatorios_prontos/
#   parents[1] = app/
#   parents[2] = backend/
_EXPRESSO_DIR = Path(__file__).resolve().parents[2] / "data" / "expresso"

ARQUIVO_OP_CONSOLIDADO = _EXPRESSO_DIR / "op_consolidado.xlsx"
ARQUIVO_ENTRADAS = _EXPRESSO_DIR / "entradas.xlsx"
ARQUIVO_OP_LOTE = _EXPRESSO_DIR / "op_lote.xlsx"


def _ler_xlsx(path: Path) -> pd.DataFrame:
    if not path.exists():
        log.warning("[EXPRESSO] arquivo não encontrado: %s — ignorando", path)
        return pd.DataFrame()
    try:
        # engine openpyxl é o default pra .xlsx. `dtype={"Filial": str}`
        # força a coluna Filial a vir como string e preservar os zeros à
        # esquerda — o Protheus usa "0101001", openpyxl por default lê
        # células formatadas como número e descarta o 0 inicial.
        df = pd.read_excel(path, engine="openpyxl", dtype={"Filial": str})
        # Normaliza strip pra tirar espaços e remove sufixo ".0" se vier assim
        # (caso raro em versões antigas do Excel).
        if "Filial" in df.columns:
            df["Filial"] = (
                df["Filial"].fillna("").astype(str).str.strip()
                .str.replace(r"\.0$", "", regex=True)
            )
        log.info("[EXPRESSO] lido %s (%d linhas, %d colunas)", path.name, len(df), len(df.columns))
        return df
    except Exception:
        log.exception("[EXPRESSO] falha ao ler %s", path)
        return pd.DataFrame()


@lru_cache(maxsize=1)
def carregar_op_consolidado() -> pd.DataFrame:
    """Colunas: O.P., Data O.P., Produto, Descrição do Produto, Unid, Quantidade, Encerramento."""
    return _ler_xlsx(ARQUIVO_OP_CONSOLIDADO)


@lru_cache(maxsize=1)
def carregar_entradas() -> pd.DataFrame:
    """Colunas: Data, N. Fiscal/Série, Produto, Descrição do Produto, Unid, Grupo,
    Descrição do Grupo, Fabric., Descrição do Fabricante, Lote, Qtde Lote Ton."""
    return _ler_xlsx(ARQUIVO_ENTRADAS)


@lru_cache(maxsize=1)
def carregar_op_lote() -> pd.DataFrame:
    """Colunas: O.P., Produto, Descrição do Produto, Unidade, Lote Entrada, Lote Saída, Qtde, Encerramento."""
    return _ler_xlsx(ARQUIVO_OP_LOTE)


# ---------------------------------------------------------------------------
# Helpers de data pra filtrar o EXPRESSO pelo mesmo período que o Protheus
# ---------------------------------------------------------------------------

def _para_date(v):
    """Converte vários formatos de data pra pd.Timestamp (ou NaT se falhar)."""
    if v is None:
        return pd.NaT
    try:
        return pd.to_datetime(v, errors="coerce")
    except Exception:
        return pd.NaT


def aaaa_mm_dd_para_ts(s: str) -> pd.Timestamp:
    """Converte 'YYYYMMDD' (string Protheus) pra Timestamp."""
    if not s:
        return pd.NaT
    s = str(s).strip()
    if len(s) == 8 and s.isdigit():
        return pd.Timestamp(year=int(s[:4]), month=int(s[4:6]), day=int(s[6:8]))
    return pd.to_datetime(s, errors="coerce")


def filtrar_por_data(df: pd.DataFrame, coluna: str,
                     data_inicio: str, data_fim: str) -> pd.DataFrame:
    """
    Filtra df pelas linhas em que df[coluna] ∈ [data_inicio, data_fim].
    Datas em 'YYYYMMDD'. Linhas com data inválida ficam de fora.
    """
    if df.empty or coluna not in df.columns:
        return df
    di = aaaa_mm_dd_para_ts(data_inicio)
    df_fim = aaaa_mm_dd_para_ts(data_fim)
    if pd.isna(di) or pd.isna(df_fim):
        return df
    s = pd.to_datetime(df[coluna], errors="coerce")
    mask = (s >= di) & (s <= df_fim)
    return df[mask].copy()


def ts_para_yyyymmdd(v) -> str:
    """Timestamp/date/string → 'DD/MM/AAAA'. Vazio pra NaT."""
    ts = _para_date(v)
    if pd.isna(ts):
        return ""
    return ts.strftime("%d/%m/%Y")


def fmt_data_protheus(v) -> str:
    """AAAAMMDD (string Protheus) → DD/MM/AAAA. Mantém como está se não casar."""
    if v is None:
        return ""
    s = str(v).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


# ---------------------------------------------------------------------------
# Oracle: fetchmany + heartbeat
# ---------------------------------------------------------------------------

def read_sql_com_heartbeat(conn, sql: str, params: dict | None,
                           ctx=None, nome: str = "sql", tag: str = "SQL"):
    """
    Executa SQL e retorna DataFrame. Faz fetchmany em lotes e bate heartbeat
    entre batches — libera o GIL e evita watchdog matar o job em consultas
    longas (mesmo padrão que resolveu CT2010 e op_produtivo).

    tag: prefixo nos logs de diagnóstico (ex "SC2", "SD1").
    """
    cur = conn.cursor()
    try:
        cur.arraysize = _FETCH_BATCH
        cur.prefetchrows = _FETCH_BATCH + 1
    except Exception:
        pass

    t_exec = time.monotonic()
    cur.execute(sql, params or {})
    colunas = [d[0] for d in cur.description] if cur.description else []
    log.warning("[%s DIAG] %s.execute() voltou em %.1fs (%d colunas)",
                tag, nome, time.monotonic() - t_exec, len(colunas))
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
                "[%s DIAG] %s.fetchmany #%d: %d linhas em %.2fs (acum: %d / %.1fs)",
                tag, nome, batch_num, len(lote), dt, total,
                time.monotonic() - t_fetch,
            )
        if ctx is not None:
            try: ctx.heartbeat()
            except Exception: pass
    log.warning("[%s DIAG] %s.fetch total: %d batches / %d linhas / %.1fs",
                tag, nome, batch_num, total, time.monotonic() - t_fetch)

    if batches:
        linhas = [row for lote in batches for row in lote]
        return pd.DataFrame(linhas, columns=colunas)
    return pd.DataFrame(columns=colunas)


def bater_heartbeat(ctx):
    """Chamada curta pra pulsar o watchdog em pontos sem I/O."""
    if ctx is None:
        return
    try:
        ctx.heartbeat()
    except Exception:
        pass


def to_str_sem_decimal(v) -> str:
    """
    Converte valor (de uma coluna do Excel) pra string sem ".0" quando o
    número é inteiro. "11621.0" vira "11621", NaN vira "", "AUTO007523"
    continua "AUTO007523". Mantém casas decimais quando há (ex: 1.5 → "1.5").
    """
    if v is None:
        return ""
    if isinstance(v, float) and pd.isna(v):
        return ""
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none"):
        return ""
    try:
        f = float(s)
        if f == int(f):
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return s


def coluna_sem_decimal(serie) -> list[str]:
    """Aplica to_str_sem_decimal numa Series e devolve uma lista alinhada."""
    return [to_str_sem_decimal(v) for v in serie]


def concat_unicos(serie, sep: str = ", ") -> str:
    """Concatena valores únicos não-vazios de uma iterável, preservando a
    ordem de primeira aparição. Pula None, NaN e strings vazias/"nan"."""
    vistos: list[str] = []
    for v in serie:
        if v is None:
            continue
        if isinstance(v, float) and pd.isna(v):
            continue
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none"):
            continue
        if s not in vistos:
            vistos.append(s)
    return sep.join(vistos)
