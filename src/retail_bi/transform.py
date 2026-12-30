"""Nettoyage, normalisation et enrichissement des données."""

from pathlib import Path

import numpy as np
import pandas as pd
from decimal import Decimal
from datetime import datetime, timezone
from .validate import run_validation


# 1. Chargement des données brutes

def load_raw_data(raw_folder: Path) -> dict[str, pd.DataFrame]:

    tables = {}

    for name in ["sales", "products", "customers", "stores"]:

        tables[name] = pd.read_parquet(
            raw_folder / f"{name}.parquet"
        )

    return tables


# 2. Normalisation des données

def normalize_data(df: pd.DataFrame) -> pd.DataFrame:

    df = df.copy()

    df.columns = (
        df.columns.str.strip()
        .str.lower()
        .str.replace(r"\s+", "_", regex=True)
    )

    for col in df.select_dtypes(
        include=["string", "object"]
    ).columns:

        df[col] = df[col].astype("string").str.strip()
        df[col] = df[col].replace("", pd.NA)

    # Normalisation des identifiants

    for col in df.columns:

        if col.endswith("_id") and col != "_source_row_id":

            df[col] = df[col].astype("string").str.upper()

    # Normalisation des catégories

    for col in ["status", "category", "segment"]:

        if col in df.columns:

            df[col] = df[col].str.lower()

    # Conversion des dates

    if "order_date" in df.columns:

        df["order_date"] = pd.to_datetime(
            df["order_date"],
            errors="coerce"
        )

    # Conversion des valeurs numériques

    numeric_columns = [
        "quantity",
        "unit_price_mad",
        "discount_rate",
        "unit_cost_mad"
    ]

    for col in numeric_columns:

        if col in df.columns:

            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            ).astype("Float64")

    return df


# 3. Suppression des doublons exacts

def remove_exact_duplicates(sales: pd.DataFrame):

    columns = [
        col for col in sales.columns
        if col != "_source_row_id"
    ]

    mask = sales.duplicated(
        subset=columns,
        keep="first"
    )

    duplicates = sales.loc[mask].copy()

    duplicates["rejection_reason"] = "exact_duplicate"

    remaining = sales.loc[~mask].copy()

    return remaining, duplicates


# 4. Détection des identifiants conflictuels

def reject_conflicting_ids(sales: pd.DataFrame):

    mask = (
        sales["line_id"].notna()
        & sales.duplicated(
            subset=["line_id"],
            keep=False
        )
    )

    rejected = sales.loc[mask].copy()

    rejected["rejection_reason"] = "conflicting_line_id"

    remaining = sales.loc[~mask].copy()

    return remaining, rejected


# 5. Détection des valeurs invalides

def reject_invalid_rows(sales: pd.DataFrame):

    sales = sales.copy()

    sales["rejection_reason"] = pd.Series(
        pd.NA,
        index=sales.index,
        dtype="string"
    )

    quantity = sales["quantity"]
    discount = sales["discount_rate"]
    price = sales["unit_price_mad"]

    id_columns = [
        "line_id",
        "order_id",
        "product_id",
        "customer_id",
        "store_id"
    ]

    rules = {

        "missing_id":
            sales[id_columns].isna().any(axis=1),

        "missing_date":
            sales["order_date"].isna(),

        "invalid_quantity":
            quantity.isna()
            | ~np.isfinite(quantity)
            | (quantity <= 0)
            | (quantity % 1 != 0),

        "invalid_discount":
            discount.isna()
            | ~np.isfinite(discount)
            | (discount < 0)
            | (discount > 1),

        "invalid_price":
            price.isna()
            | ~np.isfinite(price)
            | (price < 0),

        "invalid_status":
            ~sales["status"].isin(
                ["completed", "cancelled"]
            )
    }

    for reason, mask in rules.items():

        sales.loc[
            mask.fillna(False)
            & sales["rejection_reason"].isna(),
            "rejection_reason"
        ] = reason

    rejected = sales.loc[
        sales["rejection_reason"].notna()
    ].copy()

    remaining = sales.loc[
        sales["rejection_reason"].isna()
    ].copy()

    remaining = remaining.drop(
        columns=["rejection_reason"]
    )

    remaining["quantity"] = remaining["quantity"].astype(
        "Int64"
    )

    return remaining, rejected


