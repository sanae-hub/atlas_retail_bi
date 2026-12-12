import pandas as pd
import duckdb
from retail_bi.config import config


def load_processed() -> dict[str, pd.DataFrame]:
    p = config.paths.processed
    return {
        "sales":     pd.read_parquet(p / "sales.parquet"),
        "products":  pd.read_parquet(p / "products.parquet"),
        "customers": pd.read_parquet(p / "customers.parquet"),
        "stores":    pd.read_parquet(p / "stores.parquet"),
    }


def build_dim_date(start: str, end: str) -> pd.DataFrame:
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


def build_fact_sales(sales: pd.DataFrame) -> pd.DataFrame:
    sales = sales.copy()
    sales["date_id"] = pd.to_datetime(sales["order_date"]).dt.strftime("%Y%m%d").astype(int)
    valid_dates = set(build_dim_date(config.datagen.date_start, config.datagen.date_end)["date_id"])
    sales = sales[sales["date_id"].isin(valid_dates)]
    return sales[[
        "line_id", "order_id", "date_id", "product_id", "customer_id", "store_id",
        "quantity", "unit_price_mad", "discount_rate", "unit_cost_mad",
        "net_revenue_mad", "total_cost_mad", "gross_profit_mad",
    ]]


def load_warehouse() -> None:
    config.paths.warehouse.mkdir(parents=True, exist_ok=True)

    sources = load_processed()
    dim_date = build_dim_date(config.datagen.date_start, config.datagen.date_end)
    fact = build_fact_sales(sources["sales"])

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
            line_id         VARCHAR PRIMARY KEY,
            order_id        VARCHAR,
            date_id         INTEGER REFERENCES dim_date(date_id),
            product_id      VARCHAR REFERENCES dim_product(product_id),
            customer_id     VARCHAR REFERENCES dim_customer(customer_id),
            store_id        VARCHAR REFERENCES dim_store(store_id),
            quantity        INTEGER,
            unit_price_mad  DOUBLE,
            discount_rate   DOUBLE,
            unit_cost_mad   DOUBLE,
            net_revenue_mad DOUBLE,
            total_cost_mad  DOUBLE,
            gross_profit_mad DOUBLE
        )
    """)

    dim_product  = sources["products"][["product_id", "product_name", "category", "unit_cost_mad"]]
    dim_customer = sources["customers"][["customer_id", "customer_name", "segment", "city"]]
    dim_store    = sources["stores"][["store_id", "store_name", "city", "region"]]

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
