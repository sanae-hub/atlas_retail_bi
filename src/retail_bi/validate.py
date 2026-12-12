
"""Validation de schéma, qualité des données et règles métier."""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
import numpy as np
import pandas as pd
from pandas.api.types import (
    is_datetime64_any_dtype,
    is_string_dtype,
    is_integer_dtype,
    is_numeric_dtype
)


# ==========================================================
# 1. EXCEPTION PERSONNALISÉE
# ==========================================================

class ValidationError(Exception):
    """Erreur critique empêchant la publication des données."""


# ==========================================================
# 2. POLITIQUE DE QUALITÉ
# ==========================================================

@dataclass
class QualityPolicy:

    # Taux maximal de rejet autorisé : 5 %
    max_rejection_rate: float = 0.05

    # Tolérance numérique pour les calculs financiers
    financial_tolerance: float = 0.000001


# ==========================================================
# 3. SCHÉMAS ATTENDUS
# ==========================================================

SALES_TYPES = {
    "line_id": "string",
    "order_id": "string",
    "product_id": "string",
    "customer_id": "string",
    "store_id": "string",
    "order_date": "datetime",
    "status": "string",
    "quantity": "integer",
    "unit_price_mad": "numeric",
    "discount_rate": "numeric",
    "unit_cost_mad": "numeric",
    "net_revenue_mad": "numeric",
    "total_cost_mad": "numeric",
    "gross_profit_mad": "numeric"
}

SALES_KEYS = [
    "line_id",
    "order_id",
    "product_id",
    "customer_id",
    "store_id"
]

PRODUCT_TYPES = {
    "product_id": "string",
    "unit_cost_mad": "numeric"
}

CUSTOMER_TYPES = {
    "customer_id": "string"
}

STORE_TYPES = {
    "store_id": "string"
}


# ==========================================================
# 4. VALIDATION DES COLONNES OBLIGATOIRES
# ==========================================================

def validate_required_columns(
    df: pd.DataFrame,
    required_columns: set[str],
    table_name: str
):

    if not df.columns.is_unique:
        raise ValidationError(
            f"{table_name}: noms de colonnes dupliqués."
        )

    missing = required_columns - set(df.columns)

    if missing:
        raise ValidationError(
            f"{table_name}: colonnes manquantes {missing}"
        )

    print(f"{table_name}: required columns OK")


# ==========================================================
# 5. VALIDATION DES CLÉS NON NULLES
# ==========================================================

def validate_non_null_keys(
    df: pd.DataFrame,
    key_columns: list[str],
    table_name: str
):

    validate_required_columns(
        df, set(key_columns), table_name
    )

    mask = df[key_columns].isna().any(axis=1)

    for column in key_columns:

        empty = (
            df[column]
            .astype("string")
            .str.strip()
            .eq("")
            .fillna(False)
        )

        mask = mask | empty

    if mask.any():

        raise ValidationError(
            f"{table_name}: {mask.sum()} lignes "
            "contiennent des clés manquantes."
        )

    print(f"{table_name}: non-null keys OK")


# ==========================================================
# 6. VALIDATION DES TYPES
# ==========================================================

def validate_data_types(
    df: pd.DataFrame,
    expected_types: dict[str, str],
    table_name: str
):

    validate_required_columns(
        df, set(expected_types), table_name
    )

    for column, expected_type in expected_types.items():

        series = df[column]
        actual_type = str(series.dtype)

        if expected_type == "datetime":

            valid = is_datetime64_any_dtype(series.dtype)

        elif expected_type == "string":

            valid = is_string_dtype(series)

        elif expected_type == "integer":

            valid = is_integer_dtype(series.dtype)


        elif expected_type == "numeric":

            valid = (
            (
            is_numeric_dtype(series.dtype)
            and series.dtype.kind in "iuf"
            )
            or (
            series.dtype == "object"
            and not series.dropna().empty
            and series.dropna().map(
                lambda value: isinstance(value, Decimal)
            ).all()
            )
            )

        else:

            valid = actual_type == expected_type

        if not valid:

            raise ValidationError(
                f"{table_name}: {column} - "
                f"type attendu {expected_type}, "
                f"type obtenu {actual_type}"
            )

    print(f"{table_name}: data types OK")


