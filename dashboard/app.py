"""Atlas Retail BI : dashboard Streamlit en 5 pages, propulsé par retail_bi.kpis."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from retail_bi.config import config
from retail_bi.kpis import (
    Filters,
    apply_filters,
    breakdown,
    compare_with_previous,
    compute_kpis,
    load_sales,
    low_margin_products,
    monthly_series,
    period_filters,
    pivot_city_category,
    rollup,
    top_n,
)

DB_PATH = Path(config.paths.warehouse_db)
QUALITY_DIR = ROOT / "data" / "processed" / "quality"

st.set_page_config(page_title="Atlas Retail BI", layout="wide")
st.title("Atlas Retail : tableau de bord")
st.markdown("""
<style>
[data-testid="stMetric"] {
    background: #dbeafe;
    border-left: 6px solid #1d4ed8;
    border-radius: 12px;
    padding: 16px 20px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.08);
}
[data-testid="stColumn"]:nth-of-type(2) [data-testid="stMetric"] {
    background: #fef3c7;
    border-left-color: #d97706;
}
[data-testid="stColumn"]:nth-of-type(3) [data-testid="stMetric"] {
    background: #dcfce7;
    border-left-color: #047857;
}
[data-testid="stMetricLabel"] p {
    color: #334155;
    font-size: 14px;
}
[data-testid="stMetricValue"] {
    color: #0f172a;
    font-size: 28px;
    font-weight: 700;
}
</style>
""", unsafe_allow_html=True)

COLORS = {"revenue": "#1d4ed8", "profit": "#047857", "cogs": "#d97706"}
LABELS = {
    "net_revenue": "Revenu net (MAD)",
    "cogs": "Coût des ventes / COGS (MAD)",
    "cost": "Coût (MAD)",
    "gross_profit": "Profit brut (MAD)",
    "gross_margin_pct": "Marge brute (%)",
    "order_count": "Commandes",
    "avg_order_value": "Panier moyen (MAD)",
    "units_sold": "Unités vendues",
    "quantity": "Quantité",
    "active_customers": "Clients actifs",
    "repeat_purchase_rate_pct": "Taux de réachat (%)",
    "growth_pct": "Croissance vs mois préc. (%)",
    "store_city": "Ville du magasin",
    "customer_city": "Ville de résidence",
    "category": "Catégorie",
    "product_name": "Produit",
    "segment": "Segment",
    "customer_name": "Client",
    "store_name": "Magasin",
    "region": "Région",
    "month_str": "Mois",
}


# ---------- Chargement avec cache ----------
@st.cache_data(show_spinner="Chargement des données...")
def _load(db_mtime: float) -> pd.DataFrame:
    return load_sales(DB_PATH)


def get_sales() -> pd.DataFrame:
    if not DB_PATH.exists():
        st.error(f"Entrepôt introuvable : {DB_PATH}. Lancez d'abord le pipeline ETL.")
        st.stop()
    return _load(DB_PATH.stat().st_mtime)


# ---------- Fonctions de formatage ----------
def fmt_mad(x) -> str:
    return "N/A" if x is None or pd.isna(x) else f"{x:,.0f} MAD"


def fmt_pct(x) -> str:
    return "N/A" if x is None or pd.isna(x) else f"{x:.2f} %"


def fmt_int(x) -> str:
    return "N/A" if x is None or pd.isna(x) else f"{int(x):,}"


def delta_pct(cur, prev) -> str | None:
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev) or prev == 0:
        return None
    return f"{100 * (cur - prev) / prev:+.1f} % vs période préc."


def delta_pt(cur, prev) -> str | None:
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev):
        return None
    return f"{cur - prev:+.2f} pt vs période préc."


# ---------- Données ----------
df = get_sales()

# ---------- Filtres globaux ----------
FILTER_KEYS = (
    "f_mode",
    "f_dates",
    "f_year",
    "f_month",
    "f_cities",
    "f_cats",
    "f_segs",
)


def reset_filters() -> None:
    for k in FILTER_KEYS:
        st.session_state.pop(k, None)


st.sidebar.header("Filtres")
min_d, max_d = df["date"].min().date(), df["date"].max().date()
years = sorted(df["year"].unique())

period_mode = st.sidebar.radio(
    "Mode de période",
    ["Plage libre", "Par année", "Par mois"],
    horizontal=True,
    key="f_mode",
)

cities = st.sidebar.multiselect(
    "Ville du magasin", sorted(df["store_city"].unique()), key="f_cities"
)
cats = st.sidebar.multiselect(
    "Catégorie", sorted(df["category"].unique()), key="f_cats"
)
segs = st.sidebar.multiselect(
    "Segment client", sorted(df["segment"].unique()), key="f_segs"
)

base_filters = Filters(
    store_cities=tuple(cities) if cities else None,
    categories=tuple(cats) if cats else None,
    segments=tuple(segs) if segs else None,
)

if period_mode == "Plage libre":
    date_range = st.sidebar.date_input(
        "Période", (min_d, max_d), min_value=min_d, max_value=max_d, key="f_dates"
    )
    if len(date_range) == 2:
        start, end = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1])
    else:
        start, end = pd.Timestamp(min_d), pd.Timestamp(max_d)
    f = Filters(
        start=start,
        end=end,
        store_cities=base_filters.store_cities,
        categories=base_filters.categories,
        segments=base_filters.segments,
    )
elif period_mode == "Par année":
    sel_year = st.sidebar.selectbox("Année", years, index=len(years) - 1, key="f_year")
    f = period_filters(int(sel_year), None, base=base_filters)
else:
    sel_year = st.sidebar.selectbox("Année", years, index=len(years) - 1, key="f_year")
    avail_months = sorted(df.loc[df["year"] == sel_year, "month"].unique())
    sel_month = st.sidebar.selectbox(
        "Mois", avail_months, index=len(avail_months) - 1, key="f_month"
    )
    f = period_filters(int(sel_year), int(sel_month), base=base_filters)

st.sidebar.button("Réinitialiser les filtres", on_click=reset_filters)

filtered = apply_filters(df, f)

st.caption(
    f"Période sélectionnée : {f.start:%d/%m/%Y} → {f.end:%d/%m/%Y} · "
    f"{len(filtered):,} lignes de vente"
)

if filtered.empty:
    st.warning("Aucune donnée pour ces filtres. Élargissez votre sélection ou réinitialisez.")
    st.stop()

tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["Vue d'ensemble", "Produits", "Magasins", "Clients", "Qualité & détail"]
)

# =====================================================================
# PAGE 1 : VUE D'ENSEMBLE
# =====================================================================
with tab1:
    comp = compare_with_previous(df, f)
    cur = comp.current
    prev = comp.previous
    has_prev = prev.order_count > 0 or prev.net_revenue > 0

    r1 = st.columns(3)
    r2 = st.columns(3)
    r3 = st.columns(3)

    r1[0].metric("Revenu net", fmt_mad(cur.net_revenue), delta_pct(cur.net_revenue, prev.net_revenue) if has_prev else None)
    r1[1].metric("COGS (Coût des ventes)", fmt_mad(cur.cogs), delta_pct(cur.cogs, prev.cogs) if has_prev else None, delta_color="off")
    r1[2].metric("Profit brut", fmt_mad(cur.gross_profit), delta_pct(cur.gross_profit, prev.gross_profit) if has_prev else None)

    r2[0].metric("Marge brute", fmt_pct(cur.gross_margin_pct), delta_pt(cur.gross_margin_pct, prev.gross_margin_pct) if has_prev else None)
    r2[1].metric("Commandes", fmt_int(cur.order_count), delta_pct(cur.order_count, prev.order_count) if has_prev else None)
    r2[2].metric("Panier moyen", fmt_mad(cur.avg_order_value), delta_pct(cur.avg_order_value, prev.avg_order_value) if has_prev else None)

    r3[0].metric("Unités vendues", fmt_int(cur.units_sold), delta_pct(cur.units_sold, prev.units_sold) if has_prev else None)
    r3[1].metric("Clients actifs", fmt_int(cur.active_customers), delta_pct(cur.active_customers, prev.active_customers) if has_prev else None)
    r3[2].metric("Taux de réachat", fmt_pct(cur.repeat_purchase_rate_pct), delta_pt(cur.repeat_purchase_rate_pct, prev.repeat_purchase_rate_pct) if has_prev else None)

    if has_prev:
        msg = f"Période précédente comparée : {comp.previous_start:%d/%m/%Y} → {comp.previous_end:%d/%m/%Y}"
        if not comp.previous_is_complete:
            msg += " (⚠️ période précédente incomplète : déborde avant le début des données)"
        st.caption(msg)
    else:
        st.caption("Pas de données sur la période précédente : comparaison non disponible (N/A).")

    # Série mensuelle continue (passer df NON filtré par date)
    ms = monthly_series(df, f)
    if not ms.empty:
        ms["month_str"] = ms["month"].astype(str)

        fig_rev = px.line(
            ms,
            x="month_str",
            y=["net_revenue", "gross_profit"],
            markers=True,
            labels={"month_str": "Mois", "value": "MAD", "variable": ""},
            title="Revenu net et profit brut par mois",
            color_discrete_map={
                "net_revenue": COLORS["revenue"],
                "gross_profit": COLORS["profit"],
            },
        )
        fig_rev.for_each_trace(lambda t: t.update(name=LABELS.get(t.name, t.name)))
        st.plotly_chart(fig_rev, use_container_width=True)

        c_left, c_right = st.columns(2)
        with c_left:
            fig_ord = px.bar(
                ms,
                x="month_str",
                y="order_count",
                title="Nombre de commandes par mois",
                labels=LABELS,
                color_discrete_sequence=[COLORS["revenue"]],
            )
            st.plotly_chart(fig_ord, use_container_width=True)
        with c_right:
            fig_aov = px.line(
                ms,
                x="month_str",
                y="avg_order_value",
                markers=True,
                title="Panier moyen mensuel (MAD)",
                labels=LABELS,
                color_discrete_sequence=[COLORS["profit"]],
            )
            st.plotly_chart(fig_aov, use_container_width=True)

        with st.expander("Série mensuelle détaillée (croissance, clients, statut)"):
            ms_tbl = ms[
                [
                    "month_str",
                    "net_revenue",
                    "gross_profit",
                    "order_count",
                    "avg_order_value",
                    "active_customers",
                    "repeat_purchase_rate_pct",
                    "growth_pct",
                    "is_partial",
                    "data_status",
                ]
            ].rename(
                columns={
                    **LABELS,
                    "is_partial": "Mois partiel",
                    "data_status": "Statut données",
                }
            )
            st.dataframe(
                ms_tbl.style.format(
                    {
                        "Revenu net (MAD)": "{:,.0f}",
                        "Profit brut (MAD)": "{:,.0f}",
                        "Commandes": "{:,.0f}",
                        "Panier moyen (MAD)": "{:,.0f}",
                        "Clients actifs": "{:,.0f}",
                        "Taux de réachat (%)": "{:.2f}",
                        "Croissance vs mois préc. (%)": "{:+.2f}",
                    },
                    na_rep="N/A",
                ),
                hide_index=True,
                use_container_width=True,
            )
            st.caption(
                "Statut : `ventes` = activité observée, `zero_verifie` = mois couvert sans vente, "
                "`manquant` = hors couverture des données. N/A = division par zéro ou mois précédent nul."
            )

    # Roll-up OLAP (month -> quarter -> year)
    st.subheader("Roll-up temporel (OLAP)")
    ru_level = st.radio(
        "Niveau d'agrégation",
        options=["month", "quarter", "year"],
        format_func=lambda x: {"month": "Mois", "quarter": "Trimestre", "year": "Année"}[x],
        horizontal=True,
        key="rollup_level",
    )
    ru_df = rollup(filtered, level=ru_level)
    if ru_level == "month":
        ru_df["periode"] = ru_df["year"].astype(str) + "-M" + ru_df["month"].astype(str).str.zfill(2)
    elif ru_level == "quarter":
        ru_df["periode"] = ru_df["year"].astype(str) + "-T" + ru_df["quarter"].astype(str)
    else:
        ru_df["periode"] = ru_df["year"].astype(str)

    fig_ru = px.bar(
        ru_df,
        x="periode",
        y=["net_revenue", "gross_profit"],
        barmode="group",
        title=f"Roll-up par { {'month': 'mois', 'quarter': 'trimestre', 'year': 'année'}[ru_level] }",
        labels={"periode": "Période", "value": "MAD", "variable": ""},
        color_discrete_map={"net_revenue": COLORS["revenue"], "gross_profit": COLORS["profit"]},
    )
    fig_ru.for_each_trace(lambda t: t.update(name=LABELS.get(t.name, t.name)))
    st.plotly_chart(fig_ru, use_container_width=True)
    with st.expander("Tableau Roll-up"):
        st.dataframe(ru_df.rename(columns=LABELS), hide_index=True, use_container_width=True)

    with st.expander("Définitions des indicateurs"):
        st.markdown(
            "- **Revenu net** : somme de `quantité × prix × (1 − remise)`\n"
            "- **COGS** : coût total des marchandises vendues\n"
            "- **Profit brut** : revenu net − COGS\n"
            "- **Marge brute (%)** : 100 × profit brut / revenu net\n"
            "- **Commandes** : nombre de `order_id` distincts\n"
            "- **Panier moyen** : revenu net / commandes (sur les lignes filtrées)\n"
            "- **Clients actifs** : nombre de `customer_id` distincts\n"
            "- **Taux de réachat (%)** : part des clients actifs ayant ≥ 2 commandes distinctes"
        )

# =====================================================================
# PAGE 2 : PRODUITS
# =====================================================================
with tab2:
    st.subheader("Performance des produits")

    by_cat = breakdown(filtered, ["category"])
    fig_cat = px.bar(
        by_cat.melt(
            id_vars="category",
            value_vars=["net_revenue", "gross_profit"],
            var_name="Indicateur",
            value_name="MAD",
        ),
        x="category",
        y="MAD",
        color="Indicateur",
        barmode="group",
        title="Revenu et profit par catégorie",
        labels={"category": "Catégorie"},
        color_discrete_map={"net_revenue": COLORS["revenue"], "gross_profit": COLORS["profit"]},
    )
    fig_cat.for_each_trace(lambda t: t.update(name=LABELS.get(t.name, t.name)))
    st.plotly_chart(fig_cat, use_container_width=True)

    with st.expander("Détail KPI par catégorie (marge, commandes, clients, réachat)"):
        st.dataframe(by_cat.rename(columns=LABELS), hide_index=True, use_container_width=True)

    c_m, c_n = st.columns([2, 1])
    top_metric = c_m.selectbox(
        "Critère du classement produits",
        ["net_revenue", "gross_profit", "units_sold", "order_count"],
        format_func=lambda k: LABELS[k],
        key="prod_top_metric",
    )
    top_k = c_n.slider("Nombre de produits (Top N)", 5, 25, 10, key="prod_top_n")

    by_prod = breakdown(filtered, ["category", "product_name"])
    top_prods = top_n(filtered, by="product_name", metric=top_metric, n=top_k).sort_values(top_metric)

    left, right = st.columns(2)
    with left:
        fig_top = px.bar(
            top_prods,
            x=top_metric,
            y="product_name",
            orientation="h",
            title=f"Top {top_k} produits ({LABELS[top_metric]})",
            labels=LABELS,
            color_discrete_sequence=[COLORS["revenue"]],
        )
        st.plotly_chart(fig_top, use_container_width=True)
    with right:
        fig_scat = px.scatter(
            by_prod,
            x="units_sold",
            y="gross_margin_pct",
            color="category",
            hover_name="product_name",
            size="net_revenue",
            title="Unités vendues vs marge brute (%)",
            labels=LABELS,
        )
        st.plotly_chart(fig_scat, use_container_width=True)

    st.markdown("**Produits à fort volume et faible marge**")
    max_margin = st.slider(
        "Seuil maximal de marge brute (%)",
        min_value=0.0,
        max_value=50.0,
        value=float(config.quality.low_margin_pct),
        step=0.5,
        key="low_margin_thr",
    )
    low = low_margin_products(filtered, max_margin_pct=max_margin)
    st.caption(
        f"Critère `low_margin_products` : marge < {max_margin:.1f} % et unités vendues ≥ médiane "
        f"({by_prod['units_sold'].median():,.0f} unités)."
    )
    if low.empty:
        st.info("Aucun produit ne remplit ce critère pour la sélection actuelle.")
    else:
        st.dataframe(low.rename(columns=LABELS), hide_index=True, use_container_width=True)

    st.markdown("**Drill-down OLAP : catégorie → produits**")
    cat_choice = st.selectbox("Catégorie", sorted(by_prod["category"].unique()), key="drill_cat")
    drill = by_prod[by_prod["category"] == cat_choice].sort_values("net_revenue", ascending=False)
    fig_drill = px.bar(
        drill.head(15),
        x="product_name",
        y=["net_revenue", "gross_profit"],
        barmode="group",
        title=f"Produits de la catégorie « {cat_choice} » (15 premiers)",
        labels={"product_name": "Produit", "value": "MAD", "variable": ""},
        color_discrete_map={"net_revenue": COLORS["revenue"], "gross_profit": COLORS["profit"]},
    )
    fig_drill.for_each_trace(lambda t: t.update(name=LABELS.get(t.name, t.name)))
    st.plotly_chart(fig_drill, use_container_width=True)
    with st.expander(f"Tableau complet — {cat_choice}"):
        st.dataframe(drill.rename(columns=LABELS), hide_index=True, use_container_width=True)

# =====================================================================
# PAGE 3 : MAGASINS
# =====================================================================
with tab3:
    st.subheader("Performance des magasins")

    by_city = breakdown(filtered, ["store_city"])
    left, right = st.columns(2)
    with left:
        fig_city_rev = px.bar(
            by_city.sort_values("net_revenue", ascending=False),
            x="store_city",
            y="net_revenue",
            title="Revenu par ville du magasin",
            labels=LABELS,
            color_discrete_sequence=[COLORS["revenue"]],
        )
        st.plotly_chart(fig_city_rev, use_container_width=True)
    with right:
        fig_city_mar = px.bar(
            by_city.sort_values("gross_margin_pct", ascending=False),
            x="store_city",
            y="gross_margin_pct",
            title="Marge brute (%) par ville",
            labels=LABELS,
            color_discrete_sequence=[COLORS["profit"]],
        )
        st.plotly_chart(fig_city_mar, use_container_width=True)

    st.markdown("**Drill-down OLAP : région → magasins**")
    by_region = breakdown(filtered, ["region"])
    st.dataframe(by_region.rename(columns=LABELS), hide_index=True, use_container_width=True)

    by_store = breakdown(filtered, ["region", "store_name"])
    reg_options = ["Toutes"] + sorted(by_region["region"].unique())
    sel_reg = st.selectbox("Filtrer les magasins par région", reg_options, key="drill_region")
    store_view = by_store if sel_reg == "Toutes" else by_store[by_store["region"] == sel_reg]

    fig_store = px.bar(
        store_view.sort_values("net_revenue", ascending=False),
        x="store_name",
        y="net_revenue",
        color="region",
        title="Comparaison des magasins par région",
        labels=LABELS,
    )
    st.plotly_chart(fig_store, use_container_width=True)

    with st.expander("Détail KPI par magasin"):
        st.dataframe(store_view.rename(columns=LABELS), hide_index=True, use_container_width=True)

    st.markdown("**Top magasins**")
    s_metric = st.selectbox(
        "Critère du classement magasins",
        ["net_revenue", "gross_profit", "order_count", "units_sold"],
        format_func=lambda k: LABELS[k],
        key="store_top_metric",
    )
    top_stores = top_n(filtered, by="store_name", metric=s_metric, n=10)
    st.dataframe(top_stores.rename(columns=LABELS), hide_index=True, use_container_width=True)

    pivot_full = pivot_city_category(filtered)
    pivot_heat = pivot_full.drop(index="Total", columns="Total", errors="ignore")
    fig_heat = px.imshow(
        pivot_heat,
        text_auto=",.0f",
        aspect="auto",
        title="Revenu net : ville du magasin × catégorie (MAD)",
        labels={"x": "Catégorie", "y": "Ville du magasin", "color": "MAD"},
    )
    st.plotly_chart(fig_heat, use_container_width=True)

    with st.expander("Tableau croisé avec totaux (`pivot_city_category`)"):
        st.dataframe(pivot_full.style.format("{:,.0f}"), use_container_width=True)

# =====================================================================
# PAGE 4 : CLIENTS
# =====================================================================
with tab4:
    st.subheader("Analyse des clients")

    comp_c = compare_with_previous(df, f)
    cur_c, prev_c = comp_c.current, comp_c.previous
    has_prev_c = prev_c.active_customers > 0

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Clients actifs",
        fmt_int(cur_c.active_customers),
        delta_pct(cur_c.active_customers, prev_c.active_customers) if has_prev_c else None,
    )
    c2.metric(
        "Taux de réachat",
        fmt_pct(cur_c.repeat_purchase_rate_pct),
        delta_pt(cur_c.repeat_purchase_rate_pct, prev_c.repeat_purchase_rate_pct) if has_prev_c else None,
    )
    orders_per_cust = cur_c.order_count / cur_c.active_customers if cur_c.active_customers else None
    c3.metric(
        "Commandes par client",
        f"{orders_per_cust:.2f}" if orders_per_cust is not None else "N/A",
    )
    st.caption(
        "Taux de réachat = clients ayant ≥ 2 commandes distinctes / clients actifs, "
        "sur la période et les filtres sélectionnés."
    )

    seg = breakdown(filtered, ["segment"])
    left, right = st.columns(2)
    with left:
        fig_seg_pie = px.pie(
            seg, names="segment", values="net_revenue", title="Revenu par segment client"
        )
        st.plotly_chart(fig_seg_pie, use_container_width=True)
    with right:
        fig_seg_bar = px.bar(
            seg,
            x="segment",
            y="active_customers",
            title="Clients actifs par segment",
            labels=LABELS,
            color_discrete_sequence=[COLORS["revenue"]],
        )
        st.plotly_chart(fig_seg_bar, use_container_width=True)

    with st.expander("Détail KPI par segment"):
        st.dataframe(seg.rename(columns=LABELS), hide_index=True, use_container_width=True)

    c_m, c_n = st.columns([2, 1])
    cust_metric = c_m.selectbox(
        "Critère du classement clients",
        ["net_revenue", "gross_profit", "order_count", "units_sold"],
        format_func=lambda k: LABELS[k],
        key="cust_top_metric",
    )
    cust_k = c_n.slider("Nombre de clients (Top N)", 5, 25, 10, key="cust_top_n")

    top_c = top_n(filtered, by="customer_name", metric=cust_metric, n=cust_k)
    cust_meta = filtered[["customer_id", "segment", "customer_city"]].drop_duplicates("customer_id")
    top_c = top_c.merge(cust_meta, on="customer_id", how="left")

    st.markdown(f"**Top {cust_k} clients ({LABELS[cust_metric]})**")
    st.dataframe(top_c.rename(columns=LABELS), hide_index=True, use_container_width=True)
    st.caption("« Ville de résidence » = ville du client, différente de la ville du magasin.")

# =====================================================================
# PAGE 5 : QUALITÉ & DÉTAIL
# =====================================================================
with tab5:
    st.subheader("Qualité des données")

    wh_time = datetime.fromtimestamp(DB_PATH.stat().st_mtime)
    st.metric("Dernière publication de l'entrepôt", f"{wh_time:%d/%m/%Y %H:%M}")

    ms_all = monthly_series(df, f)
    if not ms_all.empty:
        status_counts = ms_all["data_status"].value_counts().to_dict()
        q1, q2, q3 = st.columns(3)
        q1.metric("Mois avec ventes", status_counts.get("ventes", 0))
        q2.metric("Mois à zéro vérifié", status_counts.get("zero_verifie", 0))
        q3.metric("Mois manquants", status_counts.get("manquant", 0))

    reports = sorted(QUALITY_DIR.glob("*.json")) if QUALITY_DIR.exists() else []
    if reports:
        latest = reports[-1]
        st.caption(
            f"Rapport qualité : {latest.name} "
            f"(modifié le {datetime.fromtimestamp(latest.stat().st_mtime):%d/%m/%Y %H:%M})"
        )
        try:
            report = json.loads(latest.read_text(encoding="utf-8"))
            st.json(report, expanded=False)
        except (json.JSONDecodeError, OSError) as exc:
            st.error(f"Rapport illisible : {exc}")
    else:
        st.info(f"Aucun rapport JSON trouvé dans {QUALITY_DIR}.")

    st.subheader("Détail des transactions")
    cols = [
        "line_id",
        "order_id",
        "date",
        "product_name",
        "category",
        "customer_name",
        "segment",
        "store_city",
        "quantity",
        "net_revenue",
        "cost",
        "gross_profit",
    ]
    search = st.text_input("Rechercher (commande, produit, client, ville...)")
    view = filtered[cols]
    if search:
        mask = view.astype(str).apply(
            lambda s: s.str.contains(search, case=False, regex=False)
        ).any(axis=1)
        view = view[mask]
    st.caption(f"{len(view):,} lignes affichées sur {len(filtered):,}")
    st.dataframe(view.head(1000), hide_index=True, use_container_width=True)
    if len(view) > 1000:
        st.caption("Affichage limité aux 1000 premières lignes (l'export contient tout).")

    st.download_button(
        "Exporter les transactions filtrées (CSV)",
        filtered.to_csv(index=False).encode("utf-8"),
        file_name="ventes_filtrees.csv",
        mime="text/csv",
    )
    st.caption("L'export contient toutes les lignes filtrées : leur somme égale les cartes de la Vue d'ensemble.")