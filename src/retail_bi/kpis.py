"""Indicateurs (KPI) et opérations OLAP, indépendants de Streamlit.

Règle d'or : chaque KPI est recalculé sur les lignes filtrées de fact_sales,
jamais à partir d'agrégats précalculés. Une valeur None signifie « N/A »
(division par zéro évitée), conformément aux définitions du sujet.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from retail_bi.config import config

# Toutes les lignes de vente, enrichies avec leurs dimensions.
# La ville du magasin (store_city) et la ville du client (customer_city) restent distinctes.
SALES_QUERY = """
SELECT f.line_id, f.order_id, f.customer_id, f.product_id, f.store_id,
       d.date, d.year, d.quarter, d.month,
       p.product_name, p.category,
       c.customer_name, c.segment, c.city AS customer_city,
       s.store_name, s.city AS store_city, s.region,
       f.quantity, f.unit_price_mad, f.discount_rate, f.unit_cost_mad,
       f.net_revenue_mad AS net_revenue, f.total_cost_mad AS cost, f.gross_profit_mad AS gross_profit
FROM fact_sales f
JOIN dim_date d     USING (date_id)
JOIN dim_product p  USING (product_id)
JOIN dim_customer c USING (customer_id)
JOIN dim_store s    USING (store_id)
"""

MONEY = ["unit_price_mad", "unit_cost_mad", "net_revenue", "cost", "gross_profit"]
# Aliases: net_revenue_mad→net_revenue, total_cost_mad→cost, gross_profit_mad→gross_profit


@dataclass(frozen=True)
class Filters:
    """Filtres globaux. None = pas de filtre sur cette dimension."""
    start: pd.Timestamp | None = None
    end: pd.Timestamp | None = None
    store_cities: tuple[str, ...] | None = None
    categories: tuple[str, ...] | None = None
    segments: tuple[str, ...] | None = None


@dataclass(frozen=True)
class KpiSummary:
    """Les indicateurs de la section 05. None = N/A."""
    net_revenue: float
    cogs: float
    gross_profit: float
    gross_margin_pct: float | None
    order_count: int
    avg_order_value: float | None
    units_sold: int
    active_customers: int
    repeat_purchase_rate_pct: float | None


# --------------------------------------------------------------------------
# Lecture et filtrage
# --------------------------------------------------------------------------
def load_sales(db_path: Path | None = None) -> pd.DataFrame:
    """Lit fact_sales + dimensions en lecture seule, puis ferme la connexion."""
    db_path = db_path or config.paths.warehouse_db
    with duckdb.connect(str(db_path), read_only=True) as con:
        df = con.execute(SALES_QUERY).df()
    df["date"] = pd.to_datetime(df["date"])
    df[MONEY] = df[MONEY].astype(float)
    return df


def apply_filters(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    """Applique tous les filtres en une fois (masque booléen vectorisé)."""
    mask = pd.Series(True, index=df.index)
    if f.start is not None:
        mask &= df["date"] >= pd.Timestamp(f.start)
    if f.end is not None:
        mask &= df["date"] <= pd.Timestamp(f.end)
    for column, wanted in (("store_city", f.store_cities),
                           ("category", f.categories),
                           ("segment", f.segments)):
        if wanted:
            mask &= df[column].str.casefold().isin([w.casefold() for w in wanted])
    return df[mask]


# --------------------------------------------------------------------------
# KPI
# --------------------------------------------------------------------------
def period_filters(year: int, month: int | None = None,
                   base: Filters = Filters()) -> Filters:
    """Filtre par année, ou par mois d'une année. Garde les autres filtres."""
    start = pd.Timestamp(year=year, month=month or 1, day=1)
    end = start + (pd.offsets.MonthEnd(0) if month else pd.offsets.YearEnd(0))
    end = min(end, pd.Timestamp(config.datagen.date_end))
    return replace(base, start=start, end=end)


def safe_pct(num: float, den: float) -> float | None:
    """100 x num / den, ou None (N/A) si le dénominateur est nul."""
    return None if den == 0 else round(100 * num / den, 2)


