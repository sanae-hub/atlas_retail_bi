import sqlite3
import json
import pandas as pd
import numpy as np
import duckdb
from retail_bi.config import config


def load_sources() -> dict[str, pd.DataFrame]:
    """Lit les 4 sources et retourne un dict de DataFrames."""
    sales = pd.read_csv(config.paths.sales_csv, parse_dates=["order_date"])
    sales = sales[sales["status"] == "completed"].copy()

    products = pd.read_excel(config.paths.products_excel)

    conn = sqlite3.connect(config.paths.customers_sqlite)
    customers = pd.read_sql("SELECT * FROM customers", conn)
    conn.close()

    with open(config.paths.stores_json, encoding="utf-8") as f:
        stores = pd.DataFrame(json.load(f))

    return {"sales": sales, "products": products, "customers": customers, "stores": stores}


def build_dim_date(start: str, end: str) -> pd.DataFrame:
    """Génère dim_date pour chaque jour de la période."""
    dates = pd.date_range(start, end, freq="D")
    return pd.DataFrame({
        "date_id":  dates.strftime("%Y%m%d").astype(int),
        "date":     dates.date,
        "year":     dates.year,
        "quarter":  dates.quarter,
        "month":    dates.month,
        "day":      dates.day,
        "weekday":  dates.day_name(),
    })


def build_fact_sales(sales: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    """Calcule net_revenue, cost et gross_profit au niveau ligne."""
    fact = sales.merge(products[["product_id", "unit_cost_mad"]], on="product_id", how="left")

    fact["net_revenue"] = (
        fact["quantity"] * fact["unit_price_mad"] * (1 - fact["discount_rate"])
    ).round(2)

    fact["cost"] = (fact["quantity"] * fact["unit_cost_mad"]).round(2)
    fact["gross_profit"] = (fact["net_revenue"] - fact["cost"]).round(2)
    fact["date_id"] = fact["order_date"].dt.strftime("%Y%m%d").astype(int)
    # Garder uniquement les dates présentes dans dim_date
    valid_dates = set(build_dim_date(config.datagen.date_start, config.datagen.date_end)["date_id"])
    fact = fact[fact["date_id"].isin(valid_dates)]

    return fact[[
        "line_id", "order_id", "date_id", "product_id", "customer_id", "store_id",
        "quantity", "unit_price_mad", "discount_rate", "unit_cost_mad",
        "net_revenue", "cost", "gross_profit",
    ]]


def load_warehouse() -> None:
    config.paths.warehouse.mkdir(parents=True, exist_ok=True)

    sources = load_sources()
    dim_date = build_dim_date(config.datagen.date_start, config.datagen.date_end)
    fact = build_fact_sales(sources["sales"], sources["products"])

    db_path = str(config.paths.warehouse_db)
    con = duckdb.connect(db_path)

    con.execute("DROP TABLE IF EXISTS fact_sales")
    con.execute("DROP TABLE IF EXISTS dim_date")
    con.execute("DROP TABLE IF EXISTS dim_product")
    con.execute("DROP TABLE IF EXISTS dim_customer")
    con.execute("DROP TABLE IF EXISTS dim_store")

    con.execute("""
        CREATE TABLE dim_date (
            date_id  INTEGER PRIMARY KEY,
            date     DATE,
            year     INTEGER,
            quarter  INTEGER,
            month    INTEGER,
            day      INTEGER,
            weekday  VARCHAR
        )
    """)
    con.execute("""
        CREATE TABLE dim_product (
            product_id    VARCHAR PRIMARY KEY,
            product_name  VARCHAR,
            category      VARCHAR,
            unit_cost_mad DOUBLE
        )
    """)
    con.execute("""
        CREATE TABLE dim_customer (
            customer_id   VARCHAR PRIMARY KEY,
            customer_name VARCHAR,
            segment       VARCHAR,
            city          VARCHAR
        )
    """)
    con.execute("""
        CREATE TABLE dim_store (
            store_id   VARCHAR PRIMARY KEY,
            store_name VARCHAR,
            city       VARCHAR,
            region     VARCHAR
        )
    """)
    con.execute("""
        CREATE TABLE fact_sales (
            line_id       VARCHAR PRIMARY KEY,
            order_id      VARCHAR,
            date_id       INTEGER REFERENCES dim_date(date_id),
            product_id    VARCHAR REFERENCES dim_product(product_id),
            customer_id   VARCHAR REFERENCES dim_customer(customer_id),
            store_id      VARCHAR REFERENCES dim_store(store_id),
            quantity      INTEGER,
            unit_price_mad DOUBLE,
            discount_rate  DOUBLE,
            unit_cost_mad  DOUBLE,
            net_revenue    DOUBLE,
            cost           DOUBLE,
            gross_profit   DOUBLE
        )
    """)

    dim_product  = sources["products"]
    dim_customer = sources["customers"]
    dim_store    = sources["stores"]

    con.register("dim_date_df", dim_date)
    con.execute("INSERT INTO dim_date     SELECT * FROM dim_date_df")
    con.register("dim_product_df",  dim_product)
    con.register("dim_customer_df", dim_customer)
    con.register("dim_store_df",    dim_store)
    con.register("fact_df",         fact)
    con.execute("INSERT INTO dim_product  SELECT * FROM dim_product_df")
    con.execute("INSERT INTO dim_customer SELECT * FROM dim_customer_df")
    con.execute("INSERT INTO dim_store    SELECT * FROM dim_store_df")
    con.execute("INSERT INTO fact_sales   SELECT * FROM fact_df")

    con.close()
    print(f"Warehouse OK — {len(fact):,} lignes dans fact_sales")


if __name__ == "__main__":
    load_warehouse()
