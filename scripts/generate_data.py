"""Génère les données d'Atlas Retail : jeu propre (référence) + jeu sale (anomalies).

Usage : python scripts/generate_data.py   (à lancer depuis la racine du dépôt)
"""
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
START, END = "2025-01-01", "2026-11-30"
N_ORDERS, N_PRODUCTS, N_CUSTOMERS = 18_000, 100, 1_000
N_BAD = 50  # nombre de lignes par type d'anomalie
OUT = Path("data/source")

CITIES = {"Agadir": "Souss-Massa", "Casablanca": "Casablanca-Settat",
          "Marrakech": "Marrakech-Safi", "Rabat": "Rabat-Salé-Kénitra"}
CITY_WEIGHT = {"Agadir": 0.8, "Casablanca": 2.0, "Marrakech": 1.2, "Rabat": 1.2}
PRICES = {"Electronics": (500, 8000), "Furniture": (300, 5000),
          "Clothing": (80, 700), "Accessories": (30, 400)}
# Hypothèses de saisonnalité (multiplicateur de demande par catégorie et par mois)
SEASONS = {"Electronics": {9: 1.3, 11: 1.8, 12: 1.5},
           "Furniture": {6: 1.3, 7: 1.4, 8: 1.4},
           "Clothing": {3: 1.4, 4: 1.4, 6: 1.3, 7: 1.5, 8: 1.5, 12: 1.4},
           "Accessories": {7: 1.3, 8: 1.3, 12: 1.6}}

rng = np.random.default_rng(SEED)

#crée les produits, les clients et les magasins.
def make_dimensions():
    category = rng.choice(list(PRICES), N_PRODUCTS)
    price = np.array([rng.uniform(*PRICES[c]) for c in category]).round(2)
    ratio = rng.uniform(0.5, 0.8, N_PRODUCTS)
    ratio[:8] = rng.uniform(0.95, 1.1, 8)  # P001-P008 : marge faible ou négative
    popularity = rng.pareto(2.0, N_PRODUCTS) + 1  # quelques produits très vendus
    products = pd.DataFrame({
        "product_id": [f"P{i:03d}" for i in range(1, N_PRODUCTS + 1)],
        "product_name": [f"{c} item {i}" for i, c in enumerate(category, 1)],
        "category": category,
        "unit_cost_mad": (price * ratio).round(2)})
    customers = pd.DataFrame({
        "customer_id": [f"C{i:04d}" for i in range(1, N_CUSTOMERS + 1)],
        "customer_name": [f"Client {i}" for i in range(1, N_CUSTOMERS + 1)],
        "segment": rng.choice(["Consumer", "Corporate", "Home Office"],
                              N_CUSTOMERS, p=[0.6, 0.25, 0.15]),
        "city": rng.choice(list(CITIES), N_CUSTOMERS)})
    stores = pd.DataFrame([
        {"store_id": f"S{i * 2 + j + 1:02d}", "store_name": f"Atlas {city} {j + 1}",
         "city": city, "region": region}
        for i, (city, region) in enumerate(CITIES.items()) for j in range(2)])
    return products, customers, stores, price, popularity

#crée les commandes puis les lignes de vente.
def make_sales(products, customers, stores, price, popularity) -> pd.DataFrame:
    days = pd.date_range(START, END)
    # volume : croissance de 30 % sur la période + pics en été et en fin d'année
    weight = (1 + 0.3 * np.arange(len(days)) / len(days)) * np.where(
        np.isin(days.month, [7, 8, 11, 12]), 1.4, 1.0)
    activity = rng.pareto(1.5, N_CUSTOMERS) + 1
    store_w = stores["city"].map(CITY_WEIGHT).to_numpy()
    orders = pd.DataFrame({
        "order_id": [f"O{i:06d}" for i in range(1, N_ORDERS + 1)],
        "order_date": np.sort(rng.choice(days.strftime("%Y-%m-%d"), N_ORDERS,
                                         p=weight / weight.sum())),
        "customer_id": rng.choice(customers["customer_id"].to_numpy(), N_ORDERS,
                                  p=activity / activity.sum()),
        "store_id": rng.choice(stores["store_id"].to_numpy(), N_ORDERS,
                               p=store_w / store_w.sum()),
        "status": rng.choice(["completed", "cancelled"], N_ORDERS, p=[0.95, 0.05])})
    # 1 à 6 lignes par commande, toutes avec le même client, date, magasin, statut
    sales = orders.loc[orders.index.repeat(rng.integers(1, 7, N_ORDERS))].reset_index(drop=True)
    n = len(sales)
    months = pd.to_datetime(sales["order_date"]).dt.month.to_numpy()
    idx = np.empty(n, dtype=int)
    for month in range(1, 13):  # produit choisi selon sa popularité et la saison
        rows = np.flatnonzero(months == month)
        w = popularity * np.array([SEASONS[c].get(month, 1.0) for c in products["category"]])
        idx[rows] = rng.choice(N_PRODUCTS, rows.size, p=w / w.sum())
    sales.insert(0, "line_id", [f"L{i:07d}" for i in range(1, n + 1)])
    sales["product_id"] = products["product_id"].to_numpy()[idx]
    sales["quantity"] = rng.integers(1, 6, n)
    sales["unit_price_mad"] = price[idx]
    sales["discount_rate"] = rng.choice([0, 0.05, 0.1, 0.2], n, p=[0.6, 0.2, 0.15, 0.05])
    return sales