# ==========================================================
# 7. VALIDATION DES CLÉS PRIMAIRES
# ==========================================================

def validate_unique_key(
    df: pd.DataFrame,
    key: str,
    table_name: str
):

    validate_non_null_keys(df, [key], table_name)

    mask = df[key].duplicated(keep=False)

    if mask.any():

        raise ValidationError(
            f"{table_name}: {mask.sum()} lignes "
            f"contiennent des clés dupliquées ({key})."
        )

    print(f"{table_name}: unique key OK ({key})")


# ==========================================================
# 8. VALIDATION DES CLÉS ÉTRANGÈRES
# ==========================================================

def validate_foreign_key(
    sales: pd.DataFrame,
    dimension: pd.DataFrame,
    key: str,
    dimension_name: str
):

    validate_non_null_keys(sales, [key], "Sales")

    validate_unique_key(
        dimension, key, dimension_name
    )

    mask = ~sales[key].isin(dimension[key])

    if mask.any():

        raise ValidationError(
            f"Sales: {mask.sum()} lignes avec "
            f"des clés étrangères invalides ({key})."
        )

    print(f"Sales: foreign key OK ({key})")


# ==========================================================
# 9. VALIDATION DES RÈGLES MÉTIER
# ==========================================================

def validate_business_rules(sales: pd.DataFrame):

    required = {
        "quantity",
        "order_date",
        "discount_rate",
        "unit_price_mad",
        "unit_cost_mad",
        "status"
    }

    validate_required_columns(sales, required, "Sales")

    quantity = sales["quantity"]
    discount = sales["discount_rate"]
    price = sales["unit_price_mad"]
    cost = sales["unit_cost_mad"]

    rules = {

        "invalid_quantity": (
            quantity.isna()
            | ~np.isfinite(quantity)
            | (quantity <= 0)
            | (quantity % 1 != 0)
        ),

        "invalid_date": (
            sales["order_date"].isna()
        ),

        "invalid_discount": (
            discount.isna()
            | ~np.isfinite(discount)
            | (discount < 0)
            | (discount > 1)
        ),

        "invalid_price": (
            price.isna()
            | ~np.isfinite(price)
            | (price < 0)
        ),

        "invalid_cost": (
            cost.isna()
            | ~np.isfinite(cost)
            | (cost < 0)
        ),

        "invalid_status": (
            ~sales["status"].isin(["completed"])
        )
    }

    violations = {}

    for rule_name, mask in rules.items():

        count = int(mask.fillna(True).sum())

        if count > 0:
            violations[rule_name] = count

    if violations:

        raise ValidationError(
            f"Business rules failed: {violations}"
        )

    print("Sales: business rules OK")


# ==========================================================
# 10. COHÉRENCE DES COMMANDES
# ==========================================================

def validate_order_consistency(sales: pd.DataFrame):

    attributes = [
        "customer_id",
        "store_id",
        "order_date",
        "status"
    ]

    validate_required_columns(
        sales,
        {"order_id", *attributes},
        "Sales"
    )

    consistency = (
        sales.groupby("order_id")[attributes]
        .nunique(dropna=False)
    )

    inconsistent_orders = consistency[
        (consistency > 1).any(axis=1)
    ]

    if not inconsistent_orders.empty:

        raise ValidationError(
            f"{len(inconsistent_orders)} commandes "
            "contiennent des attributs incohérents."
        )

    print("Sales: order consistency OK")


# ==========================================================
# 11. RÉCONCILIATION DES LIGNES
# ==========================================================

