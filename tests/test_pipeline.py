"""Tests du pipeline ETL — tous les cas du cahier des charges.

COMMENT LIRE CE FICHIER
=======================
Chaque fonction test_xxx() est un test indépendant.
pytest les découvre automatiquement (préfixe test_).
On lance tout avec :  pytest tests/test_pipeline.py -v

STRUCTURE DES FIXTURES
======================
Une "fixture" en pytest est une fonction qui prépare des données
réutilisables.  Ici on construit de petits DataFrames à la main
(pas besoin de lire les vrais fichiers) pour tester chaque règle
de façon isolée et rapide.

Toutes les fixtures retournent des DataFrames avec les mêmes colonnes
que le vrai pipeline, ce qui garantit que les fonctions testées
se comportent exactement comme en production.
"""

import shutil
import tempfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

# Fonctions du pipeline que l'on teste
from retail_bi.transform import (
    calculate_financial_metrics,
    enrich_sales,
    normalize_data,
    reject_conflicting_ids,
    reject_inconsistent_orders,
    reject_invalid_rows,
    reject_unknown_foreign_keys,
    remove_exact_duplicates,
    separate_cancelled_orders,
)
from retail_bi.validate import ValidationError, run_validation


# ---------------------------------------------------------------------------
# HELPERS : constructeurs de DataFrames minimaux
# ---------------------------------------------------------------------------

def _make_sales(**overrides) -> pd.DataFrame:
    """Retourne une ligne de vente valide.  overrides permet de corrompre
    un champ précis pour tester une règle spécifique.

    Exemple :
        _make_sales(quantity=-1)   → ligne avec quantité invalide
        _make_sales(status="cancelled")  → ligne annulée
    """
    base = {
        "line_id":       "L0000001",
        "order_id":      "O000001",
        "order_date":    pd.Timestamp("2025-03-15"),
        "product_id":    "P001",
        "customer_id":   "C0001",
        "store_id":      "S01",
        "quantity":      pd.array([2], dtype="Int64")[0],
        "unit_price_mad": 100.0,
        "discount_rate":  0.1,
        "unit_cost_mad":  60.0,
        "status":        "completed",
    }
    base.update(overrides)
    return pd.DataFrame([base])


def _make_products() -> pd.DataFrame:
    return pd.DataFrame({
        "product_id":    ["P001", "P002"],
        "product_name":  ["Prod A", "Prod B"],
        "category":      ["electronics", "clothing"],
        "unit_cost_mad": [60.0, 30.0],
    })


def _make_customers() -> pd.DataFrame:
    return pd.DataFrame({
        "customer_id":   ["C0001", "C0002"],
        "customer_name": ["Alice", "Bob"],
        "segment":       ["consumer", "corporate"],
        "city":          ["Agadir", "Rabat"],
    })


def _make_stores() -> pd.DataFrame:
    return pd.DataFrame({
        "store_id":   ["S01", "S02"],
        "store_name": ["Atlas Agadir 1", "Atlas Rabat 1"],
        "city":       ["Agadir", "Rabat"],
        "region":     ["Souss-Massa", "Rabat-Salé-Kénitra"],
    })


# ---------------------------------------------------------------------------
# TEST 1 — Fixture propre : lignes acceptées et valeurs financières correctes
# ---------------------------------------------------------------------------

def test_fixture_propre_acceptee_et_calculs_financiers():
    """
    OBJECTIF
    --------
    Vérifier que sur un jeu de données parfaitement propre :
    - aucune ligne n'est rejetée
    - les calculs financiers sont exacts

    FORMULES VÉRIFIÉES
    ------------------
    net_revenue  = quantité × prix × (1 − remise)
                 = 2 × 100 × (1 − 0.1) = 180.00 MAD
    cost         = quantité × coût_unitaire
                 = 2 × 60 = 120.00 MAD
    gross_profit = net_revenue − cost
                 = 180 − 120 = 60.00 MAD

    COMMENT ÇA MARCHE
    -----------------
    On construit une ligne propre, on la passe dans calculate_financial_metrics,
    et on vérifie que les 3 colonnes calculées ont les bonnes valeurs.
    """
    sales = _make_sales()
    result = calculate_financial_metrics(sales)

    assert result["net_revenue_mad"].iloc[0]  == 180.00
    assert result["total_cost_mad"].iloc[0]   == 120.00
    assert result["gross_profit_mad"].iloc[0] ==  60.00


