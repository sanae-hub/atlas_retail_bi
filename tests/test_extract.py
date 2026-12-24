"""Tests des extracteurs et de la copie brute (étape 1 : collecte des 4 sources)."""
import json
import socket
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pandas as pd
import pytest

from retail_bi.extract import (ApiExtractor, CsvExtractor, ExcelExtractor,
                               ExtractionError, SqliteExtractor, run_extraction)

SALES_COLUMNS = ["line_id", "order_id", "order_date", "product_id", "customer_id",
                 "store_id", "quantity", "unit_price_mad", "discount_rate", "status"]


@pytest.fixture
def sales_csv(tmp_path):
    rows = [[f"L{i:03d}", "O1", "2025-01-01", "P001", "C0001", "S01", 2, 100.0, 0.1, "completed"]
            for i in range(25)]
    path = tmp_path / "sales.csv"
    pd.DataFrame(rows, columns=SALES_COLUMNS).to_csv(path, index=False)
    return path


@pytest.fixture
def products_xlsx(tmp_path):
    path = tmp_path / "products.xlsx"
    pd.DataFrame({"product_id": ["P001", "P002"], "product_name": ["a", "b"],
                  "category": ["Electronics", "Clothing"],
                  "unit_cost_mad": [10.5, 20.0]}).to_excel(path, index=False)
    return path


@pytest.fixture
def customers_sqlite(tmp_path):
    path = tmp_path / "customers.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.execute("CREATE TABLE customers (customer_id TEXT, customer_name TEXT, "
                    "segment TEXT, city TEXT)")
        con.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)",
                        [("C0001", "Client 1", "Consumer", "Rabat"),
                         ("C0002", "Client 2", "Corporate", "Agadir")])
        con.commit()
    return path


@pytest.fixture
def stub_api():
    """Petit serveur HTTP local, dont on choisit les codes de réponse successifs."""
    state = {"statuses": [200], "calls": 0}
    body = json.dumps([{"store_id": "S01", "store_name": "Atlas Agadir 1",
                        "city": "Agadir", "region": "Souss-Massa"}]).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status = state["statuses"][min(state["calls"], len(state["statuses"]) - 1)]
            state["calls"] += 1
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body) if status == 200 else 0))
            self.end_headers()
            if status == 200:
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}/stores"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Les tests ne doivent pas attendre entre deux essais de l'API."""
    monkeypatch.setattr("retail_bi.extract.time.sleep", lambda seconds: None)


# ---------- CSV ----------

def test_csv_is_read_in_chunks_and_kept_as_text(sales_csv):
    extractor = CsvExtractor(sales_csv, chunk_size=10)
    assert len(list(extractor.iter_chunks())) == 3  # 25 lignes, morceaux de 10
    df = extractor.extract()
    assert len(df) == 25
    assert df["quantity"].iloc[0] == "2"  # brut : tout reste du texte


def test_missing_csv_raises_a_clear_error(tmp_path):
    with pytest.raises(ExtractionError, match="sales"):
        CsvExtractor(tmp_path / "absent.csv").extract()


def test_missing_required_column_is_reported(tmp_path):
    path = tmp_path / "sales.csv"
    pd.DataFrame({"line_id": ["L1"]}).to_csv(path, index=False)
    with pytest.raises(ExtractionError, match="colonnes manquantes"):
        CsvExtractor(path).extract()


# ---------- Excel et SQLite ----------

def test_excel_is_read(products_xlsx):
    df = ExcelExtractor(products_xlsx).extract()
    assert list(df["product_id"]) == ["P001", "P002"]


def test_missing_excel_raises_a_clear_error(tmp_path):
    with pytest.raises(ExtractionError, match="products"):
        ExcelExtractor(tmp_path / "absent.xlsx").extract()


def test_sqlite_is_read(customers_sqlite):
    df = SqliteExtractor(customers_sqlite).extract()
    assert len(df) == 2


def test_missing_sqlite_raises_and_creates_no_file(tmp_path):
    path = tmp_path / "absent.sqlite"
    with pytest.raises(ExtractionError, match="customers"):
        SqliteExtractor(path).extract()
    assert not path.exists()  # SQLite aurait créé une base vide


# ---------- API ----------

def test_api_is_read(stub_api):
    df = ApiExtractor(stub_api["url"]).extract()
    assert list(df["store_id"]) == ["S01"]
    assert stub_api["calls"] == 1


def test_api_retries_on_server_error_then_succeeds(stub_api):
    stub_api["statuses"] = [500, 500, 200]
    df = ApiExtractor(stub_api["url"], retries=3).extract()
    assert len(df) == 1
    assert stub_api["calls"] == 3


