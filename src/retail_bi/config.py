from dataclasses import dataclass, field
from pathlib import Path

# Racine du projet (deux niveaux au-dessus de src/retail_bi/)
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class DataPaths:
    source:    Path = ROOT / "data" / "source"
    raw:       Path = ROOT / "data" / "raw"
    processed: Path = ROOT / "data" / "processed"
    rejected:  Path = ROOT / "data" / "rejected"
    warehouse: Path = ROOT / "warehouse"
    logs:      Path = ROOT / "logs"
    reports:   Path = ROOT / "reports"

    # Fichiers sources
    clean_sales_csv:  Path = ROOT / "data" / "source" / "clean" / "sales.csv"
    dirty_sales_csv: Path = ROOT / "data" / "source" / "dirty" / "sales.csv"
    anomaly_manifest: Path = ROOT / "data" / "source" / "anomaly_manifest.json"
    products_excel:   Path = ROOT / "data" / "source" / "products.xlsx"
    customers_sqlite: Path = ROOT / "data" / "source" / "customers.sqlite"
    stores_json:      Path = ROOT / "data" / "source" / "stores.json"

    # Entrepôt DuckDB
    warehouse_db: Path = ROOT / "warehouse" / "atlas_retail.duckdb"


@dataclass(frozen=True)
class DataGenConfig:
    seed:            int   = 42
    date_start:      str   = "2025-01-01"
    date_end:        str   = "2026-11-30"
    n_products:      int   = 100
    n_customers:     int   = 1_000
    n_stores:        int   = 8
    min_orders:      int   = 15_000
    min_sales_lines: int   = 50_000
    store_cities:    tuple = ("Agadir", "Casablanca", "Marrakech", "Rabat")
    categories:      tuple = ("Electronique", "Mobilier", "Vêtements", "Accessoires")


@dataclass(frozen=True)
class ApiConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    timeout_s: float = 5.0
    max_retries: int = 3

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/stores"


@dataclass(frozen=True)
class QualityConfig:
    max_rejection_rate:     float = 0.05
    max_duplicate_rate:     float = 0.02
    required_sales_cols:    tuple = (
        "line_id", "order_id", "order_date", "product_id",
        "customer_id", "store_id", "quantity", "unit_price_mad",
        "discount_rate", "status",
    )
    required_product_cols:  tuple = (
        "product_id", "product_name", "category", "unit_cost_mad",
    )
    required_customer_cols: tuple = (
        "customer_id", "customer_name", "segment", "city",
    )
    required_store_cols:   tuple = (
        "store_id", "store_name", "city", "region",
    )


@dataclass(frozen=True)
class Config:
    paths:   DataPaths     = field(default_factory=DataPaths)
    datagen: DataGenConfig = field(default_factory=DataGenConfig)
    api:     ApiConfig     = field(default_factory=ApiConfig)
    quality: QualityConfig = field(default_factory=QualityConfig)


# Instance globale — importée par tous les autres modules
config = Config()
