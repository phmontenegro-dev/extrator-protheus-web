"""
Extração — SD1 Notas de Entrada com Chave NFe (Logística/Fiscal).

Espelho do `sd2_saida_com_nfe`, só que pra entradas: inclui a chave NFe
(F1_CHVNFE) via LEFT JOIN em SF1010. Útil pra conciliação fiscal e
cruzamento com SPED de compras.

Única mudança em relação ao SQL de referência do Pedro
(SELECT SD1.*, SF1.F1_CHVNFE FROM SD1010 LEFT JOIN SF1010 ...) é:
  - lista de colunas explícita (equivalente ao padrão do SD2);
  - filtro de data virando bind variables (:data_inicio / :data_fim)
    pra aceitar o período escolhido na UI.

Como o SELECT já formata datas (DD/MM/YYYY), valores (vírgula decimal) e
faz TRIM/RTRIM nas colunas texto, não tem `tratar.py` — o DataFrame vai
direto pro CSV.
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    TRIM(D1.D1_FILIAL) AS "Filial",
    TRIM(D1.D1_COD) AS "Produto",
    REPLACE(RTRIM(TO_CHAR(D1.D1_QUANT, 'FM9999999990.999999'), '.'), '.', ',') AS "Quantidade",
    TRIM(D1.D1_CF) AS "Cod. Fiscal",
    TO_CHAR(TO_DATE(D1.D1_EMISSAO, 'YYYYMMDD'), 'DD/MM/YYYY') AS "Emissao",
    TRIM(D1.D1_DOC) AS "Num. Docto.",
    TRIM(D1.D1_SERIE) AS "Serie",
    TRIM(D1.D1_ITEM) AS "Item NF",
    TRIM(D1.D1_PEDIDO) AS "Pedido",
    TRIM(D1.D1_ITEMPC) AS "Item Pedido",
    TRIM(D1.D1_FORNECE) AS "Fornecedor",
    TRIM(D1.D1_LOJA) AS "Loja",
    TRIM(D1.D1_LOTECTL) AS "Lote",
    REPLACE(RTRIM(TO_CHAR(D1.D1_TOTAL, 'FM9999999990.99'), '.'), '.', ',') AS "Valor",
    TRIM(F1.F1_CHVNFE) AS "Chave NFe"
FROM SD1010 D1
LEFT JOIN SF1010 F1
    ON F1.F1_FILIAL  = D1.D1_FILIAL
   AND F1.F1_DOC     = D1.D1_DOC
   AND F1.F1_SERIE   = D1.D1_SERIE
   AND F1.F1_FORNECE = D1.D1_FORNECE
   AND F1.F1_LOJA    = D1.D1_LOJA
   AND F1.D_E_L_E_T_ = ' '
WHERE D1.D_E_L_E_T_ = ' '
  AND D1.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
"""


def extrair_sd1_entrada_com_nfe(
    data_inicio: str, data_fim: str,
) -> pd.DataFrame:
    """data_inicio e data_fim em AAAAMMDD (mesmo formato de D1_EMISSAO)."""
    conn = get_oracle_connection()
    try:
        df = pd.read_sql(
            _SQL, conn,
            params={"data_inicio": data_inicio, "data_fim": data_fim},
        )
    finally:
        conn.close()
    return df
