import duckdb

con = duckdb.connect("warehouse/atlas_retail.duckdb")
for t in ["dim_date", "dim_product", "dim_customer", "dim_store", "fact_sales"]:
    con.execute(f"COPY {t} TO 'warehouse/export/{t}.parquet' (FORMAT PARQUET)")
    print(f"exported: {t}.parquet")
con.close()