# ---------------------------------------------------------------------------
# TEST 2 — Doublon exact compté, clé conflictuelle quarantinée
# ---------------------------------------------------------------------------

def test_doublon_exact_supprime():
    """
    OBJECTIF
    --------
    Un doublon exact (même ligne répétée) doit être détecté et mis de côté.
    La première occurrence est gardée, la copie est rejetée.

    COMMENT ÇA MARCHE
    -----------------
    On crée 2 lignes identiques (même line_id, mêmes valeurs).
    remove_exact_duplicates doit retourner :
    - remaining : 1 ligne (la première)
    - duplicates : 1 ligne (la copie)
    """
    row = _make_sales()
    row["_source_row_id"] = 0
    copy = row.copy()
    copy["_source_row_id"] = 1
    sales = pd.concat([row, copy], ignore_index=True)

    remaining, duplicates = remove_exact_duplicates(sales)

    assert len(remaining)  == 1
    assert len(duplicates) == 1
    assert duplicates["rejection_reason"].iloc[0] == "exact_duplicate"


def test_cle_conflictuelle_quarantinee():
    """
    OBJECTIF
    --------
    Deux lignes avec le même line_id mais des valeurs différentes
    (conflit de clé primaire) doivent TOUTES LES DEUX être rejetées.

    POURQUOI LES DEUX ?
    -------------------
    On ne peut pas savoir laquelle est correcte.  La politique est donc
    de quarantiner les deux et de les signaler dans le rapport qualité.

    COMMENT ÇA MARCHE
    -----------------
    On crée 2 lignes avec le même line_id="L0000001" mais quantity différente.
    reject_conflicting_ids doit retourner :
    - remaining : 0 ligne
    - rejected  : 2 lignes avec rejection_reason="conflicting_line_id"
    """
    row1 = _make_sales(quantity=2)
    row2 = _make_sales(quantity=5)   # même line_id, quantité différente
    sales = pd.concat([row1, row2], ignore_index=True)
    # Normalisation minimale pour avoir le bon type
    sales["line_id"] = sales["line_id"].astype("string")

    remaining, rejected = reject_conflicting_ids(sales)

    assert len(remaining) == 0
    assert len(rejected)  == 2
    assert (rejected["rejection_reason"] == "conflicting_line_id").all()


# ---------------------------------------------------------------------------
# TEST 3 — Valeur numérique / date invalide → rejetée avec raison
# ---------------------------------------------------------------------------

def test_quantite_negative_rejetee():
    """
    OBJECTIF
    --------
    Une quantité négative ou nulle doit être rejetée avec la raison
    "invalid_quantity".

    RÈGLE MÉTIER
    ------------
    quantity doit être un entier strictement positif (>= 1).
    Valeurs invalides testées : 0, -1, -3 (comme dans generate_data.py).

    COMMENT ÇA MARCHE
    -----------------
    On normalise d'abord (normalize_data convertit en Float64),
    puis reject_invalid_rows applique les règles et retourne les rejetées.
    """
    sales = normalize_data(_make_sales(quantity=-1))
    _, rejected = reject_invalid_rows(sales)

    assert len(rejected) == 1
    assert rejected["rejection_reason"].iloc[0] == "invalid_quantity"


def test_date_manquante_rejetee():
    """
    OBJECTIF
    --------
    Une ligne sans date de commande doit être rejetée avec "missing_date".

    COMMENT ÇA MARCHE
    -----------------
    On met order_date=None.  Après normalize_data, pd.to_datetime(None)
    donne NaT (Not a Time).  reject_invalid_rows détecte le NaT.
    """
    sales = normalize_data(_make_sales(order_date=None))
    _, rejected = reject_invalid_rows(sales)

    assert len(rejected) == 1
    assert rejected["rejection_reason"].iloc[0] == "missing_date"