def validate_reconciliation(
    raw_count: int,
    accepted_count: int,
    cancelled_count: int,
    duplicate_count: int,
    rejected_count: int
):

    counts = [
        raw_count,
        accepted_count,
        cancelled_count,
        duplicate_count,
        rejected_count
    ]

    if any(
        not isinstance(n, (int, np.integer)) or n < 0
        for n in counts
    ):

        raise ValidationError(
            "Les compteurs doivent être des entiers positifs ou nuls."
        )

    if raw_count == 0:

        raise ValidationError(
            "Le fichier source ne contient aucune vente."
        )

    if accepted_count == 0:

        raise ValidationError(
            "Aucune vente acceptée."
        )

    calculated_total = (
        accepted_count
        + cancelled_count
        + duplicate_count
        + rejected_count
    )

    if raw_count != calculated_total:

        raise ValidationError(
            f"Reconciliation failed: "
            f"raw={raw_count}, "
            f"calculated={calculated_total}"
        )

    print("Sales: reconciliation OK")


# ==========================================================
# 12. COHÉRENCE FINANCIÈRE
# ==========================================================

def validate_financial_consistency(
    sales: pd.DataFrame,
    tolerance: float = 0.000001
):

    columns = {
        "quantity",
        "unit_price_mad",
        "discount_rate",
        "unit_cost_mad",
        "net_revenue_mad",
        "total_cost_mad",
        "gross_profit_mad"
    }

    validate_required_columns(
        sales, columns, "Sales"
    )

    values = sales[list(columns)].to_numpy(
        dtype=float,
        na_value=np.nan
    )

    if not np.isfinite(values).all():

        raise ValidationError(
            "Valeurs financières manquantes ou non finies."
        )

    

# Recalcul indépendant des indicateurs financiers

    centime = Decimal("0.01")

    revenues = []
    costs = []
    profits = []

    for row in sales.itertuples(index=False):

        quantity = Decimal(int(row.quantity))
        price = Decimal(str(row.unit_price_mad))
        discount = Decimal(str(row.discount_rate))
        cost = Decimal(str(row.unit_cost_mad))

        revenue = (
            quantity * price * (Decimal("1") - discount)
        ).quantize(centime, rounding=ROUND_HALF_UP)

        total_cost = (
            quantity * cost
        ).quantize(centime, rounding=ROUND_HALF_UP)

        profit = revenue - total_cost

        revenues.append(revenue)
        costs.append(total_cost)
        profits.append(profit)

    expected_revenue = pd.Series(revenues, index=sales.index)
    expected_cost = pd.Series(costs, index=sales.index)
    expected_profit = pd.Series(profits, index=sales.index)

    checks = {

        "net_revenue_mad": expected_revenue,

        "total_cost_mad": expected_cost,

        "gross_profit_mad": expected_profit
    }

    for column, expected in checks.items():

        valid = np.isclose(
            sales[column].to_numpy(dtype=float),
            expected.to_numpy(dtype=float),
            atol=tolerance,
            rtol=0
        )

        if not valid.all():

            raise ValidationError(
                f"{column}: {(~valid).sum()} "
                "lignes financièrement incohérentes."
            )

    # Réconciliation des totaux en centimes

    totals = {}

    for column in checks:

        centimes = np.rint(
            sales[column].to_numpy(dtype=float) * 100
        )

        if not np.isclose(
            sales[column].to_numpy(dtype=float),
            centimes / 100,
            atol=tolerance,
            rtol=0
        ).all():

            raise ValidationError(
                f"{column}: précision monétaire invalide."
            )

        totals[column] = sum(
            int(value) for value in centimes
        )

    if (
        totals["net_revenue_mad"]
        - totals["total_cost_mad"]
        != totals["gross_profit_mad"]
    ):

        raise ValidationError(
            "Les totaux financiers ne sont pas cohérents."
        )

    print("Sales: financial consistency OK")

    return {
        column: value / 100
        for column, value in totals.items()
    }


