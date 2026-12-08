# Atlas Retail BI

Plateforme de Business Intelligence pour Atlas Retail — Master Big Data & IA.

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
```

## Commandes

```bash
# 1. Générer les données
python scripts/generate_data.py

# 2. Démarrer l'API locale (stores.json)
python scripts/serve_api.py

# 3. Lancer le pipeline ETL
python -m retail_bi.pipeline

# 4. Lancer les tests
pytest tests/

# 5. Démarrer le dashboard
streamlit run dashboard/app.py

# 6. Démarrer l'orchestration Prefect
prefect worker start
```

## Structure du projet

```
atlas_retail_bi/
├── data/
│   ├── source/       # Fichiers sources originaux (CSV, Excel, SQLite)
│   ├── raw/          # Snapshots Parquet immutables après extraction
│   ├── processed/    # Données nettoyées et validées
│   └── rejected/     # Lignes rejetées avec raison
├── src/retail_bi/
│   ├── config.py         # Configuration globale
│   ├── extract.py        # Extracteurs (CSV, Excel, SQLite, API)
│   ├── transform.py      # Nettoyage et enrichissement
│   ├── validate.py       # Validation qualité
│   ├── load.py           # Chargement DuckDB star schema
│   ├── kpis.py           # Calcul des KPIs analytiques
│   ├── pipeline.py       # Orchestration ETL
│   └── orchestration.py  # Flows Prefect
├── dashboard/
│   └── app.py        # Dashboard Streamlit 5 pages
├── scripts/
│   ├── generate_data.py  # Générateur de données synthétiques
│   └── serve_api.py      # Serveur API local pour stores.json
├── tests/
│   ├── test_pipeline.py  # Tests ETL
│   └── test_kpis.py      # Tests KPIs
├── warehouse/        # Fichiers DuckDB (non commités)
├── logs/             # Logs des runs ETL (non commités)
├── reports/          # Rapports qualité générés (non commités)
├── requirements.txt
└── README.md
```
