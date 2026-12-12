"""Tests du module KPI sur un petit jeu calculé à la main."""
import pandas as pd

import pytest

from retail_bi.config import config
from retail_bi.kpis import (Filters, apply_filters, compare_with_previous,
                            compute_kpis, load_sales, monthly_series,
                            pivot_city_category, previous_period)


def sales() -> pd.DataFrame:
    """3 commandes, 4 lignes. C1 a 2 commandes (réachat), C2 une seule."""
    return pd.DataFrame({
        "line_id": ["L1", "L2", "L3", "L4"],
        "order_id": ["O1", "O1", "O2", "O3"],          # O1 a deux lignes
        "customer_id": ["C1", "C1", "C1", "C2"],
        "date": pd.to_datetime(["2025-01-10", "2025-01-10", "2025-02-05", "2025-02-20"]),
        "store_city": ["Agadir", "Agadir", "Agadir", "Rabat"],
        "category": ["Electronics", "Clothing", "Electronics", "Electronics"],
        "segment": ["Consumer", "Consumer", "Consumer", "Corporate"],
        "quantity": [2, 1, 1, 3],
        "net_revenue": [200.0, 50.0, 100.0, 300.0],
        "cost": [150.0, 20.0, 75.0, 240.0],
        "gross_profit": [50.0, 30.0, 25.0, 60.0],
    })


def test_kpis_globaux():
    k = compute_kpis(sales())
    assert k.net_revenue == 650.0
    assert k.gross_profit == 165.0
    assert k.gross_margin_pct == round(100 * 165 / 650, 2)
    assert k.order_count == 3                 # commandes distinctes, pas 4 lignes
    assert k.avg_order_value == round(650 / 3, 2)
    assert k.units_sold == 7
    assert k.active_customers == 2
    assert k.repeat_purchase_rate_pct == 50.0  # C1 sur 2 clients


def test_filtre_agadir_electronics():
    f = Filters(store_cities=("Agadir",), categories=("Electronics",))
    k = compute_kpis(apply_filters(sales(), f))
    assert k.net_revenue == 300.0             # L1 + L3
    assert k.order_count == 2
    assert k.repeat_purchase_rate_pct == 100.0


def test_filtre_vide_donne_na_sans_erreur():
    k = compute_kpis(apply_filters(sales(), Filters(store_cities=("Tanger",))))
    assert k.net_revenue == 0
    assert k.gross_margin_pct is None
    assert k.avg_order_value is None
    assert k.repeat_purchase_rate_pct is None


def test_serie_mensuelle_et_croissance():
    f = Filters(start=pd.Timestamp("2025-01-01"), end=pd.Timestamp("2025-03-31"))
    s = monthly_series(sales(), f)
    assert list(s["net_revenue"]) == [250.0, 400.0, 0.0]   # mars : zéro vérifié
    assert pd.isna(s["growth_pct"].iloc[0])                 # pas de mois précédent
    assert s["growth_pct"].iloc[1] == 60.0                  # (400 - 250) / 250
    assert s["growth_pct"].iloc[2] == -100.0
    assert not s["is_partial"].any()


def test_mois_partiel_signale():
    f = Filters(start=pd.Timestamp("2025-01-15"), end=pd.Timestamp("2025-02-28"))
    s = monthly_series(apply_filters(sales(), f), f)
    assert list(s["is_partial"]) == [True, False]


def test_pivot_totaux():
    p = pivot_city_category(sales())
    assert p.loc["Total", "Total"] == 650.0
    assert p.loc["Agadir", "Electronics"] == 300.0


def test_periode_precedente_meme_duree():
    f = Filters(start=pd.Timestamp("2025-02-01"), end=pd.Timestamp("2025-02-28"))
    p = previous_period(f)
    assert p.start == pd.Timestamp("2025-01-04")
    assert p.end == pd.Timestamp("2025-01-31")
    assert (p.end - p.start) == (f.end - f.start)


def test_comparaison_avec_periode_precedente():
    f = Filters(start=pd.Timestamp("2025-02-01"), end=pd.Timestamp("2025-02-28"))
    c = compare_with_previous(sales(), f)
    assert c.current.net_revenue == 400.0     # L3 + L4 en février
    assert c.previous.net_revenue == 250.0    # L1 + L2 le 10 janvier
    assert c.revenue_change_pct == 60.0
    assert c.previous_is_complete


def test_comparaison_sans_historique_donne_na():
    f = Filters(start=pd.Timestamp("2025-01-01"), end=pd.Timestamp("2025-01-31"))
    c = compare_with_previous(sales(), f)
    assert c.previous.net_revenue == 0
    assert c.revenue_change_pct is None       # pas de division par zéro
    assert not c.previous_is_complete         # décembre 2024 hors des données


@pytest.mark.skipif(not config.paths.warehouse_db.exists(),
                    reason="entrepôt pas encore construit")
def test_commandes_annulees_absentes_des_kpi():
    raw = pd.read_csv(config.paths.sales_csv)
    cancelled = set(raw.loc[raw["status"] == "cancelled", "order_id"])
    completed = raw[raw["status"] == "completed"]
    df = load_sales()
    assert cancelled.isdisjoint(df["order_id"])
    assert compute_kpis(df).order_count == completed["order_id"].nunique()