# 6. Validation des clés primaires des dimensions

def validate_dimension_keys(
    df: pd.DataFrame,
    key: str,
    dimension_name: str
):

    if key not in df.columns:

        raise ValueError(
            f"{dimension_name}: colonne {key} absente."
        )

    if df[key].isna().any():

        raise ValueError(
            f"{dimension_name}: clés primaires manquantes."
        )

    if df[key].duplicated().any():

        raise ValueError(
            f"{dimension_name}: clés primaires dupliquées."
        )

    print(
        f"{dimension_name}: primary key validation OK"
    )


# 7. Validation du coût unitaire

def validate_product_cost(products: pd.DataFrame):

    cost = products["unit_cost_mad"]

    invalid = (
        cost.isna()
        | ~np.isfinite(cost)
        | (cost < 0)
    )

    if invalid.any():

        raise ValueError(
            "Products: coûts unitaires invalides."
        )

    print("Products: unit cost validation OK")


# 8. Validation des clés étrangères

def reject_unknown_foreign_keys(
    sales: pd.DataFrame,
    products: pd.DataFrame,
    customers: pd.DataFrame,
    stores: pd.DataFrame
):

    sales = sales.copy()

    sales["rejection_reason"] = pd.Series(
        pd.NA,
        index=sales.index,
        dtype="string"
    )

    rules = {

        "unknown_product":
            ~sales["product_id"].isin(
                products["product_id"]
            ),

        "unknown_customer":
            ~sales["customer_id"].isin(
                customers["customer_id"]
            ),

        "unknown_store":
            ~sales["store_id"].isin(
                stores["store_id"]
            )
    }

    for reason, mask in rules.items():

        sales.loc[
            mask.fillna(False)
            & sales["rejection_reason"].isna(),
            "rejection_reason"
        ] = reason

    rejected = sales.loc[
        sales["rejection_reason"].notna()
    ].copy()

    remaining = sales.loc[
        sales["rejection_reason"].isna()
    ].copy()

    remaining = remaining.drop(
        columns=["rejection_reason"]
    )

    return remaining, rejected


# 9. Vérification de la cohérence des commandes

def reject_inconsistent_orders(sales: pd.DataFrame):

    sales = sales.copy()

    order_columns = [
        "customer_id",
        "store_id",
        "order_date",
        "status"
    ]

    # Nombre de valeurs distinctes par commande

    consistency = (
        sales.groupby("order_id")[order_columns]
        .nunique(dropna=False)
    )

    # Identification des commandes incohérentes

    inconsistent_ids = consistency.index[
        (consistency > 1).any(axis=1)
    ]

    # Identification des lignes concernées

    mask = sales["order_id"].isin(
        inconsistent_ids
    )

    rejected = sales.loc[mask].copy()

    rejected["rejection_reason"] = "inconsistent_order"

    remaining = sales.loc[~mask].copy()

    print(
        "Inconsistent orders:",
        len(inconsistent_ids)
    )

    print(
        "Inconsistent order lines:",
        len(rejected)
    )

    return remaining, rejected


# 10. Séparation des commandes annulées

def separate_cancelled_orders(sales: pd.DataFrame):

    mask = sales["status"] == "cancelled"

    cancelled = sales.loc[mask].copy()

    accepted = sales.loc[~mask].copy()

    return accepted, cancelled


# 11. Enrichissement des ventes

def enrich_sales(
    sales: pd.DataFrame,
    products: pd.DataFrame,
    customers: pd.DataFrame,
    stores: pd.DataFrame
):

    initial_count = len(sales)

    # Renommage des colonnes communes

    customers = customers.rename(
        columns={"city": "customer_city"}
    )

    stores = stores.rename(
        columns={"city": "store_city"}
    )

    # Jointure avec les produits

    enriched = sales.merge(
        products,
        on="product_id",
        how="left",
        validate="many_to_one"
    )

    # Jointure avec les clients

    enriched = enriched.merge(
        customers,
        on="customer_id",
        how="left",
        validate="many_to_one"
    )

    # Jointure avec les magasins

    enriched = enriched.merge(
        stores,
        on="store_id",
        how="left",
        validate="many_to_one"
    )

    # Vérification du nombre de lignes

    if len(enriched) != initial_count:

        raise ValueError(
            "Le nombre de lignes a changé après les jointures."
        )

    return enriched