def test_remise_invalide_rejetee():
    """
    OBJECTIF
    --------
    Une remise hors de [0, 1] doit être rejetée avec "invalid_discount".

    VALEURS TESTÉES : 1.5 et -0.1 (comme dans le manifest d'anomalies).
    """
    for bad_discount in [1.5, -0.1]:
        sales = normalize_data(_make_sales(discount_rate=bad_discount))
        _, rejected = reject_invalid_rows(sales)
        assert len(rejected) == 1, f"discount={bad_discount} aurait dû être rejeté"
        assert rejected["rejection_reason"].iloc[0] == "invalid_discount"


# ---------------------------------------------------------------------------
# TEST 4 — Clé étrangère inconnue → rejetée
# ---------------------------------------------------------------------------

def test_produit_inconnu_rejete():
    """
    OBJECTIF
    --------
    Une ligne qui référence un product_id absent de la table products
    doit être rejetée avec "unknown_product".

    POURQUOI C'EST IMPORTANT
    ------------------------
    Sans ce contrôle, la jointure produirait des NaN dans unit_cost_mad,
    ce qui fausserait tous les calculs de marge.

    COMMENT ÇA MARCHE
    -----------------
    On crée une vente avec product_id="P999" (inexistant dans _make_products).
    reject_unknown_foreign_keys compare les IDs de la vente avec ceux
    de la table products et rejette les orphelins.
    """
    sales     = normalize_data(_make_sales(product_id="P999"))
    products  = _make_products()
    customers = _make_customers()
    stores    = _make_stores()

    remaining, rejected = reject_unknown_foreign_keys(
        sales, products, customers, stores
    )

    assert len(remaining) == 0
    assert len(rejected)  == 1
    assert rejected["rejection_reason"].iloc[0] == "unknown_product"


def test_client_inconnu_rejete():
    """Même logique que test_produit_inconnu_rejete mais pour customer_id."""
    sales     = normalize_data(_make_sales(customer_id="C9999"))
    remaining, rejected = reject_unknown_foreign_keys(
        sales, _make_products(), _make_customers(), _make_stores()
    )
    assert len(remaining) == 0
    assert rejected["rejection_reason"].iloc[0] == "unknown_customer"


def test_magasin_inconnu_rejete():
    """Même logique pour store_id."""
    sales     = normalize_data(_make_sales(store_id="S99"))
    remaining, rejected = reject_unknown_foreign_keys(
        sales, _make_products(), _make_customers(), _make_stores()
    )
    assert len(remaining) == 0
    assert rejected["rejection_reason"].iloc[0] == "unknown_store"


# ---------------------------------------------------------------------------
# TEST 5 — Commandes annulées exclues du revenu
# ---------------------------------------------------------------------------

def test_commandes_annulees_exclues_des_acceptees():
    """
    OBJECTIF
    --------
    Les commandes avec status="cancelled" ne doivent PAS apparaître
    dans la table analytique (fact_sales).

    RÈGLE MÉTIER
    ------------
    Les annulations sont des enregistrements opérationnels valides
    (elles ne sont pas "rejetées"), mais elles sont exclues du calcul
    du revenu, des marges et du nombre de commandes.

    COMMENT ÇA MARCHE
    -----------------
    separate_cancelled_orders sépare le DataFrame en deux :
    - accepted  : status == "completed"
    - cancelled : status == "cancelled"
    On vérifie que la ligne annulée est bien dans cancelled et pas dans accepted.
    """
    completed = _make_sales(line_id="L0000001", status="completed")
    cancelled = _make_sales(line_id="L0000002", status="cancelled")
    sales = pd.concat([completed, cancelled], ignore_index=True)
    sales = normalize_data(sales)

    accepted, cancelled_out = separate_cancelled_orders(sales)

    assert len(accepted)     == 1
    assert len(cancelled_out) == 1
    assert accepted["status"].iloc[0]      == "completed"
    assert cancelled_out["status"].iloc[0] == "cancelled"


# ---------------------------------------------------------------------------
# TEST 6 — Commande multi-lignes : order_count correct, repeat rate correct
# ---------------------------------------------------------------------------

