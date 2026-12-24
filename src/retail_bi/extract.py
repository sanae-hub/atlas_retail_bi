"""Extraction des 4 sources et sauvegarde brute en Parquet."""
import json
import logging
import shutil
import sqlite3
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

import pandas as pd
import requests

log = logging.getLogger(__name__)


class ExtractionError(Exception):
    """Source absente, illisible ou incompatible."""


def timed(func):
    """Décorateur : journalise la durée d'une fonction."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = func(*args, **kwargs)
        log.info("%s : %.2f s", func.__name__, time.perf_counter() - start)
        return result
    return wrapper


class Extractor(ABC):
    """Interface commune : chaque source implémente seulement _read()."""
    name: str
    required: set[str]

    @abstractmethod
    def _read(self) -> pd.DataFrame: ...

    def extract(self) -> pd.DataFrame:
        try:
            df = self._read()
        except (OSError, ValueError, sqlite3.Error, pd.errors.DatabaseError,
                requests.RequestException) as exc:
            raise ExtractionError(f"{self.name} : {exc}") from exc
        if missing := self.required - set(df.columns):
            raise ExtractionError(f"{self.name} : colonnes manquantes {missing}")
        return df.astype("string")  # brut : on ne corrige rien ici


class CsvExtractor(Extractor):
    name = "sales"
    required = {"line_id", "order_id", "order_date", "product_id", "customer_id",
                "store_id", "quantity", "unit_price_mad", "discount_rate", "status"}

    def __init__(self, path: Path, chunk_size: int = 10_000) -> None:
        self.path, self.chunk_size = path, chunk_size

    def iter_chunks(self) -> Iterator[pd.DataFrame]:
        """Générateur : lit le CSV morceau par morceau."""
        with pd.read_csv(self.path, dtype="string", chunksize=self.chunk_size) as reader:
            yield from reader

    def _read(self) -> pd.DataFrame:
        return pd.concat(self.iter_chunks(), ignore_index=True)


class ExcelExtractor(Extractor):
    name = "products"
    required = {"product_id", "product_name", "category", "unit_cost_mad"}

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> pd.DataFrame:
        return pd.read_excel(self.path)


class SqliteExtractor(Extractor):
    name = "customers"
    required = {"customer_id", "customer_name", "segment", "city"}

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> pd.DataFrame:
        if not self.path.exists():  # sinon sqlite créerait un fichier vide
            raise FileNotFoundError(self.path)
        with closing(sqlite3.connect(self.path)) as con:
            return pd.read_sql_query("SELECT * FROM customers", con)


class ApiExtractor(Extractor):
    name = "stores"
    required = {"store_id", "store_name", "city", "region"}

    def __init__(self, url: str, timeout: float = 5, retries: int = 3) -> None:
        self.url, self.timeout, self.retries = url, timeout, retries

    def _read(self) -> pd.DataFrame:
        for attempt in range(1, self.retries + 1):
            try:
                response = requests.get(self.url, timeout=self.timeout)
                response.raise_for_status()
                return pd.DataFrame(response.json())
            except requests.RequestException as exc:
                status = getattr(exc.response, "status_code", None)
                # une erreur 4xx n'est pas temporaire : inutile de réessayer
                if attempt == self.retries or (status and status < 500):
                    raise
                log.warning("API, essai %d échoué : %s", attempt, exc)
                time.sleep(attempt)
        raise ValueError("retries doit être >= 1")


@dataclass(frozen=True)
class ExtractResult:
    source: str
    extracted_at: str
    row_count: int
    run_id: str


@timed
def run_extraction(extractors: list[Extractor], raw_dir: Path) -> list[ExtractResult]:
    run_id = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    name = f"{now:%Y%m%dT%H%M%S}_{run_id}"
    tmp, final = raw_dir / f".tmp_{name}", raw_dir / name
    tmp.mkdir(parents=True, exist_ok=False)  # jamais d'écrasement
    try:
        results = []
        for extractor in extractors:
            df = extractor.extract()
            df.to_parquet(tmp / f"{extractor.name}.parquet", index=False)
            results.append(ExtractResult(extractor.name, now.isoformat(), len(df), run_id))
            log.info("%s : %d lignes", extractor.name, len(df))
        (tmp / "metadata.json").write_text(json.dumps([asdict(r) for r in results], indent=2))
        tmp.rename(final)  # le dossier n'a son vrai nom que si tout a réussi
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)  # on nettoie, puis on relance l'erreur
        raise
    return results


def main(sales_path: Path | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    target_sales = sales_path or config.paths.dirty_sales_csv
    try:
        run_extraction(
            [
                CsvExtractor(target_sales),
                ExcelExtractor(config.paths.products_excel),
                SqliteExtractor(config.paths.customers_sqlite),
                ApiExtractor(
                    config.api.url,
                    timeout=config.api.timeout_s,
                    retries=config.api.max_retries,
                ),
            ],
            config.paths.raw,
        )
    except ExtractionError as exc:
        log.error("Extraction échouée : %s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