# 12. Calcul des indicateurs financiers (vectorisé)

def calculate_financial_metrics(
    sales: pd.DataFrame
) -> pd.DataFrame:

    """Calcul vectorisé en centimes avec ROUND_HALF_UP."""

    sales = sales.copy()

    # Conversion en entiers
    qty = sales["quantity"].to_numpy(dtype=np.int64)

    price_scaled = sales["unit_price_mad"].to_numpy(
        dtype=np.float64
    ) * 100

    cost_scaled = sales["unit_cost_mad"].to_numpy(
        dtype=np.float64
    ) * 100

    discount_scaled = sales["discount_rate"].to_numpy(
        dtype=np.float64
    ) * 100

    # Vérification de la précision des données
    for values in [price_scaled, cost_scaled, discount_scaled]:
        if not np.isclose(
            values, np.rint(values), atol=1e-7, rtol=0
        ).all():
            raise ValueError(
                "Précision des données incompatible avec le calcul en centimes."
            )

    price = np.rint(price_scaled).astype(np.int64)
    cost = np.rint(cost_scaled).astype(np.int64)
    discount = np.rint(discount_scaled).astype(np.int64)

    # Calcul du chiffre d'affaires avec ROUND_HALF_UP
    numerator = qty * price * (100 - discount)

    net_revenue = (numerator + 50) // 100

    # Calcul du coût total et de la marge brute
    total_cost = qty * cost
    gross_profit = net_revenue - total_cost

    # Conversion finale des centimes en MAD
    sales["net_revenue_mad"] = net_revenue / 100
    sales["total_cost_mad"] = total_cost / 100
    sales["gross_profit_mad"] = gross_profit / 100

    return sales


# 13. Vérification de la cohérence financière

def validate_financial_consistency(sales: pd.DataFrame):

    expected_profit = (
        sales["net_revenue_mad"]
        - sales["total_cost_mad"]
    )

    consistency = bool(
        np.isclose(
            sales["gross_profit_mad"].to_numpy(dtype=float),
            expected_profit.to_numpy(dtype=float),
            atol=0.000001,
            rtol=0
        ).all()
    )

    print("Financial consistency:", consistency)

    if not consistency:

        raise ValueError(
            "Erreur de cohérence financière."
        )

    return consistency


# 14. Programme principal