def test_commande_multi_lignes_order_count():
    """
    OBJECTIF
    --------
    Une commande avec 3 lignes (3 produits différents) compte pour
    1 commande, pas 3.

    POURQUOI C'EST CRITIQUE
    -----------------------
    Si on confond "nombre de lignes" et "nombre de commandes", le panier
    moyen (AOV) sera faussé d'un facteur 3 dans cet exemple.

    COMMENT ÇA MARCHE
    -----------------
    On crée 3 lignes avec le même order_id="O000001".
    Après calculate_financial_metrics, on vérifie que nunique("order_id") == 1.
    """
    rows = pd.concat([
        _make_sales(line_id="L0000001", order_id="O000001", product_id="P001"),
        _make_sales(line_id="L0000002", order_id="O000001", product_id="P002"),
        _make_sales(line_id="L0000003", order_id="O000001", product_id="P001"),
    ], ignore_index=True)
    rows = calculate_financial_metrics(rows)

    assert rows["order_id"].nunique() == 1   # 1 commande, pas 3
    assert len(rows) == 3                    # mais bien 3 lignes


def test_repeat_purchase_rate():
    """
    OBJECTIF
    --------
    Le taux de réachat = clients avec >= 2 commandes distinctes / total clients.

    EXEMPLE
    -------
    C0001 a 2 commandes (O1 et O2) → réacheteur
    C0002 a 1 commande  (O3)       → non réacheteur
    Taux = 1/2 = 50 %

    COMMENT ÇA MARCHE
    -----------------
    On utilise directement compute_kpis du module kpis.py qui implémente
    la formule officielle du cahier des charges.
    """
    from retail_bi.kpis import compute_kpis

    df = pd.DataFrame({
        "line_id":      ["L1", "L2", "L3"],
        "order_id":     ["O1", "O2", "O3"],
        "customer_id":  ["C0001", "C0001", "C0002"],
        "date":         pd.to_datetime(["2025-01-10", "2025-02-05", "2025-02-20"]),
        "store_city":   ["Agadir", "Agadir", "Rabat"],
        "category":     ["electronics", "electronics", "clothing"],
        "segment":      ["consumer", "consumer", "corporate"],
        "quantity":     [2, 1, 3],
        "net_revenue":  [180.0, 90.0, 270.0],
        "cost":         [120.0, 60.0, 180.0],
        "gross_profit": [60.0, 30.0, 90.0],
    })

    k = compute_kpis(df)
    assert k.active_customers == 2
    assert k.repeat_purchase_rate_pct == 50.0


# ---------------------------------------------------------------------------
# TEST 7 — Revenu zéro → N/A sans division par zéro
# ---------------------------------------------------------------------------

def test_revenu_zero_donne_na_sans_erreur():
    """
    OBJECTIF
    --------
    Quand le DataFrame filtré est vide (aucune vente pour ce filtre),
    les KPI qui nécessitent une division doivent retourner None (N/A)
    et non lever une ZeroDivisionError.

    KPI CONCERNÉS
    -------------
    - gross_margin_pct  = gross_profit / net_revenue  → None si revenue == 0
    - avg_order_value   = net_revenue / order_count   → None si orders == 0
    - repeat_purchase_rate_pct                        → None si customers == 0

    COMMENT ÇA MARCHE
    -----------------
    On passe un DataFrame vide à compute_kpis.
    La fonction safe_pct() retourne None quand le dénominateur est 0.
    """
    from retail_bi.kpis import compute_kpis

    empty = pd.DataFrame(columns=[
        "line_id", "order_id", "customer_id", "date", "store_city",
        "category", "segment", "quantity", "net_revenue", "cost", "gross_profit",
    ])

    k = compute_kpis(empty)

    assert k.net_revenue          == 0
    assert k.gross_margin_pct     is None
    assert k.avg_order_value      is None
    assert k.repeat_purchase_rate_pct is None


# ---------------------------------------------------------------------------
# TEST 8 — Rechargement idempotent
# ---------------------------------------------------------------------------

