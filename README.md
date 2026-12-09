# Atlas Retail BI (Advanced Python, Master BDIA)

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## 1. Generate the source data (reproducible, seed 42)

```bash
python scripts/generate_data.py
```

Creates in `data/source/`: `clean/sales.csv` (reference), `dirty/sales.csv`, `products.xlsx`,
`customers.sqlite`, `stores.json` and `anomaly_manifest.json`.
These files are generated, so they are not committed to Git.
See `docs/data_dictionary.md` for types, keys and anomalies.

## 2. Start the local API (keep this terminal open)

```bash
python scripts/serve_api.py
```

Check it: open http://127.0.0.1:8000/stores in a browser (8 stores in JSON).

## 3. Extract the four sources to raw Parquet (second terminal, venv activated)

```bash
python -m retail_bi.extract
```

Creates a new timestamped folder in `data/raw/` for each run.