def main():

    raw_dir = Path("data/raw")

    snapshots = sorted(
        folder for folder in raw_dir.iterdir()
        if folder.is_dir()
        and not folder.name.startswith(".")
        and (folder / "metadata.json").exists()
        and all(
            (folder / f"{name}.parquet").exists()
            for name in [
                "sales",
                "products",
                "customers",
                "stores"
            ]
        )
    )

    if not snapshots:

        raise FileNotFoundError(
            "Aucun snapshot complet trouvé."
        )

    raw_folder = snapshots[-1]

    tables = load_raw_data(raw_folder)

    raw_count = len(tables["sales"])

    # Identification unique des lignes sources
    tables["sales"]["_source_row_id"] = np.arange(raw_count)

    # Suppression des doublons exacts

    sales, duplicates = remove_exact_duplicates(
        tables["sales"]
    )

    # Normalisation

    sales = normalize_data(sales)

    products = normalize_data(tables["products"])

    customers = normalize_data(tables["customers"])

    stores = normalize_data(tables["stores"])

    # Vérification des statuts

    print("\n--- OBSERVED STATUSES ---")

    print(sales["status"].value_counts(dropna=False))

    # Identifiants conflictuels

    sales, conflicts = reject_conflicting_ids(sales)

    # Valeurs invalides

    sales, invalid = reject_invalid_rows(sales)

    # Validation des dimensions

    print("\n--- DIMENSION KEY VALIDATION ---")

    validate_dimension_keys(
        products, "product_id", "Products"
    )

    validate_dimension_keys(
        customers, "customer_id", "Customers"
    )

    validate_dimension_keys(
        stores, "store_id", "Stores"
    )

    validate_product_cost(products)

    # Validation des clés étrangères

    sales, orphans = reject_unknown_foreign_keys(
        sales,
        products,
        customers,
        stores
    )

    # Vérification de la cohérence des commandes

    print("\n--- ORDER CONSISTENCY ---")

    sales, inconsistent_orders = reject_inconsistent_orders(
        sales
    )

    # Regroupement des lignes rejetées

    rejected = pd.concat(
        [
            conflicts,
            invalid,
            orphans,
            inconsistent_orders
        ],
        ignore_index=True
    )

    # Séparation des commandes annulées

    accepted, cancelled = separate_cancelled_orders(
        sales
    )

    # Enrichissement des ventes acceptées

    print("\n--- DATA ENRICHMENT ---")

    print("Before joins:", accepted.shape)

    enriched = enrich_sales(
        accepted,
        products,
        customers,
        stores
    )

    print("After joins:", enriched.shape)

    # Calcul des indicateurs financiers

    enriched = calculate_financial_metrics(
        enriched
    )

    print(
        "After financial calculations:",
        enriched.shape
    )

    # Résumé des transformations

    print("\n--- TRANSFORMATION SUMMARY ---")

    print("Raw sales:", raw_count)

    print("Exact duplicates:", len(duplicates))

    print("Conflicting records:", len(conflicts))

    print("Invalid records:", len(invalid))

    print("Orphan records:", len(orphans))

    print(
        "Inconsistent order records:",
        len(inconsistent_orders)
    )

    print("Total rejected:", len(rejected))

    print("Cancelled sales:", len(cancelled))

    print("Accepted sales:", len(accepted))

    # Raisons de rejet

    print("\n--- REJECTION REASONS ---")

    print(
        rejected["rejection_reason"].value_counts()
    )

    # Commandes incohérentes

    print("\n--- INCONSISTENT ORDER RECORDS ---")

    print(inconsistent_orders.head())

    # Commandes annulées

    print("\n--- CANCELLED RECORDS ---")

    print(cancelled.head())

    # Ventes enrichies

    print("\n--- ENRICHED SALES ---")

    print(enriched.head())

    # Indicateurs financiers

    print("\n--- FINANCIAL CALCULATIONS ---")

    financial_columns = [
        "line_id",
        "quantity",
        "unit_price_mad",
        "discount_rate",
        "unit_cost_mad",
        "net_revenue_mad",
        "total_cost_mad",
        "gross_profit_mad"
    ]

    print(
        enriched[financial_columns]
        .head()
        .to_string(index=False)
    )

    # Validation financière

    validate_financial_consistency(enriched)

    # Réconciliation finale

    print("\n--- RECONCILIATION ---")

    total = (
        len(enriched)
        + len(cancelled)
        + len(duplicates)
        + len(rejected)
    )

    reconciliation = raw_count == total

    print("Raw sales:", raw_count)

    print("Accounted sales:", total)

    print("Reconciliation:", reconciliation)

    if not reconciliation:

        raise ValueError(
            "Erreur de réconciliation des données."
        )
    
    # 15. Exécution du Quality Gate

    print("\n--- QUALITY GATE ---")

    run_id = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    report = run_validation(
        raw_sales=tables["sales"],
        sales=enriched,
        products=products,
        customers=customers,
        stores=stores,
        cancelled=cancelled,
        duplicates=duplicates,
        rejected=rejected,
        run_id=run_id,
        output_folder=Path("data/quality")
    )

    # Sauvegarde dans data/processed/

    processed_dir = Path("data/processed")
    processed_dir.mkdir(parents=True, exist_ok=True)

    enriched.to_parquet(processed_dir / "sales.parquet", index=False)
    products.to_parquet(processed_dir / "products.parquet", index=False)
    customers.to_parquet(processed_dir / "customers.parquet", index=False)
    stores.to_parquet(processed_dir / "stores.parquet", index=False)

    print(f"\nProcessed data saved: {processed_dir}")

    return {
        "sales": enriched,
        "products": products,
        "customers": customers,
        "stores": stores,
        "cancelled": cancelled,
        "duplicates": duplicates,
        "rejected": rejected,
        "quality_report": report
    }
 

if __name__ == "__main__":
    main()