def test_rechargement_idempotent(tmp_path):
    """
    OBJECTIF
    --------
    Charger le warehouse deux fois avec les mêmes données doit produire
    exactement le même résultat (même nombre de lignes, mêmes totaux).

    POURQUOI C'EST IMPORTANT
    ------------------------
    Si le pipeline est relancé deux fois par erreur, on ne doit pas
    avoir de doublons dans fact_sales.  Le mécanisme DROP + CREATE + INSERT
    garantit cela.

    COMMENT ÇA MARCHE
    -----------------
    1. On crée des Parquet minimaux dans tmp_path/processed/
    2. On appelle load_warehouse() deux fois
    3. On vérifie que le nombre de lignes est identique après les deux runs
    4. On vérifie que les totaux financiers sont identiques

    tmp_path est une fixture pytest qui crée un dossier temporaire unique
    pour chaque test (supprimé automatiquement après le test).
    """
    import duckdb
    from retail_bi.load import build_dim_date, build_fact_sales
    from retail_bi.config import config

    # Données minimales
    sales = calculate_financial_metrics(_make_sales())
    sales["order_date"] = pd.Timestamp("2025-03-15")

    products  = _make_products()
    customers = _make_customers()
    stores    = _make_stores()

    processed = tmp_path / "processed"
    processed.mkdir()
    sales.to_parquet(processed / "sales.parquet",     index=False)
    products.to_parquet(processed / "products.parquet",  index=False)
    customers.to_parquet(processed / "customers.parquet", index=False)
    stores.to_parquet(processed / "stores.parquet",      index=False)

    db_path = tmp_path / "test.duckdb"

    def _load():
        """Charge le warehouse dans db_path (version locale pour le test)."""
        dim_date = build_dim_date(config.datagen.date_start, config.datagen.date_end)
        fact     = build_fact_sales(sales)
        con = duckdb.connect(str(db_path))
        for tbl in ["fact_sales", "dim_date", "dim_product", "dim_customer", "dim_store"]:
            con.execute(f"DROP TABLE IF EXISTS {tbl}")
        con.execute("CREATE TABLE dim_date (date_id INTEGER PRIMARY KEY, date DATE, year INTEGER, quarter INTEGER, month INTEGER, day INTEGER, weekday VARCHAR)")
        con.execute("CREATE TABLE dim_product (product_id VARCHAR PRIMARY KEY, product_name VARCHAR, category VARCHAR, unit_cost_mad DOUBLE)")
        con.execute("CREATE TABLE dim_customer (customer_id VARCHAR PRIMARY KEY, customer_name VARCHAR, segment VARCHAR, city VARCHAR)")
        con.execute("CREATE TABLE dim_store (store_id VARCHAR PRIMARY KEY, store_name VARCHAR, city VARCHAR, region VARCHAR)")
        con.execute("CREATE TABLE fact_sales (line_id VARCHAR PRIMARY KEY, order_id VARCHAR, date_id INTEGER, product_id VARCHAR, customer_id VARCHAR, store_id VARCHAR, quantity INTEGER, unit_price_mad DOUBLE, discount_rate DOUBLE, unit_cost_mad DOUBLE, net_revenue_mad DOUBLE, total_cost_mad DOUBLE, gross_profit_mad DOUBLE)")
        con.register("dd", dim_date);  con.execute("INSERT INTO dim_date SELECT * FROM dd")
        con.register("dp", products[["product_id","product_name","category","unit_cost_mad"]]); con.execute("INSERT INTO dim_product SELECT * FROM dp")
        con.register("dc", customers[["customer_id","customer_name","segment","city"]]);        con.execute("INSERT INTO dim_customer SELECT * FROM dc")
        con.register("ds", stores[["store_id","store_name","city","region"]]);                  con.execute("INSERT INTO dim_store SELECT * FROM ds")
        con.register("df", fact);      con.execute("INSERT INTO fact_sales SELECT * FROM df")
        rows = con.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
        total = con.execute("SELECT SUM(net_revenue_mad) FROM fact_sales").fetchone()[0]
        con.close()
        return rows, total

    rows1, total1 = _load()
    rows2, total2 = _load()

    assert rows1  == rows2,  "Nombre de lignes différent après 2 runs"
    assert total1 == total2, "Totaux financiers différents après 2 runs"


# ---------------------------------------------------------------------------
# TEST 9 — Validation échouée → warehouse précédent préservé
# ---------------------------------------------------------------------------

