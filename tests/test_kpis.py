"""Tests du module KPI sur un petit jeu calculé à la main."""
import pandas as pd

import pytest

from retail_bi.config import config
from retail_bi.kpis import (Filters, apply_filters, compare_with_previous,
                            compute_kpis, load_sales, monthly_series,
                            pivot_city_category, previous_period)


from retail_bi.kpis import breakdown, low_margin_products, rollup, top_n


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


def test_periode_precedente_d_un_mois():
    f = Filters(start=pd.Timestamp("2025-02-01"), end=pd.Timestamp("2025-02-28"))
    p = previous_period(f)
    assert p.start == pd.Timestamp("2025-01-01")
    assert p.end == pd.Timestamp("2025-01-31")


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
    raw = pd.read_csv(config.paths.source / "dirty" / "sales.csv")
    status = raw["status"].astype(str).str.strip().str.lower()
    cancelled = set(raw.loc[status == "cancelled", "order_id"].astype(str).str.strip().str.upper())
    assert cancelled
    assert cancelled.isdisjoint(load_sales()["order_id"].str.upper())


def test_filtre_sans_majuscules():
    f = Filters(store_cities=("agadir",), categories=("ELECTRONICS",))
    assert compute_kpis(apply_filters(sales(), f)).net_revenue == 300.0


def test_filtre_segment_et_dates():
    f = Filters(start=pd.Timestamp("2025-02-01"), end=pd.Timestamp("2025-02-28"),
                segments=("Corporate",))
    k = compute_kpis(apply_filters(sales(), f))
    assert k.net_revenue == 300.0
    assert k.order_count == 1


def test_filtre_plusieurs_valeurs():
    f = Filters(store_cities=("Agadir", "Rabat"), categories=("Clothing",))
    assert compute_kpis(apply_filters(sales(), f)).net_revenue == 50.0


def test_indicateurs_par_mois():
    f = Filters(start=pd.Timestamp("2025-01-01"), end=pd.Timestamp("2025-03-31"))
    s = monthly_series(sales(), f)
    assert list(s["avg_order_value"].iloc[:2]) == [250.0, 200.0]
    assert list(s["active_customers"]) == [1, 2, 0]
    assert pd.isna(s["avg_order_value"].iloc[2])


def test_croissance_mois_precedent_hors_filtre():
    f = Filters(start=pd.Timestamp("2025-02-01"), end=pd.Timestamp("2025-02-28"))
    assert list(monthly_series(sales(), f)["growth_pct"]) == [60.0]


def test_rollup():
    df = sales().assign(year=2025, quarter=1, month=[1, 1, 2, 2])
    assert list(rollup(df, "month")["net_revenue"]) == [250.0, 400.0]
    assert list(rollup(df, "year")["net_revenue"]) == [650.0]


def test_drill_down():
    b = breakdown(sales(), ["category"]).set_index("category")
    assert b["net_revenue"].sum() == 650.0
    assert b.loc["Electronics", "active_customers"] == 2
    assert b.loc["Electronics", "repeat_purchase_rate_pct"] == 50.0


def test_top_clients_de_meme_nom():
    t = top_n(sales().assign(customer_name="X"), "customer_name")
    assert list(t["net_revenue"]) == [350.0, 300.0]


def test_faible_marge():
    df = sales().assign(product_name=["A", "B", "C", "D"],
                        gross_profit=[50.0, 30.0, 25.0, -10.0])
    assert list(low_margin_products(df)["product_name"]) == ["D"]


def test_filtre_par_mois_et_par_annee():
    from retail_bi.kpis import period_filters
    month = period_filters(2025, 2)
    assert (month.start, month.end) == (pd.Timestamp("2025-02-01"), pd.Timestamp("2025-02-28"))
    assert compute_kpis(apply_filters(sales(), month)).net_revenue == 400.0
    year = period_filters(2025)
    assert compute_kpis(apply_filters(sales(), year)).net_revenue == 650.0


def test_annee_comparee_a_la_meme_periode_de_l_annee_precedente():
    from retail_bi.kpis import period_filters
    p = previous_period(period_filters(2026))       # données jusqu'au 30 novembre 2026
    assert (p.start, p.end) == (pd.Timestamp("2025-01-01"), pd.Timestamp("2025-11-30"))


def test_periode_libre_garde_la_meme_duree():
    f = Filters(start=pd.Timestamp("2025-02-10"), end=pd.Timestamp("2025-02-19"))
    p = previous_period(f)
    assert (p.start, p.end) == (pd.Timestamp("2025-01-31"), pd.Timestamp("2025-02-09"))


def test_mois_manquant_different_d_un_zero_verifie():
    f = Filters(start=pd.Timestamp("2024-12-01"), end=pd.Timestamp("2025-03-31"))
    s = monthly_series(sales(), f)
    assert list(s["data_status"]) == ["manquant", "ventes", "ventes", "zero_verifie"]
    assert pd.isna(s["net_revenue"].iloc[0])      # hors données : inconnu, pas 0
    assert s["net_revenue"].iloc[3] == 0          # mars : zéro vérifié