# ==========================================================
# 13. VALIDATION DU TAUX DE REJET
# ==========================================================

def validate_rejection_rate(
    raw_count: int,
    rejected_count: int,
    max_rate: float
):

    if not 0 <= max_rate <= 1:

        raise ValidationError(
            "Seuil de rejet invalide."
        )

    if raw_count <= 0:

        raise ValidationError(
            "Impossible de calculer le taux de rejet."
        )

    rejection_rate = rejected_count / raw_count

    if rejection_rate > max_rate:

        raise ValidationError(
            f"Taux de rejet trop élevé: "
            f"{rejection_rate:.2%} > {max_rate:.2%}"
        )

    print(
        f"Rejection rate OK: {rejection_rate:.2%}"
    )

    return rejection_rate


# ==========================================================
# 14. RÉCONCILIATION DES ENREGISTREMENTS
# ==========================================================

def validate_record_partition(
    raw_sales: pd.DataFrame,
    accepted: pd.DataFrame,
    cancelled: pd.DataFrame,
    duplicates: pd.DataFrame,
    rejected: pd.DataFrame
):

    # Les identifiants techniques doivent être conservés
    # pendant toute la transformation.

    source_key = "_source_row_id"

    validate_unique_key(
        raw_sales, source_key, "Raw Sales"
    )

    partition = pd.concat(
        [
            accepted[[source_key]],
            cancelled[[source_key]],
            duplicates[[source_key]],
            rejected[[source_key]]
        ],
        ignore_index=True
    )

    validate_unique_key(
        partition, source_key, "Sales Partition"
    )

    if set(partition[source_key]) != set(raw_sales[source_key]):

        raise ValidationError(
            "La partition ne correspond pas aux lignes sources."
        )

    print("Sales: mutually exclusive partition OK")


# ==========================================================
# 15. SAUVEGARDE DU RAPPORT DE QUALITÉ
# ==========================================================

def save_quality_report(
    report: dict,
    output_folder: Path
):

    output_folder.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = output_folder / "quality_report.json"

    temporary_path = output_folder / "quality_report.tmp"

    with temporary_path.open(
        "w", encoding="utf-8"
    ) as file:

        json.dump(
            report,
            file,
            indent=4,
            ensure_ascii=False,
            allow_nan=False
        )

    temporary_path.replace(report_path)

    print(f"Quality report saved: {report_path}")

    return report_path


# ==========================================================
# 16. SAUVEGARDE DES LIGNES REJETÉES
# ==========================================================

def save_rejected_rows(
    rejected: pd.DataFrame,
    output_folder: Path
):

    output_folder.mkdir(
        parents=True,
        exist_ok=True
    )

    rejected_path = output_folder / "rejected_sales.parquet"

    rejected.to_parquet(
        rejected_path,
        index=False
    )

    print(f"Rejected rows saved: {rejected_path}")

    return rejected_path


# ==========================================================
# 17. QUALITY GATE
# ==========================================================