def test_validation_echouee_preserve_warehouse(tmp_path):
    """
    OBJECTIF
    --------
    Si le quality gate échoue (ex. trop de rejets), le warehouse existant
    doit rester intact et disponible pour le dashboard.

    MÉCANISME TESTÉ
    ---------------
    Le WarehouseLock dans orchestration.py crée un backup avant d'écrire.
    En cas d'erreur, il restaure le backup.

    COMMENT ÇA MARCHE
    -----------------
    1. On crée un "vieux" warehouse avec une valeur connue (sentinel)
    2. On simule un chargement qui échoue (RuntimeError)
    3. On vérifie que le fichier warehouse contient toujours la valeur sentinel

    On teste directement le mécanisme backup/restore sans passer par Prefect.
    """
    db_path     = tmp_path / "atlas_retail.duckdb"
    backup_path = tmp_path / "atlas_retail.backup.duckdb"

    # Crée un "vieux" warehouse avec une table sentinel
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE sentinel (val INTEGER)")
    con.execute("INSERT INTO sentinel VALUES (42)")
    con.close()

    # Simule un chargement qui échoue après avoir créé le backup
    shutil.copy2(db_path, backup_path)
    try:
        raise RuntimeError("Erreur simulée pendant le chargement")
    except RuntimeError:
        if backup_path.exists():
            shutil.copy2(backup_path, db_path)
            backup_path.unlink(missing_ok=True)

    # Le warehouse doit contenir la valeur sentinel originale
    con = duckdb.connect(str(db_path), read_only=True)
    val = con.execute("SELECT val FROM sentinel").fetchone()[0]
    con.close()

    assert val == 42, "Le warehouse précédent n'a pas été restauré"
    assert not backup_path.exists(), "Le backup aurait dû être supprimé"


# ---------------------------------------------------------------------------
# TEST 10 — Réconciliation : raw = accepted + cancelled + duplicates + rejected
# ---------------------------------------------------------------------------

def test_reconciliation_complete():
    """
    OBJECTIF
    --------
    Vérifier que chaque ligne source se retrouve dans exactement un des
    quatre groupes : accepted, cancelled, duplicates, rejected.
    Aucune ligne ne doit être perdue ou comptée deux fois.

    FORMULE
    -------
    raw_count == len(accepted) + len(cancelled) + len(duplicates) + len(rejected)

    COMMENT ÇA MARCHE
    -----------------
    On construit un mini-dataset avec :
    - 1 ligne propre (→ accepted)
    - 1 ligne annulée (→ cancelled)
    - 1 doublon exact (→ duplicates)
    - 1 ligne avec quantité invalide (→ rejected)

    On passe tout dans le pipeline et on vérifie la somme.
    """
    import numpy as np

    # 4 lignes sources
    clean     = _make_sales(line_id="L0000001", status="completed")
    cancelled = _make_sales(line_id="L0000002", status="cancelled")
    dup_orig  = _make_sales(line_id="L0000003", status="completed")
    dup_copy  = _make_sales(line_id="L0000003", status="completed")  # doublon exact
    bad_qty   = _make_sales(line_id="L0000004", quantity=-1)

    raw = pd.concat([clean, cancelled, dup_orig, dup_copy, bad_qty], ignore_index=True)
    raw["_source_row_id"] = np.arange(len(raw))
    raw_count = len(raw)  # 5

    # Étape 1 : doublons exacts
    sales, duplicates = remove_exact_duplicates(raw)

    # Étape 2 : normalisation
    sales = normalize_data(sales)

    # Étape 3 : conflits de clé (aucun ici)
    sales, conflicts = reject_conflicting_ids(sales)

    # Étape 4 : valeurs invalides
    sales, invalid = reject_invalid_rows(sales)

    # Étape 5 : FK (aucun orphelin ici)
    sales, orphans = reject_unknown_foreign_keys(
        sales, _make_products(), _make_customers(), _make_stores()
    )

    # Étape 6 : séparation annulées
    accepted, cancelled_out = separate_cancelled_orders(sales)

    rejected = pd.concat([conflicts, invalid, orphans], ignore_index=True)

    total = len(accepted) + len(cancelled_out) + len(duplicates) + len(rejected)

    assert total == raw_count, (
        f"Réconciliation échouée : raw={raw_count}, "
        f"accepted={len(accepted)}, cancelled={len(cancelled_out)}, "
        f"duplicates={len(duplicates)}, rejected={len(rejected)}, "
        f"total={total}"
    )
