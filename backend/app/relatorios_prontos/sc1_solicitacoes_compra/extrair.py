"""
Extração — Solicitações de Compra (Compras).

Query fiel à versão do Pedro. A ÚNICA mudança em relação ao SQL enviado é
no filtro de data: o original tinha hardcoded `C1_EMISSAO >= '20251127'`;
aqui vira `C1_EMISSAO BETWEEN :data_inicio AND :data_fim` pra aceitar
período configurável via UI.

Devolve 1 linha por item de solicitação (SC1010), sem joins externos.
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    SC1.C1_FILIAL,
    SC1.C1_NUM,
    SC1.C1_ITEM,
    SC1.C1_PRODUTO,
    RTRIM(SC1.C1_DESCRI) AS C1_DESCRI,
    SC1.C1_UM,
    SC1.C1_LOCAL,
    SC1.C1_CC,
    SC1.C1_QUANT,
    SC1.C1_QUJE,
    SC1.C1_QUANT - SC1.C1_QUJE AS SALDO_SC,
    SC1.C1_SEGUM,
    SC1.C1_QTSEGUM,
    SC1.C1_EMISSAO,
    SC1.C1_DATPRF,
    RTRIM(SC1.C1_SOLICIT) AS C1_SOLICIT,
    SC1.C1_USER,
    SC1.C1_OP,
    SC1.C1_TPOP,
    RTRIM(SC1.C1_OBS) AS C1_OBS,
    SC1.C1_APROV,
    SC1.C1_RESIDUO,
    SC1.C1_COTACAO,
    SC1.C1_PEDIDO,
    SC1.C1_ITEMPED,
    SC1.C1_FORNECE,
    SC1.C1_VUNIT,
    SC1.R_E_C_N_O_ AS RECNO_SC1
FROM SC1010 SC1
WHERE SC1.D_E_L_E_T_ = ' '
  AND SC1.C1_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


def extrair_sc1_solicitacoes_compra(
    data_inicio: str, data_fim: str,
) -> pd.DataFrame:
    """data_inicio e data_fim em AAAAMMDD (mesmo formato de C1_EMISSAO)."""
    conn = get_oracle_connection()
    try:
        df = pd.read_sql(
            _SQL, conn,
            params={"data_inicio": data_inicio, "data_fim": data_fim},
        )
    finally:
        conn.close()
    return df
