"""Tests du générateur de données (scripts/generate_data.py)."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_data.py"


def load_generator():
    """Charge le script comme un module neuf : le générateur aléatoire repart de la graine."""
    spec = importlib.util.spec_from_file_location("generate_data_fresh", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def data():
    gen = load_generator()
    products, customers, stores, price, popularity = gen.make_dimensions()
    clean = gen.make_sales(products, customers, stores, price, popularity)
    dirty, manifest = gen.make_dirty(clean)
    return {"gen": gen, "products": products, "customers": customers, "stores": stores,
            "price": price, "clean": clean, "dirty": dirty, "manifest": manifest}


def test_minimum_sizes(data):
    assert len(data["clean"]) >= 50_000
    assert data["clean"]["order_id"].nunique() >= 15_000
    assert len(data["products"]) == 100
    assert len(data["customers"]) == 1_000
    assert len(data["stores"]) == 8


def test_period_and_ids_are_unique(data):
    clean = data["clean"]
    assert clean["order_date"].min() >= "2025-01-01"
    assert clean["order_date"].max() <= "2026-11-30"
    assert clean["line_id"].is_unique
    assert data["products"]["product_id"].is_unique
    assert data["customers"]["customer_id"].is_unique
    assert data["stores"]["store_id"].is_unique


def test_clean_dataset_is_valid(data):
    clean = data["clean"]
    assert (clean["quantity"] >= 1).all()
    assert (clean["unit_price_mad"] >= 0).all()
    assert clean["discount_rate"].between(0, 1).all()
    assert set(clean["status"]) <= {"completed", "cancelled"}
    assert "cancelled" in set(clean["status"])  # les commandes annulées existent
    assert clean["product_id"].isin(data["products"]["product_id"]).all()
    assert clean["customer_id"].isin(data["customers"]["customer_id"]).all()
    assert clean["store_id"].isin(data["stores"]["store_id"]).all()


def test_order_lines_share_the_same_attributes(data):
    per_order = data["clean"].groupby("order_id")[
        ["customer_id", "order_date", "store_id", "status"]].nunique()
    assert (per_order == 1).all().all()


def test_some_products_are_low_margin_or_loss_making(data):
    products = data["products"]
    low_margin = products["unit_cost_mad"] >= 0.94 * data["price"]
    assert low_margin.sum() >= 8


def test_injected_anomalies_have_the_documented_counts(data):
    dirty, n = data["dirty"], data["gen"].N_BAD
    assert dirty.duplicated().sum() == n
    assert dirty["line_id"].duplicated().sum() == 2 * n  # doublons + conflits
    assert dirty["order_date"].isna().sum() == n
    assert (dirty["quantity"] <= 0).sum() == n
    assert (dirty["product_id"] == "P999").sum() == n
    assert (dirty["customer_id"] == "C9999").sum() == n
    assert (dirty["store_id"] == "S99").sum() == n
    assert (~dirty["discount_rate"].between(0, 1)).sum() == n


def test_manifest_counts_reconcile_with_an_independent_cleaning(data):
    """On applique la règle de priorité (doublon > rejet > annulée > acceptée) à la main."""
    dirty, expected = data["dirty"], data["manifest"]["expected_counts"]
    deduped = dirty.drop_duplicates()
    valid = (~deduped["line_id"].duplicated(keep=False)
             & pd.to_datetime(deduped["order_date"], errors="coerce").notna()
             & (deduped["quantity"] >= 1)
             & deduped["discount_rate"].between(0, 1)
             & deduped["product_id"].isin(data["products"]["product_id"])
             & deduped["customer_id"].isin(data["customers"]["customer_id"])
             & deduped["store_id"].isin(data["stores"]["store_id"]))
    rest = deduped[valid]
    cancelled = int((rest["status"] == "cancelled").sum())
    assert expected["raw_lines"] == len(dirty)
    assert expected["exact_duplicates_removed"] == len(dirty) - len(deduped)
    assert expected["rejected"] == int((~valid).sum())
    assert expected["cancelled"] == cancelled
    assert expected["accepted"] == len(rest) - cancelled
    assert (expected["exact_duplicates_removed"] + expected["rejected"]
            + expected["cancelled"] + expected["accepted"]) == expected["raw_lines"]
    assert sum(expected["rejected_by_reason"].values()) == expected["rejected"]


def test_main_writes_all_sources_and_is_reproducible(tmp_path, monkeypatch):
    import retail_bi.config as cfg_mod
    from retail_bi.config import Config, DataPaths

    sales_hashes, stores_texts, products = [], [], []
    for run in ("a", "b"):
        folder = tmp_path / run
        folder.mkdir()
        monkeypatch.chdir(folder)

        custom_paths = DataPaths(
            source=folder / "data" / "source",
            raw=folder / "data" / "raw",
            processed=folder / "data" / "processed",
            rejected=folder / "data" / "rejected",
            warehouse=folder / "warehouse",
            logs=folder / "logs",
            reports=folder / "reports",
            clean_sales_csv=folder / "data" / "source" / "clean" / "sales.csv",
            dirty_sales_csv=folder / "data" / "source" / "dirty" / "sales.csv",
            anomaly_manifest=folder / "data" / "source" / "anomaly_manifest.json",
            products_excel=folder / "data" / "source" / "products.xlsx",
            customers_sqlite=folder / "data" / "source" / "customers.sqlite",
            stores_json=folder / "data" / "source" / "stores.json",
            warehouse_db=folder / "warehouse" / "atlas_retail.duckdb",
        )
        gen_mod = load_generator()
        test_config = Config(paths=custom_paths)
        monkeypatch.setattr(cfg_mod, "config", test_config)
        monkeypatch.setattr(gen_mod, "config", test_config, raising=False)

        gen_mod.main()

        source = folder / "data" / "source"
        for name in (
            "clean/sales.csv",
            "dirty/sales.csv",
            "products.xlsx",
            "customers.sqlite",
            "stores.json",
            "anomaly_manifest.json",
        ):
            assert (source / name).exists(), name

        clean_bytes = (source / "clean" / "sales.csv").read_bytes()
        manifest = json.loads((source / "anomaly_manifest.json").read_text(encoding="utf-8"))
        assert manifest["clean_sales_sha256"] == hashlib.sha256(clean_bytes).hexdigest()
        sales_hashes.append(hashlib.sha256(clean_bytes).hexdigest())
        stores_texts.append((source / "stores.json").read_text(encoding="utf-8"))
        products.append(pd.read_excel(source / "products.xlsx"))

    assert sales_hashes[0] == sales_hashes[1]
    assert stores_texts[0] == stores_texts[1]
    pd.testing.assert_frame_equal(products[0], products[1])