def test_api_does_not_retry_on_client_error(stub_api):
    stub_api["statuses"] = [404]
    with pytest.raises(ExtractionError, match="stores"):
        ApiExtractor(stub_api["url"], retries=3).extract()
    assert stub_api["calls"] == 1  # une erreur 4xx n'est pas temporaire


def test_api_gives_up_after_the_retries(stub_api):
    stub_api["statuses"] = [500]
    with pytest.raises(ExtractionError, match="stores"):
        ApiExtractor(stub_api["url"], retries=3).extract()
    assert stub_api["calls"] == 3


def test_unreachable_api_raises_a_clear_error():
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # port libre, donc personne n'écoute
    with pytest.raises(ExtractionError, match="stores"):
        ApiExtractor(f"http://127.0.0.1:{port}/stores", timeout=1, retries=2).extract()


# ---------- copie brute en Parquet ----------

@pytest.fixture
def extractors(sales_csv, products_xlsx, customers_sqlite, stub_api):
    pytest.importorskip("pyarrow")
    return [CsvExtractor(sales_csv), ExcelExtractor(products_xlsx),
            SqliteExtractor(customers_sqlite), ApiExtractor(stub_api["url"])]


def test_successful_run_publishes_one_complete_folder(extractors, tmp_path):
    raw = tmp_path / "raw"
    results = run_extraction(extractors, raw)
    folders = list(raw.iterdir())
    assert len(folders) == 1 and not folders[0].name.startswith(".tmp")
    assert sorted(p.name for p in folders[0].iterdir()) == [
        "customers.parquet", "metadata.json", "products.parquet",
        "sales.parquet", "stores.parquet"]
    metadata = json.loads((folders[0] / "metadata.json").read_text())
    assert {m["source"]: m["row_count"] for m in metadata} == {
        "sales": 25, "products": 2, "customers": 2, "stores": 1}
    assert len({r.run_id for r in results}) == 1
    assert len(pd.read_parquet(folders[0] / "sales.parquet")) == 25


def test_failed_run_leaves_no_folder_behind(extractors, tmp_path):
    raw = tmp_path / "raw"
    extractors[1] = ExcelExtractor(tmp_path / "absent.xlsx")  # 2e source en panne
    with pytest.raises(ExtractionError, match="products"):
        run_extraction(extractors, raw)
    assert list(raw.iterdir()) == []  # ni dossier partiel, ni dossier .tmp


def test_two_runs_never_overwrite_each_other(extractors, tmp_path):
    raw = tmp_path / "raw"
    run_extraction(extractors, raw)
    run_extraction(extractors, raw)
    assert len(list(raw.iterdir())) == 2

def test_api_extractor_uses_config_settings(monkeypatch):
    from retail_bi.config import config

    captured = {}

    def fake_read(self):
        captured["url"] = self.url
        captured["timeout"] = self.timeout
        captured["retries"] = self.retries
        return pd.DataFrame([
            {
                "store_id": "S01",
                "store_name": "Atlas Agadir 1",
                "city": "Agadir",
                "region": "Souss-Massa",
            }
        ])

    monkeypatch.setattr(ApiExtractor, "_read", fake_read)

    extractor = ApiExtractor(
        config.api.url,
        timeout=config.api.timeout_s,
        retries=config.api.max_retries,
    )
    df = extractor.extract()

    assert len(df) == 1
    assert captured == {
        "url": config.api.url,
        "timeout": config.api.timeout_s,
        "retries": config.api.max_retries,
    }

def test_main_uses_config_paths_and_exits_on_extraction_error(tmp_path, monkeypatch):
    import retail_bi.config as cfg_mod
    from retail_bi.config import Config, DataPaths
    from retail_bi.extract import main

    missing_paths = DataPaths(
        source=tmp_path / "source",
        raw=tmp_path / "raw",
        processed=tmp_path / "processed",
        rejected=tmp_path / "rejected",
        warehouse=tmp_path / "warehouse",
        logs=tmp_path / "logs",
        reports=tmp_path / "reports",
        clean_sales_csv=tmp_path / "source" / "clean" / "sales.csv",
        dirty_sales_csv=tmp_path / "source" / "dirty" / "sales.csv",
        anomaly_manifest=tmp_path / "source" / "anomaly_manifest.json",
        products_excel=tmp_path / "source" / "products.xlsx",
        customers_sqlite=tmp_path / "source" / "customers.sqlite",
        stores_json=tmp_path / "source" / "stores.json",
        warehouse_db=tmp_path / "warehouse" / "atlas_retail.duckdb",
    )
    test_config = Config(paths=missing_paths)
    monkeypatch.setattr(cfg_mod, "config", test_config)
    monkeypatch.setattr("retail_bi.extract.config", test_config, raising=False)

    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code == 1