def run_validation(
    raw_sales: pd.DataFrame,
    sales: pd.DataFrame,
    products: pd.DataFrame,
    customers: pd.DataFrame,
    stores: pd.DataFrame,
    cancelled: pd.DataFrame,
    duplicates: pd.DataFrame,
    rejected: pd.DataFrame,
    run_id: str,
    output_folder: Path,
    policy: QualityPolicy | None = None
):

    if policy is None:
        policy = QualityPolicy()

    output_folder = Path(output_folder)

    # Un dossier distinct pour chaque exécution
    if (
        not run_id
        or Path(run_id).name != run_id
        or run_id in {".", ".."}
        or "/" in run_id
        or "\\" in run_id
    ):
        raise ValidationError("Run ID invalide.")

    run_folder = output_folder / run_id

    run_folder.mkdir(
        parents=True,
        exist_ok=False
    )

    counts = {
        "raw_sales": len(raw_sales),
        "accepted": len(sales),
        "cancelled": len(cancelled),
        "duplicates": len(duplicates),
        "rejected": len(rejected)
    }

    report = {

        "run_id": run_id,

        "validation_timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "status": "RUNNING",

        "warehouse_publication_allowed": False,

        "counts": counts,

        "policy": {
            "max_rejection_rate": policy.max_rejection_rate,
            "financial_tolerance": policy.financial_tolerance
        },

        "checks": {},

        "financial_totals": {},

        "rejection_rate": None,

        "errors": []
    }

    def execute_check(name, function, *args):

        try:

            result = function(*args)

            report["checks"][name] = "PASSED"

            return result

        except Exception as error:

            report["checks"][name] = "FAILED"

            raise error

    try:

        # 1. Sauvegarde des rejets

        execute_check(
            "save_rejected_rows",
            save_rejected_rows,
            rejected,
            run_folder
        )

        # 2. Schéma des ventes et dimensions

        for name, df, schema in [
            ("Sales", sales, SALES_TYPES),
            ("Products", products, PRODUCT_TYPES),
            ("Customers", customers, CUSTOMER_TYPES),
            ("Stores", stores, STORE_TYPES)
        ]:

            execute_check(
                f"{name}_required_columns",
                validate_required_columns,
                df, set(schema), name
            )

            execute_check(
                f"{name}_data_types",
                validate_data_types,
                df, schema, name
            )

        # 3. Clés non nulles

        execute_check(
            "non_null_keys",
            validate_non_null_keys,
            sales, SALES_KEYS, "Sales"
        )

        # 4. Unicité des clés primaires

        for name, df, key in [
            ("Sales", sales, "line_id"),
            ("Products", products, "product_id"),
            ("Customers", customers, "customer_id"),
            ("Stores", stores, "store_id")
        ]:

            execute_check(
                f"{name}_unique_key",
                validate_unique_key,
                df, key, name
            )

        # 5. Intégrité référentielle

        for name, dimension, key in [
            ("Products", products, "product_id"),
            ("Customers", customers, "customer_id"),
            ("Stores", stores, "store_id")
        ]:

            execute_check(
                f"foreign_key_{key}",
                validate_foreign_key,
                sales, dimension, key, name
            )

        # 6. Règles métier

        execute_check(
            "business_rules",
            validate_business_rules,
            sales
        )

        # 7. Cohérence des commandes

        execute_check(
            "order_consistency",
            validate_order_consistency,
            sales
        )

        # 8. Réconciliation des compteurs

        execute_check(
            "reconciliation",
            validate_reconciliation,
            counts["raw_sales"],
            counts["accepted"],
            counts["cancelled"],
            counts["duplicates"],
            counts["rejected"]
        )

        # 9. Réconciliation des lignes sources

        execute_check(
            "record_partition",
            validate_record_partition,
            raw_sales,
            sales,
            cancelled,
            duplicates,
            rejected
        )

        # 10. Cohérence financière

        report["financial_totals"] = execute_check(
            "financial_consistency",
            validate_financial_consistency,
            sales,
            policy.financial_tolerance
        )

        # 11. Taux de rejet

        report["rejection_rate"] = execute_check(
            "rejection_rate",
            validate_rejection_rate,
            counts["raw_sales"],
            counts["rejected"],
            policy.max_rejection_rate
        )

        # Toutes les validations sont réussies

        report["status"] = "PASSED"

        report["warehouse_publication_allowed"] = True

    except Exception as error:

        report["status"] = "FAILED"

        report["warehouse_publication_allowed"] = False

        report["errors"].append(str(error))

        save_quality_report(report, run_folder)

        raise ValidationError(
            f"Quality gate failed: {error}"
        ) from error

    save_quality_report(report, run_folder)

    print("\nALL VALIDATION CHECKS PASSED")

    print("WAREHOUSE PUBLICATION ALLOWED")

    return report
