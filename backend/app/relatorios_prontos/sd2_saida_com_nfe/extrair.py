"""
Extração — SD2 Notas de Saída com Chave NFe (Logística/Fiscal).

Variante do `sd2_nf_venda` que inclui a chave NFe (F2_CHVNFE) via LEFT JOIN
em SF2010. Útil pra conciliação fiscal e cruzamento com SPED.

Única mudança em relação ao SQL do Pedro: o filtro de data hardcoded
(`D2_EMISSAO BETWEEN '20261101' AND '20261130'`) virou bind variables
`:data_inicio` / `:data_fim` pra aceitar o período escolhido na UI.

Como o SELECT já formata datas (DD/MM/YYYY), valores (vírgula decimal) e
faz TRIM/RTRIM nas colunas texto, não tem `tratar.py` — o DataFrame vai
direto pro CSV.
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    TRIM(D2.D2_FILIAL) AS "Filial",
    TRIM(D2.D2_COD) AS "Produto",
    REPLACE(RTRIM(TO_CHAR(D2.D2_QUANT, 'FM9999999990.999999'), '.'), '.', ',') AS "Quantidade",
    TRIM(D2.D2_CF) AS "Cod. Fiscal",
    TO_CHAR(TO_DATE(D2.D2_EMISSAO, 'YYYYMMDD'), 'DD/MM/YYYY') AS "Emissao",
    TRIM(D2.D2_DOC) AS "Num. Docto.",
    TRIM(D2.D2_SERIE) AS "Serie",
    TRIM(D2.D2_ITEM) AS "Item NF",
    TRIM(D2.D2_PEDIDO) AS "Pedido",
    TRIM(D2.D2_ITEMPV) AS "Item Pedido",
    TRIM(D2.D2_CLIENTE) AS "Cliente",
    TRIM(D2.D2_LOJA) AS "Loja",
    TRIM(D2.D2_LOTECTL) AS "Lote",
    REPLACE(RTRIM(TO_CHAR(D2.D2_TOTAL, 'FM9999999990.99'), '.'), '.', ',') AS "Valor",
    TRIM(F2.F2_CHVNFE) AS "Chave NFe"
FROM SD2010 D2
LEFT JOIN SF2010 F2
    ON F2.F2_DOC     = D2.D2_DOC
   AND F2.F2_FILIAL  = D2.D2_FILIAL
   AND F2.F2_SERIE   = D2.D2_SERIE
   AND F2.F2_CLIENTE = D2.D2_CLIENTE
   AND F2.F2_LOJA    = D2.D2_LOJA
   AND F2.D_E_L_E_T_ = ' '
WHERE D2.D_E_L_E_T_ = ' '
  AND D2.D2_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


def extrair_sd2_saida_com_nfe(
    data_inicio: str, data_fim: str,
) -> pd.DataFrame:
    """data_inicio e data_fim em AAAAMMDD (mesmo formato de D2_EMISSAO)."""
    conn = get_oracle_connection()
    try:
        df = pd.read_sql(
            _SQL, conn,
            params={"data_inicio": data_inicio, "data_fim": data_fim},
        )
    finally:
        conn.close()
    return df
