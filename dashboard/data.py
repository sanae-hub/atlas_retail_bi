from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

DB_PATH = Path(__file__).resolve().parent.parent / "warehouse" / "atlas_retail.duckdb"

QUERY = """
    SELECT f.*,
           d.date, d.year, d.quarter, d.month,
           p.product_name, p.category,
           c.customer_name, c.segment, c.city AS customer_city,
           s.store_name, s.city AS store_city, s.region
    FROM fact_sales f
    JOIN dim_date     d USING (date_id)
    JOIN dim_product  p USING (product_id)
    JOIN dim_customer c USING (customer_id)
    JOIN dim_store    s USING (store_id)
"""


@st.cache_data(show_spinner="Chargement des données...")
def _load(db_mtime: float) -> pd.DataFrame:
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        df = con.execute(QUERY).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


def get_sales() -> pd.DataFrame:
    if not DB_PATH.exists():
        st.error(f"Entrepôt introuvable : {DB_PATH}. Lancez d'abord le pipeline ETL.")
        st.stop()
    return _load(DB_PATH.stat().st_mtime)