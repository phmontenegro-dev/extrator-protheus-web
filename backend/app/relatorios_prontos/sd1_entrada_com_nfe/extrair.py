"""
Extração — SD1 Notas de Entrada com Chave NFe (Logística/Fiscal).

SQL idêntico ao que o Pedro passou:
    SELECT SD1.*, SF1.F1_CHVNFE
    FROM SD1010 SD1
    LEFT JOIN SF1010 SF1 ON (chave F1_FILIAL+F1_DOC+F1_SERIE+F1_FORNECE+F1_LOJA)
    WHERE SD1.D_E_L_E_T_ = ' '

Única alteração: adicionei um filtro `D1_EMISSAO BETWEEN :data_inicio AND :data_fim`
pro relatório aceitar o período que o usuário escolhe no front (filtros="periodo"
no __init__.py).
"""
import pandas as pd

from app.oracle import get_oracle_connection


_SQL = """
SELECT
    SD1.*,
    SF1.F1_CHVNFE
FROM SD1010 SD1
LEFT JOIN SF1010 SF1
    ON SF1.F1_FILIAL = SD1.D1_FILIAL
    AND SF1.F1_DOC = SD1.D1_DOC
    AND SF1.F1_SERIE = SD1.D1_SERIE
    AND SF1.F1_FORNECE = SD1.D1_FORNECE
    AND SF1.F1_LOJA = SD1.D1_LOJA
    AND SF1.D_E_L_E_T_ = ' '
WHERE SD1.D_E_L_E_T_ = ' '
  AND SD1.D1_EMISSAO BETWEEN :data_inicio AND :data_fim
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
