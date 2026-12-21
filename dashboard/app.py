"""Atlas Retail BI : dashboard Streamlit en 5 pages."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.append(str(Path(__file__).resolve().parent))
from data import DB_PATH, get_sales

ROOT = Path(__file__).resolve().parent.parent
QUALITY_DIR = ROOT / "data" / "quality"

st.set_page_config(page_title="Atlas Retail BI", layout="wide")
st.title("Atlas Retail : tableau de bord")

COLORS = {"revenue": "#1f77b4", "profit": "#2ca02c"}
LABELS = {
    "net_revenue_mad": "Revenu net (MAD)",
    "gross_profit_mad": "Profit brut (MAD)",
    "total_cost_mad": "Coût (MAD)",
    "quantity": "Quantité",
    "margin_pct": "Marge (%)",
    "store_city": "Ville du magasin",
    "category": "Catégorie",
    "product_name": "Produit",
    "segment": "Segment",
    "customer_name": "Client",
    "store_name": "Magasin",
    "region": "Région",
}

# ---------- Fonctions de formatage ----------
def fmt_mad(x):
    return "N/A" if x is None or pd.isna(x) else f"{x:,.0f} MAD"


def fmt_pct(x):
    return "N/A" if x is None or pd.isna(x) else f"{x:.1f} %"


def pct_change(cur, prev):
    """Variation en % ; None si la base est absente ou nulle."""
    if prev is None or pd.isna(prev) or prev == 0:
        return None
    return 100 * (cur - prev) / prev


def margin_pct(profit, revenue):
    return 100 * profit / revenue if revenue else None


def delta_txt(cur, prev):
    d = pct_change(cur, prev)
    return None if d is None else f"{d:+.1f} % vs période préc."


# ---------- Données ----------
df = get_sales()

# ---------- Filtres globaux (communs aux 5 pages) ----------
FILTER_KEYS = ("f_dates", "f_cities", "f_cats", "f_segs")


def reset_filters() -> None:
    for k in FILTER_KEYS:
        st.session_state.pop(k, None)


st.sidebar.header("Filtres")
min_d, max_d = df["date"].min().date(), df["date"].max().date()
date_range = st.sidebar.date_input(
    "Période", (min_d, max_d), min_value=min_d, max_value=max_d, key="f_dates"
)
cities = st.sidebar.multiselect("Ville du magasin", sorted(df["store_city"].unique()), key="f_cities")
cats = st.sidebar.multiselect("Catégorie", sorted(df["category"].unique()), key="f_cats")
segs = st.sidebar.multiselect("Segment client", sorted(df["segment"].unique()), key="f_segs")
st.sidebar.button("Réinitialiser les filtres", on_click=reset_filters)

# base_no_cat = filtres ville/segment SANS catégorie
# (utilisé pour les graphiques qui comparent les catégories entre elles)
base_no_cat = df
if cities:
    base_no_cat = base_no_cat[base_no_cat["store_city"].isin(cities)]
if segs:
    base_no_cat = base_no_cat[base_no_cat["segment"].isin(segs)]

# base_no_city = filtres catégorie/segment SANS ville
# (utilisé pour les graphiques qui comparent les villes entre elles)
base_no_city = df
if cats:
    base_no_city = base_no_city[base_no_city["category"].isin(cats)]
if segs:
    base_no_city = base_no_city[base_no_city["segment"].isin(segs)]

# base = tous les filtres SAUF la date (sert aussi à la période précédente)
base = base_no_cat.copy()
if cats:
    base = base[base["category"].isin(cats)]

if isinstance(date_range, (list, tuple)):
    if len(date_range) == 2:
        start, end = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1])
    elif len(date_range) == 1:
        start, end = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[0])
    else:
        start, end = pd.Timestamp(min_d), pd.Timestamp(max_d)
else:
    # Streamlit kayrj3 date wahda machi tuple
    start, end = pd.Timestamp(date_range), pd.Timestamp(date_range)

# filtered = LE dataframe utilisé partout (cartes, graphiques, export)
filtered = base[(base["date"] >= start) & (base["date"] <= end)]

# période précédente : même durée, juste avant la période choisie
span = end - start
prev_end = start - pd.Timedelta(days=1)
prev_start = prev_end - span
previous = base[(base["date"] >= prev_start) & (base["date"] <= prev_end)]

st.caption(
    f"Période sélectionnée : {start:%d/%m/%Y} → {end:%d/%m/%Y} · "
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
    rev, prof = filtered["net_revenue_mad"].sum(), filtered["gross_profit_mad"].sum()
    mar = margin_pct(prof, rev)
    orders = filtered["order_id"].nunique()
    aov = rev / orders if orders else None
    units = int(filtered["quantity"].sum())

    p_rev, p_prof = previous["net_revenue_mad"].sum(), previous["gross_profit_mad"].sum()
    p_mar = margin_pct(p_prof, p_rev)
    p_orders = previous["order_id"].nunique()
    p_aov = p_rev / p_orders if p_orders else None
    p_units = int(previous["quantity"].sum())
    has_prev = not previous.empty

    c1, c2, c3 = st.columns(3)
    c4, c5, c6 = st.columns(3)
    c1.metric("Revenu net", fmt_mad(rev), delta_txt(rev, p_rev) if has_prev else None)
    c2.metric("Profit brut", fmt_mad(prof), delta_txt(prof, p_prof) if has_prev else None)
    c3.metric("Marge brute", fmt_pct(mar),
              f"{mar - p_mar:+.1f} pt vs période préc." if has_prev and mar is not None and p_mar is not None else None)
    c4.metric("Commandes", f"{orders:,}", delta_txt(orders, p_orders) if has_prev else None)
    c5.metric("Panier moyen", fmt_mad(aov),
              delta_txt(aov, p_aov) if has_prev and aov is not None else None)
    c6.metric("Unités vendues", f"{units:,}", delta_txt(units, p_units) if has_prev else None)

    if has_prev:
        st.caption(f"Période précédente comparée : {prev_start:%d/%m/%Y} → {prev_end:%d/%m/%Y}")
    else:
        st.caption("Pas de données sur la période précédente : comparaison non disponible (N/A).")

    # Série mensuelle continue (mois sans vente = 0)
    monthly = filtered.groupby(filtered["date"].dt.to_period("M"))[
        ["net_revenue_mad", "gross_profit_mad"]
    ].sum()
    full = pd.period_range(start, end, freq="M")
    monthly = monthly.reindex(full, fill_value=0)
    monthly["growth"] = monthly["net_revenue_mad"].pct_change().where(monthly["net_revenue_mad"].shift(1) > 0) * 100
    plot_m = monthly.copy()
    plot_m.index = plot_m.index.astype(str)

    fig = px.line(
        plot_m, y=["net_revenue_mad", "gross_profit_mad"], markers=True,
        labels={"index": "Mois", "value": "MAD", "variable": ""},
        title="Revenu net et profit brut par mois",
        color_discrete_map={"net_revenue_mad": COLORS["revenue"], "gross_profit_mad": COLORS["profit"]},
    )
    fig.for_each_trace(lambda t: t.update(name=LABELS[t.name]))
    st.plotly_chart(fig, use_container_width=True)

    growth_tbl = plot_m[["net_revenue_mad", "growth"]].rename(
        columns={"net_revenue_mad": "Revenu net (MAD)", "growth": "Croissance vs mois préc. (%)"}
    )
    with st.expander("Croissance mensuelle du revenu"):
        st.dataframe(growth_tbl.style.format(
            {"Revenu net (MAD)": "{:,.0f}", "Croissance vs mois préc. (%)": "{:+.1f}"}, na_rep="N/A"))
        st.caption("N/A = mois précédent absent ou à zéro (croissance non définie). "
                   "Le premier et le dernier mois peuvent être partiels selon la période choisie.")

    with st.expander("Définitions des indicateurs"):
        st.markdown(
            "- **Revenu net** : somme de quantité × prix × (1 − remise)\n"
            "- **Profit brut** : revenu net − coût des marchandises vendues\n"
            "- **Marge brute** : 100 × profit / revenu\n"
            "- **Commandes** : nombre de `order_id` distincts\n"
            "- **Panier moyen** : revenu / commandes (change avec les filtres : "
            "une commande ne compte que ses lignes filtrées)\n"
            "- Les commandes annulées sont exclues de l'entrepôt."
        )

# =====================================================================
# PAGE 2 : PRODUITS
# =====================================================================
with tab2:
    st.subheader("Performance des produits")

    # filtered_no_cat = date + ville + segment, sans filtre catégorie
    # → permet de comparer toutes les catégories même si une est sélectionnée
    filtered_no_cat = base_no_cat[(base_no_cat["date"] >= start) & (base_no_cat["date"] <= end)]

    by_cat = filtered_no_cat.groupby("category")[["net_revenue_mad", "gross_profit_mad"]].sum().reset_index()
    # Marquer la catégorie sélectionnée si filtre actif
    if cats:
        by_cat["selected"] = by_cat["category"].isin(cats)
        by_cat = by_cat.sort_values("net_revenue_mad", ascending=False)
    fig = px.bar(
        by_cat.melt(id_vars="category", var_name="Indicateur", value_name="MAD"),
        x="category", y="MAD", color="Indicateur", barmode="group",
        title="Revenu et profit par catégorie" + (f" (filtre actif : {', '.join(cats)})" if cats else ""),
        labels={"category": "Catégorie"},
        color_discrete_map={"net_revenue_mad": COLORS["revenue"], "gross_profit_mad": COLORS["profit"]},
    )
    fig.for_each_trace(lambda t: t.update(name=LABELS.get(t.name, t.name)))
    st.plotly_chart(fig, use_container_width=True)
    if cats:
        st.caption(f"Toutes les catégories sont affichées. Filtre actif : {', '.join(cats)} (appliqué aux autres graphiques).")

    by_prod = (
        filtered.groupby(["product_id", "product_name", "category"])
        .agg(net_revenue_mad=("net_revenue_mad", "sum"),
             gross_profit_mad=("gross_profit_mad", "sum"),
             quantity=("quantity", "sum"))
        .reset_index()
    )
    by_prod["margin_pct"] = (100 * by_prod["gross_profit_mad"] / by_prod["net_revenue_mad"]).where(
        by_prod["net_revenue_mad"] > 0)

    left, right = st.columns(2)
    with left:
        top10 = by_prod.nlargest(10, "net_revenue_mad").sort_values("net_revenue_mad")
        fig = px.bar(top10, x="net_revenue_mad", y="product_name", orientation="h",
                     title="Top 10 produits par revenu", labels=LABELS,
                     color_discrete_sequence=[COLORS["revenue"]])
        st.plotly_chart(fig, use_container_width=True)
    with right:
        fig = px.scatter(
            by_prod, x="quantity", y="margin_pct", color="category",
            hover_name="product_name", size="net_revenue_mad",
            title="Quantité vendue vs marge (%)", labels=LABELS,
        )
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("**Produits à fort volume et faible marge**")
    qty_thr = by_prod["quantity"].quantile(0.75)
    mar_thr = by_prod["margin_pct"].quantile(0.25)
    low = by_prod[(by_prod["quantity"] >= qty_thr) & (by_prod["margin_pct"] <= mar_thr)]
    st.caption(f"Critère : quantité ≥ {qty_thr:,.0f} (top 25 %) et marge ≤ {mar_thr:.1f} % (25 % les plus bas).")
    if low.empty:
        st.info("Aucun produit ne remplit ce critère pour la sélection actuelle.")
    else:
        st.dataframe(low.sort_values("margin_pct")[
            ["product_name", "category", "quantity", "net_revenue_mad", "margin_pct"]
        ].rename(columns=LABELS), hide_index=True)

    st.markdown("**Drill-down : catégorie → produits**")
    cat_choice = st.selectbox("Catégorie", sorted(by_prod["category"].unique()), key="drill_cat")
    drill = by_prod[by_prod["category"] == cat_choice].sort_values("net_revenue_mad", ascending=False)
    fig = px.bar(drill.head(15), x="product_name", y=["net_revenue_mad", "gross_profit_mad"],
                 barmode="group", title=f"Produits de la catégorie « {cat_choice} » (15 premiers)",
                 labels={"product_name": "Produit", "value": "MAD", "variable": ""},
                 color_discrete_map={"net_revenue_mad": COLORS["revenue"], "gross_profit_mad": COLORS["profit"]})
    fig.for_each_trace(lambda t: t.update(name=LABELS[t.name]))
    st.plotly_chart(fig, use_container_width=True)

# =====================================================================
# PAGE 3 : MAGASINS
# =====================================================================
with tab3:
    st.subheader("Performance des magasins")

    # filtered_no_city = date + catégorie + segment, sans filtre ville
    # → permet de comparer toutes les villes même si une est sélectionnée
    filtered_no_city = base_no_city[(base_no_city["date"] >= start) & (base_no_city["date"] <= end)]

    by_city = filtered_no_city.groupby("store_city")[["net_revenue_mad", "gross_profit_mad"]].sum().reset_index()
    by_city["margin_pct"] = (100 * by_city["gross_profit_mad"] / by_city["net_revenue_mad"]).where(
        by_city["net_revenue_mad"] > 0)

    left, right = st.columns(2)
    with left:
        fig = px.bar(by_city.sort_values("net_revenue_mad", ascending=False),
                     x="store_city", y="net_revenue_mad",
                     title="Revenu par ville du magasin" + (f" (filtre actif : {', '.join(cities)})" if cities else ""),
                     labels=LABELS, color_discrete_sequence=[COLORS["revenue"]])
        st.plotly_chart(fig, use_container_width=True)
    with right:
        fig = px.bar(by_city.sort_values("margin_pct", ascending=False),
                     x="store_city", y="margin_pct",
                     title="Marge brute (%) par ville" + (f" (filtre actif : {', '.join(cities)})" if cities else ""),
                     labels=LABELS, color_discrete_sequence=[COLORS["profit"]])
        st.plotly_chart(fig, use_container_width=True)
    if cities:
        st.caption(f"Toutes les villes sont affichées. Filtre actif : {', '.join(cities)} (appliqué aux autres graphiques).")

    by_store = (
        filtered_no_city.groupby(["region", "store_name", "store_city"])[["net_revenue_mad", "gross_profit_mad"]]
        .sum().reset_index()
    )
    by_store["margin_pct"] = (100 * by_store["gross_profit_mad"] / by_store["net_revenue_mad"]).where(
        by_store["net_revenue_mad"] > 0)
    fig = px.bar(by_store.sort_values("net_revenue_mad", ascending=False),
                 x="store_name", y="net_revenue_mad", color="region",
                 title="Comparaison des magasins (couleur = région)", labels=LABELS)
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("Détail par magasin"):
        st.dataframe(by_store.sort_values("net_revenue_mad", ascending=False).rename(columns=LABELS),
                     hide_index=True)

    pivot = filtered.pivot_table(index="store_city", columns="category", values="net_revenue_mad",
                                 aggfunc="sum", fill_value=0)
    fig = px.imshow(pivot, text_auto=",.0f", aspect="auto",
                    title="Revenu net : ville du magasin × catégorie (MAD)",
                    labels={"x": "Catégorie", "y": "Ville du magasin", "color": "MAD"})
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("Tableau croisé avec totaux"):
        st.dataframe(filtered.pivot_table(index="store_city", columns="category",
                                          values="net_revenue_mad", aggfunc="sum", fill_value=0,
                                          margins=True, margins_name="Total").style.format("{:,.0f}"))

# =====================================================================
# PAGE 4 : CLIENTS
# =====================================================================
with tab4:
    st.subheader("Analyse des clients")

    active = filtered["customer_id"].nunique()
    orders_per_cust = filtered.groupby("customer_id")["order_id"].nunique()
    repeat = 100 * (orders_per_cust >= 2).sum() / len(orders_per_cust) if len(orders_per_cust) else None

    c1, c2, c3 = st.columns(3)
    c1.metric("Clients actifs", f"{active:,}")
    c2.metric("Taux de réachat", fmt_pct(repeat))
    c3.metric("Commandes par client", f"{filtered['order_id'].nunique() / active:.2f}" if active else "N/A")
    st.caption("Taux de réachat = clients ayant ≥ 2 commandes distinctes / clients actifs, "
               "sur la période et les filtres sélectionnés.")

    left, right = st.columns(2)
    with left:
        seg = filtered.groupby("segment").agg(
            net_revenue_mad=("net_revenue_mad", "sum"), clients=("customer_id", "nunique")).reset_index()
        fig = px.pie(seg, names="segment", values="net_revenue_mad", title="Revenu par segment client")
        st.plotly_chart(fig, use_container_width=True)
    with right:
        fig = px.bar(seg, x="segment", y="clients", title="Clients actifs par segment",
                     labels={"segment": "Segment", "clients": "Clients actifs"},
                     color_discrete_sequence=[COLORS["revenue"]])
        st.plotly_chart(fig, use_container_width=True)

    top_c = (
        filtered.groupby(["customer_id", "customer_name", "segment", "customer_city"])
        .agg(net_revenue_mad=("net_revenue_mad", "sum"), commandes=("order_id", "nunique"))
        .reset_index().nlargest(10, "net_revenue_mad")
    )
    st.markdown("**Top 10 clients par revenu**")
    st.dataframe(top_c.rename(columns={**LABELS, "customer_city": "Ville de résidence"}),
                 hide_index=True)
    st.caption("« Ville de résidence » = ville du client, différente de la ville du magasin.")

# =====================================================================
# PAGE 5 : QUALITÉ & DÉTAIL
# =====================================================================
with tab5:
    st.subheader("Qualité des données")

    wh_time = datetime.fromtimestamp(DB_PATH.stat().st_mtime)
    st.metric("Dernière publication de l'entrepôt", f"{wh_time:%d/%m/%Y %H:%M}")

    reports = sorted(QUALITY_DIR.glob("*.json")) if QUALITY_DIR.exists() else []
    if reports:
        latest = reports[-1]
        st.caption(f"Rapport qualité : {latest.name} "
                   f"(modifié le {datetime.fromtimestamp(latest.stat().st_mtime):%d/%m/%Y %H:%M})")
        try:
            report = json.loads(latest.read_text(encoding="utf-8"))
            st.json(report, expanded=False)
        except (json.JSONDecodeError, OSError) as exc:
            st.error(f"Rapport illisible : {exc}")
    else:
        st.info(f"Aucun rapport JSON trouvé dans {QUALITY_DIR}. "
                "Demandez au responsable de Validate où il est enregistré.")

    st.subheader("Détail des transactions")
    cols = ["line_id", "order_id", "date", "product_name", "category", "customer_name",
            "segment", "store_city", "quantity", "net_revenue_mad", "gross_profit_mad"]
    search = st.text_input("Rechercher (commande, produit, client, ville...)")
    view = filtered[cols]
    if search:
        mask = view.astype(str).apply(lambda s: s.str.contains(search, case=False, regex=False)).any(axis=1)
        view = view[mask]
    st.caption(f"{len(view):,} lignes affichées sur {len(filtered):,}")
    st.dataframe(view.head(1000), hide_index=True)
    if len(view) > 1000:
        st.caption("Affichage limité aux 1000 premières lignes (l'export contient tout).")

    st.download_button(
        "Exporter les transactions filtrées (CSV)",
        filtered.to_csv(index=False).encode("utf-8"),
        file_name="ventes_filtrees.csv", mime="text/csv",
    )
    st.caption("L'export contient toutes les lignes filtrées : leur somme égale les cartes de la Vue d'ensemble.")
