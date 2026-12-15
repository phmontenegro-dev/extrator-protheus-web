"""
LOG — Lotes Produzidos e Empenhados.

Lista apontamentos de SH6010 cuja janela (H6_DATAINI + H6_HORAINI) cai
no intervalo (data_inicio + hora_inicio) → (data_fim + hora_fim).

Exclui lotes cujo H6_LOTECTL contenha '-F0', '-E0' ou '-H0'.

Filial fixa: '0101001'.
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    TRIM(H6.H6_FILIAL)  AS "Filial",
    TRIM(H6.H6_OP)      AS "OP",
    TRIM(H6.H6_PRODUTO) AS "Produto",
    RTRIM(B1.B1_DESC)   AS "Descrição do Produto",
    B1.B1_UM            AS "Unidade",
    B1.B1_TIPO          AS "Tipo",
    TRIM(H6.H6_LOTECTL) AS "Lote",
    TRIM(H6.H6_XLOTELI) AS "Lote Lido",
    TRIM(H6.H6_XNUMBOB) AS "Bobina 02A",
    TRIM(H6.H6_RECURSO) AS "Recurso",
    RTRIM(H1.H1_DESCRI) AS "Descrição Recurso",
    TRIM(H6.H6_OPERAC)  AS "Operação",
    RTRIM(VI.VI_DESCRI) AS "Descrição Operação",
    TRIM(H6.H6_OPERADO) AS "Operador",
    TO_CHAR(TO_DATE(TRIM(H6.H6_DATAINI), 'FXYYYYMMDD'), 'DD/MM/YYYY')
        || ' ' || TRIM(H6.H6_HORAINI) AS "Início",
    CASE
        WHEN TRIM(H6.H6_DATAFIN) IS NOT NULL
         AND TRIM(H6.H6_HORAFIN) IS NOT NULL THEN
            TO_CHAR(TO_DATE(TRIM(H6.H6_DATAFIN), 'FXYYYYMMDD'), 'DD/MM/YYYY')
            || ' ' || TRIM(H6.H6_HORAFIN)
    END AS "Término",
    CASE
        WHEN TRIM(H6.H6_DATAFIN) IS NOT NULL
         AND TRIM(H6.H6_HORAFIN) IS NOT NULL THEN 'FECHADA'
        ELSE 'ABERTA'
    END AS "Status OP",
    H6.H6_TEMPO         AS "Tempo Real",
    H6.H6_QTDPROD       AS "Quantidade Produzida",
    H6.H6_QTDPERD       AS "Quantidade Perdida",
    H6.H6_XPESOB        AS "Peso Bruto",
    H6.H6_XPESOL        AS "Peso Líquido",
    CASE B1.B1_UM
        WHEN 'KG' THEN NVL(H6.H6_XPESOB, 0) / 1000
        WHEN 'FL' THEN NVL(H6.H6_QTDPRO2, 0)
        ELSE 0
    END AS "Peso Bruto (T)",
    CASE B1.B1_UM
        WHEN 'KG' THEN NVL(H6.H6_XPESOL, 0) / 1000
        WHEN 'FL' THEN NVL(H6.H6_QTDPRO2, 0)
        ELSE 0
    END AS "Peso Líquido (T)",
    H6.H6_XDIAM         AS "Diâmetro",
    H6.H6_XMETRO        AS "Metragem",
    H6.H6_XMTQUA        AS "Área (M²)",
    H6.H6_XEMEND        AS "Emendas",
    H6.H6_XTIRA2        AS "Tiradas",
    TO_CHAR(TO_DATE(TRIM(H6.H6_DTAPONT), 'FXYYYYMMDD'), 'DD/MM/YYYY')
        AS "Data do Apontamento"
FROM SH6010 H6
LEFT JOIN SB1010 B1
    ON B1.B1_COD = H6.H6_PRODUTO
   AND B1.D_E_L_E_T_ = ' '
LEFT JOIN SH1010 H1
    ON H1.H1_FILIAL = H6.H6_FILIAL
   AND H1.H1_CODIGO = H6.H6_RECURSO
   AND H1.D_E_L_E_T_ = ' '
LEFT JOIN SVI010 VI
    ON VI.VI_FILIAL = H6.H6_FILIAL
   AND VI.VI_CODIGO = H6.H6_OPERAC
   AND VI.D_E_L_E_T_ = ' '
WHERE H6.D_E_L_E_T_ = ' '
  AND H6.H6_FILIAL = '0101001'
  AND H6.H6_OP <> ' '
  AND H6.H6_LOTECTL NOT LIKE '%-F0%'
  AND H6.H6_LOTECTL NOT LIKE '%-E0%'
  AND H6.H6_LOTECTL NOT LIKE '%-H0%'
  AND (
         -- Caso 1: começou na data_inicio, com hora >= hora_inicio
         (H6.H6_DATAINI = :data_inicio AND H6.H6_HORAINI >= :hora_inicio)
         -- Caso 2: começou num dia estritamente entre data_inicio e data_fim
      OR (H6.H6_DATAINI > :data_inicio AND H6.H6_DATAINI < :data_fim)
         -- Caso 3: começou na data_fim, com hora <= hora_fim
      OR (H6.H6_DATAINI = :data_fim    AND H6.H6_HORAINI <= :hora_fim)
  )
ORDER BY H6.H6_DATAINI, H6.H6_HORAINI, H6.H6_OP
"""


def extrair_log_lotes_produzidos_empenhados(
    data_inicio: str, hora_inicio: str,
    data_fim: str, hora_fim: str,
) -> pd.DataFrame:
    """
    data_inicio, data_fim: AAAAMMDD
    hora_inicio, hora_fim: HH:MM (24h)
    """
    conn = get_oracle_connection()
    try:
        df = pd.read_sql(
            _SQL, conn,
            params={
                "data_inicio": data_inicio,
                "hora_inicio": hora_inicio,
                "data_fim": data_fim,
                "hora_fim": hora_fim,
            },
        )
    finally:
        conn.close()
    return df
