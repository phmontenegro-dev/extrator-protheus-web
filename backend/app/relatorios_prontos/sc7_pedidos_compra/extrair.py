"""
Extração — Pedidos de Compra (Compras).

Query mantida LITERAL à versão do Pedro. O filtro combina:
  - Pedidos em aberto (C7_QUJE < C7_QUANT, sem resíduo e não encerrados), OU
  - Pedidos emitidos nos últimos 12 meses (relativo a SYSDATE)

LEFT JOIN em SA2010 traz o nome do fornecedor preferindo mesma filial.
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    SC7.C7_FILIAL,
    SC7.C7_NUM,
    SC7.C7_ITEM,
    SC7.C7_PRODUTO,
    RTRIM(SC7.C7_DESCRI) AS C7_DESCRI,
    SC7.C7_UM,
    SC7.C7_LOCAL,
    SC7.C7_CC,
    SC7.C7_QUANT,
    SC7.C7_QUJE,
    SC7.C7_QTDACLA,
    SC7.C7_QUANT - SC7.C7_QUJE AS SALDO_PEDIDO,
    SC7.C7_PRECO,
    SC7.C7_TOTAL,
    SC7.C7_MOEDA,
    SC7.C7_TXMOEDA,
    SC7.C7_EMISSAO,
    SC7.C7_DATPRF,
    SC7.C7_FORNECE,
    SC7.C7_LOJA,
    RTRIM(SA2.A2_NOME) AS A2_NOME,
    SC7.C7_NUMSC,
    SC7.C7_ITEMSC,
    SC7.C7_CONAPRO,
    SC7.C7_RESIDUO,
    SC7.C7_ENCER,
    RTRIM(SC7.C7_OBS) AS C7_OBS,
    SC7.R_E_C_N_O_ AS RECNO_SC7
FROM SC7010 SC7
LEFT JOIN SA2010 SA2
    ON SA2.A2_COD = SC7.C7_FORNECE
   AND SA2.A2_LOJA = SC7.C7_LOJA
   AND (TRIM(SA2.A2_FILIAL) IS NULL OR SA2.A2_FILIAL = SC7.C7_FILIAL)
   AND SA2.D_E_L_E_T_ = ' '
WHERE SC7.D_E_L_E_T_ = ' '
  AND (
      (
          SC7.C7_QUJE < SC7.C7_QUANT
          AND SC7.C7_RESIDUO <> 'S'
          AND SC7.C7_ENCER <> 'E'
      )
      OR SC7.C7_EMISSAO >= TO_CHAR(ADD_MONTHS(SYSDATE, -12), 'YYYYMMDD')
  )
"""


def extrair_sc7_pedidos_compra() -> pd.DataFrame:
    conn = get_oracle_connection()
    try:
        df = pd.read_sql(_SQL, conn)
    finally:
        conn.close()
    return df