def customer_stats(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Clients actifs et taux de réachat (%) pour chaque groupe."""
    orders = df.groupby(by + ["customer_id"], as_index=False)["order_id"].nunique()
    orders["repeat"] = orders["order_id"] >= 2
    out = (orders.groupby(by, as_index=False)
                 .agg(active_customers=("customer_id", "size"),
                      repeat_purchase_rate_pct=("repeat", "mean")))
    out["repeat_purchase_rate_pct"] = (
        100 * out["repeat_purchase_rate_pct"].astype(float)).round(2)
    return out


def compute_kpis(df: pd.DataFrame) -> KpiSummary:
    """Calcule tous les KPI sur la population filtrée.

    Effet des filtres : avec un filtre produit ou catégorie, une commande ne
    compte que ses lignes retenues. Le panier moyen devient alors le montant
    moyen dépensé par commande dans cette sélection, pas le ticket complet.
    """
    revenue = round(float(df["net_revenue"].sum()), 2)
    cogs = round(float(df["cost"].sum()), 2)
    orders = int(df["order_id"].nunique())          # commandes distinctes, pas lignes
    customers = int(df["customer_id"].nunique())
    orders_per_customer = df.groupby("customer_id")["order_id"].nunique()
    repeaters = int((orders_per_customer >= 2).sum())
    return KpiSummary(
        net_revenue=revenue,
        cogs=cogs,
        gross_profit=round(revenue - cogs, 2),
        gross_margin_pct=safe_pct(revenue - cogs, revenue),
        order_count=orders,
        avg_order_value=None if orders == 0 else round(revenue / orders, 2),
        units_sold=int(df["quantity"].sum()),
        active_customers=customers,
        repeat_purchase_rate_pct=safe_pct(repeaters, customers),
    )


# --------------------------------------------------------------------------
# Séries temporelles
# --------------------------------------------------------------------------
def monthly_series(df: pd.DataFrame, f: Filters = Filters()) -> pd.DataFrame:
    """Série mensuelle continue. Passer les ventes NON filtrées par date.

    Mois sans vente = 0 (vérifié). NaN = N/A. is_partial = mois incomplet.
    La croissance compare au mois calendaire précédent, même hors filtre de dates.
    """
    data_start = pd.Timestamp(config.datagen.date_start)
    data_end = pd.Timestamp(config.datagen.date_end)
    start = pd.Timestamp(f.start) if f.start is not None else data_start
    end = pd.Timestamp(f.end) if f.end is not None else data_end
    months = pd.period_range(start, end, freq="M")
    if len(months) == 0:
        return pd.DataFrame(columns=["month", "net_revenue", "gross_profit", "order_count",
                                     "avg_order_value", "active_customers",
                                     "repeat_purchase_rate_pct", "growth_pct", "is_partial"])

    selected = apply_filters(df, f)
    selected = selected.assign(month=selected["date"].dt.to_period("M"))
    grouped = (selected.groupby("month")
                       .agg(net_revenue=("net_revenue", "sum"),
                            gross_profit=("gross_profit", "sum"),
                            order_count=("order_id", "nunique")))
    out = grouped.reindex(months, fill_value=0).rename_axis("month").reset_index()
    out[["net_revenue", "gross_profit"]] = out[["net_revenue", "gross_profit"]].round(2)
    out["avg_order_value"] = (out["net_revenue"]
                              / out["order_count"].replace(0, np.nan)).round(2)

    customers = customer_stats(selected, ["month"]).set_index("month").reindex(months)
    out["active_customers"] = customers["active_customers"].fillna(0).astype(int).to_numpy()
    out["repeat_purchase_rate_pct"] = customers["repeat_purchase_rate_pct"].to_numpy()

    base = apply_filters(df, replace(f, start=None, end=None))
    revenue = base.groupby(base["date"].dt.to_period("M"))["net_revenue"].sum()
    prev = revenue.reindex(months - 1, fill_value=0).round(2).replace(0, np.nan).to_numpy()
    out["growth_pct"] = (100 * (out["net_revenue"] - prev) / prev).round(2)
    out["is_partial"] = (out["month"].dt.start_time < start) | (
        out["month"].dt.end_time.dt.normalize() > end)

    # "ventes" / "zero_verifie" (couvert, aucune vente) / "manquant" (hors données)
    covered = ((out["month"] >= data_start.to_period("M"))
               & (out["month"] <= data_end.to_period("M")))
    out["data_status"] = np.where(
        ~covered, "manquant",
        np.where(out["order_count"] > 0, "ventes", "zero_verifie"))
    values = ["net_revenue", "gross_profit", "order_count", "active_customers", "growth_pct"]
    out[values] = out[values].astype(float)
    out.loc[~covered, values] = np.nan
    return out


def rollup(df: pd.DataFrame, level: str = "quarter") -> pd.DataFrame:
    """Roll-up : month -> quarter -> year."""
    keys = {"month": ["year", "quarter", "month"], "quarter": ["year", "quarter"],
            "year": ["year"]}[level]
    return (df.groupby(keys, as_index=False)
              .agg(net_revenue=("net_revenue", "sum"),
                   gross_profit=("gross_profit", "sum"),
                   order_count=("order_id", "nunique"))
              .round(2))


# --------------------------------------------------------------------------
# OLAP : drill-down, pivot, classements
# --------------------------------------------------------------------------
def breakdown(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Revenu, marge et taux de marge par niveau.

    Drill-down : by=["category"] puis by=["category", "product_name"] ;
    by=["region"] puis by=["region", "store_name"].
    """
    out = (df.groupby(by, as_index=False)
             .agg(net_revenue=("net_revenue", "sum"),
                  gross_profit=("gross_profit", "sum"),
                  units_sold=("quantity", "sum"),
                  order_count=("order_id", "nunique")))
    out["gross_margin_pct"] = np.where(
        out["net_revenue"] == 0, np.nan,
        100 * out["gross_profit"] / out["net_revenue"].replace(0, np.nan))
    out = out.merge(customer_stats(df, by), on=by, how="left")
    return out.round(2).sort_values("net_revenue", ascending=False, ignore_index=True)


def top_n(df: pd.DataFrame, by: str = "product_name",
          metric: str = "net_revenue", n: int = 10) -> pd.DataFrame:
    """Classement des produits / magasins / clients par revenu ou marge."""
    keys = ["customer_id", "customer_name"] if by == "customer_name" else [by]
    return breakdown(df, keys).nlargest(n, metric).reset_index(drop=True)


def pivot_city_category(df: pd.DataFrame) -> pd.DataFrame:
    """Matrice revenu : ville du magasin x catégorie, avec totaux."""
    return pd.pivot_table(df, values="net_revenue", index="store_city",
                          columns="category", aggfunc="sum", fill_value=0,
                          margins=True, margins_name="Total").round(2)


def low_margin_products(df: pd.DataFrame, max_margin_pct: float | None = None) -> pd.DataFrame:
    """Produits vendus en volume mais avec une marge faible ou négative."""
    if max_margin_pct is None:
        max_margin_pct = getattr(config.quality, "low_margin_pct", 10.0)
    products = breakdown(df, ["category", "product_name"])
    median_units = products["units_sold"].median()
    flagged = products[(products["gross_margin_pct"] < max_margin_pct)
                       & (products["units_sold"] >= median_units)]
    return flagged.sort_values("units_sold", ascending=False, ignore_index=True)


# --------------------------------------------------------------------------
# Comparaison avec la période précédente
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class PeriodComparison:
    """KPI de la période choisie et de la période précédente de même durée."""
    current: KpiSummary
    previous: KpiSummary
    previous_start: pd.Timestamp
    previous_end: pd.Timestamp
    previous_is_complete: bool          # False si elle déborde avant le début des données
    revenue_change_pct: float | None    # None = N/A (pas de revenu avant)


def previous_period(f: Filters) -> Filters:
    """Même durée, juste avant, avec les mêmes autres filtres.

    Exemple : 1 mars - 31 mai 2026 (92 jours) -> 29 nov 2025 - 28 fév 2026.
    """
    start = pd.Timestamp(f.start) if f.start is not None else pd.Timestamp(config.datagen.date_start)
    end = pd.Timestamp(f.end) if f.end is not None else pd.Timestamp(config.datagen.date_end)
    data_end = pd.Timestamp(config.datagen.date_end)
    if start.is_month_start and end == start + pd.offsets.MonthEnd(0):
        previous_start = start - pd.DateOffset(months=1)
        return replace(f, start=previous_start, end=start - pd.Timedelta(days=1))
    if start.month == 1 and start.day == 1 and end == min(start + pd.offsets.YearEnd(0), data_end):
        return replace(f, start=start - pd.DateOffset(years=1), end=end - pd.DateOffset(years=1))
    length = end - start
    prev_end = start - pd.Timedelta(days=1)
    return replace(f, start=prev_end - length, end=prev_end)


def compare_with_previous(df: pd.DataFrame, f: Filters) -> PeriodComparison:
    """Calcule les KPI de la période filtrée et de la période précédente."""
    prev = previous_period(f)
    current = compute_kpis(apply_filters(df, f))
    previous = compute_kpis(apply_filters(df, prev))
    change = (None if previous.net_revenue == 0
              else round(100 * (current.net_revenue - previous.net_revenue)
                         / previous.net_revenue, 2))
    return PeriodComparison(
        current=current,
        previous=previous,
        previous_start=prev.start,
        previous_end=prev.end,
        previous_is_complete=prev.start >= pd.Timestamp(config.datagen.date_start),
        revenue_change_pct=change,
    )