#copie les ventes, y glisse des erreurs et calcule les comptes attendus.
def make_dirty(clean: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    n = len(clean)
    dirty = clean.copy()
    groups = rng.choice(n, (8, N_BAD), replace=False)  # lignes toutes différentes
    invalid = {
        "missing_date": ("order_date", None),
        "invalid_quantity": ("quantity", rng.choice([0, -1, -3], N_BAD)),
        "unknown_product": ("product_id", "P999"),
        "unknown_customer": ("customer_id", "C9999"),
        "unknown_store": ("store_id", "S99"),
        "invalid_discount": ("discount_rate", rng.choice([-0.1, 1.5, 2.0], N_BAD)),
    }
    injected = {}
    for rows, (name, (column, value)) in zip(groups, invalid.items()):
        dirty.loc[rows, column] = value
        injected[name] = clean.loc[rows, "line_id"].tolist()
    dups = dirty.loc[groups[6]]                                    # copies exactes
    conflicts = dirty.loc[groups[7]].assign(quantity=lambda d: d["quantity"] + 1)
    injected["exact_duplicates"] = clean.loc[groups[6], "line_id"].tolist()
    injected["conflicting_line_id"] = clean.loc[groups[7], "line_id"].tolist()
    dirty = pd.concat([dirty, dups, conflicts], ignore_index=True)

    # Comptes attendus. Priorité : doublon exact > rejet > annulée > acceptée.
    removed = np.arange(n, n + N_BAD)                              # doublons supprimés
    conflict_rows = np.concatenate([groups[7], np.arange(n + N_BAD, n + 2 * N_BAD)])
    rejected = np.concatenate([groups[:6].ravel(), conflict_rows])
    rest = np.setdiff1d(np.arange(len(dirty)), np.concatenate([removed, rejected]))
    cancelled = int((dirty.loc[rest, "status"] == "cancelled").sum())
    expected = {"raw_lines": len(dirty), "exact_duplicates_removed": N_BAD,
                "rejected": len(rejected), "cancelled": cancelled,
                "accepted": len(rest) - cancelled,
                "rejected_by_reason": {k: N_BAD for k in invalid} | {"conflicting_line_id": 2 * N_BAD}}
    assert (expected["exact_duplicates_removed"] + expected["rejected"]
            + expected["cancelled"] + expected["accepted"]) == len(dirty)
    return dirty, {"seed": SEED,
                   "priority_rule": "duplicate > rejected > cancelled > accepted",
                   "expected_counts": expected, "injected_line_ids": injected}

#écrit la table des clients dans SQLite.
def write_customers(customers: pd.DataFrame) -> None:
    with closing(sqlite3.connect(OUT / "customers.sqlite")) as con:
        con.execute("DROP TABLE IF EXISTS customers")
        con.execute("""CREATE TABLE customers (
                           customer_id   TEXT PRIMARY KEY,
                           customer_name TEXT NOT NULL,
                           segment       TEXT NOT NULL,
                           city          TEXT NOT NULL)""")
        con.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)",
                        customers.itertuples(index=False, name=None))
        con.commit()

#enchaîne tout et écrit les fichiers.
def main() -> None:
    products, customers, stores, price, popularity = make_dimensions()
    clean = make_sales(products, customers, stores, price, popularity)
    assert len(clean) >= 50_000 and clean["order_id"].nunique() >= 15_000
    dirty, manifest = make_dirty(clean)
    for folder, sales in (("clean", clean), ("dirty", dirty)):
        (OUT / folder).mkdir(parents=True, exist_ok=True)
        sales.to_csv(OUT / folder / "sales.csv", index=False)
    products.to_excel(OUT / "products.xlsx", index=False)
    write_customers(customers)
    stores.to_json(OUT / "stores.json", orient="records", force_ascii=False)
    # empreinte du jeu de référence : permet de vérifier qu'il n'a pas été modifié
    manifest["clean_sales_sha256"] = hashlib.sha256(
        (OUT / "clean" / "sales.csv").read_bytes()).hexdigest()
    (OUT / "anomaly_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"propre : {len(clean)} lignes, {clean['order_id'].nunique()} commandes")
    print(f"sale   : {len(dirty)} lignes -> {OUT}")


if __name__ == "__main__":
    main()
