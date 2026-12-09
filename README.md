# Atlas Retail BI

Plateforme de Business Intelligence pour Atlas Retail — Master Big Data & IA.

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
pip install -e .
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
```
