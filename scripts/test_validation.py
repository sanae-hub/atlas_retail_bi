import pandas as pd

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from src.retail_bi.validate import validate_record_partition

from src.retail_bi.validate import (
    save_quality_report,
    save_rejected_rows
)

from src.retail_bi.validate import (
    ValidationError,
    validate_required_columns,
    validate_non_null_keys,
    validate_data_types,
    validate_unique_key,
    validate_foreign_key,
    validate_business_rules,
    validate_order_consistency,
    validate_reconciliation,
    validate_financial_consistency,
    validate_rejection_rate
)

print("Validation functions imported successfully")

# TEST 1 : Unicité des clés primaires

def test_unique_key():

    print("\n--- TEST 1: PRIMARY KEY ---")

    # Cas valide
    sales = pd.DataFrame({
        "line_id": ["L001", "L002", "L003"]
    })

    validate_unique_key(sales, "line_id", "Sales")

    # Cas invalide
    invalid_sales = pd.DataFrame({
        "line_id": ["L001", "L002", "L002"]
    })

    try:
        validate_unique_key(
            invalid_sales, "line_id", "Sales"
        )

    except ValidationError as error:
        print(f"Expected error: {error}")

    else:
        raise AssertionError("Duplicate key not detected")

    print("TEST 1 PASSED")


test_unique_key()

# TEST 2 : Intégrité référentielle

def test_foreign_key():

    print("\n--- TEST 2: FOREIGN KEY ---")

    products = pd.DataFrame({
        "product_id": ["P001", "P002", "P003"]
    })

    # Cas valide
    sales = pd.DataFrame({
        "product_id": ["P001", "P002", "P001"]
    })

    validate_foreign_key(
        sales, products, "product_id", "Products"
    )

    # Cas invalide
    invalid_sales = pd.DataFrame({
        "product_id": ["P001", "P002", "P999"]
    })

    try:
        validate_foreign_key(
            invalid_sales,
            products,
            "product_id",
            "Products"
        )

    except ValidationError as error:
        print(f"Expected error: {error}")

    else:
        raise AssertionError("Invalid foreign key not detected")

    print("TEST 2 PASSED")


test_foreign_key()

# TEST 3 : Validation des règles métier

def test_business_rules():

    print("\n--- TEST 3: BUSINESS RULES ---")

    sales = pd.DataFrame({

        "quantity": [2, 3, 5],

        "order_date": pd.to_datetime([
            "2026-01-01",
            "2026-01-02",
            "2026-01-03"
        ]),

        "discount_rate": [0.0, 0.1, 0.2],

        "unit_price_mad": [100.0, 200.0, 150.0],

        "unit_cost_mad": [60.0, 120.0, 90.0],

        "status": ["completed"] * 3
    })

    validate_business_rules(sales)

    print("TEST 3: POSITIVE CASE PASSED")

        # Cas invalides

    invalid_cases = [
        ("quantity", -5, "invalid_quantity"),
        ("order_date", pd.NaT, "invalid_date"),
        ("discount_rate", 1.5, "invalid_discount"),
        ("unit_price_mad", -100, "invalid_price"),
        ("unit_cost_mad", -50, "invalid_cost"),
        ("status", "cancelled", "invalid_status")
    ]

    for column, value, expected_error in invalid_cases:

        invalid_sales = sales.copy()

        invalid_sales.loc[0, column] = value

        try:
            validate_business_rules(invalid_sales)

        except ValidationError as error:

            assert expected_error in str(error)

            print(f"Expected error: {error}")

        else:
            raise AssertionError(
                f"{column}: invalid value not detected"
            )

    print("TEST 3: ALL NEGATIVE CASES PASSED")


test_business_rules()

# TEST 4 : Cohérence des commandes

def test_order_consistency():

    print("\n--- TEST 4: ORDER CONSISTENCY ---")

    sales = pd.DataFrame({

        "line_id": ["L001", "L002", "L003"],

        "order_id": ["O001", "O001", "O002"],

        "customer_id": ["C001", "C001", "C002"],

        "store_id": ["S01", "S01", "S02"],

        "order_date": pd.to_datetime([
            "2026-01-01",
            "2026-01-01",
            "2026-01-02"
        ]),

        "status": ["completed"] * 3
    })

    # Cas valide

    validate_order_consistency(sales)

    print("TEST 4: POSITIVE CASE PASSED")

    # Cas invalides

    invalid_cases = [
        ("customer_id", "C999"),
        ("store_id", "S99"),
        ("order_date", pd.Timestamp("2026-01-05")),
        ("status", "cancelled")
    ]

    for column, value in invalid_cases:

        invalid_sales = sales.copy()

        invalid_sales.loc[1, column] = value

        try:
            validate_order_consistency(invalid_sales)

        except ValidationError as error:

            assert "1 commandes" in str(error)

            print(f"{column}: Expected error: {error}")

        else:
            raise AssertionError(
                f"{column}: inconsistency not detected"
            )

    print("TEST 4: ALL NEGATIVE CASES PASSED")


test_order_consistency()

# TEST 5 : Réconciliation des données

def test_reconciliation():

    print("\n--- TEST 5: RECONCILIATION ---")

    # Cas valide

    validate_reconciliation(
        raw_count=63074,
        accepted_count=59479,
        cancelled_count=3145,
        duplicate_count=50,
        rejected_count=400
    )

    print("TEST 5: POSITIVE CASE PASSED")

    # Cas invalides

    invalid_cases = [
        ("Missing records", 100, 70, 10, 5, 10),
        ("Extra records", 100, 80, 10, 5, 10),
        ("Negative count", 100, 90, 10, -5, 5),
        ("Empty source", 0, 0, 0, 0, 0),
        ("No accepted sales", 100, 0, 50, 10, 40)
    ]

    for name, raw, accepted, cancelled, duplicates, rejected in invalid_cases:

        try:

            validate_reconciliation(
                raw,
                accepted,
                cancelled,
                duplicates,
                rejected
            )

        except ValidationError as error:

            print(f"{name}: Expected error: {error}")

        else:

            raise AssertionError(
                f"{name}: reconciliation error not detected"
            )

    print("TEST 5: ALL NEGATIVE CASES PASSED")


test_reconciliation()

# TEST 6 : Cohérence financière

def test_financial_consistency():

    print("\n--- TEST 6: FINANCIAL CONSISTENCY ---")

    sales = pd.DataFrame({

        "quantity": [2, 3, 5],

        "unit_price_mad": [100.0, 200.0, 150.0],

        "discount_rate": [0.0, 0.1, 0.2],

        "unit_cost_mad": [60.0, 120.0, 90.0],

        "net_revenue_mad": [200.0, 540.0, 600.0],

        "total_cost_mad": [120.0, 360.0, 450.0],

        "gross_profit_mad": [80.0, 180.0, 150.0]
    })

    # Cas valide

    totals = validate_financial_consistency(sales)

    assert totals["net_revenue_mad"] == 1340.0
    assert totals["total_cost_mad"] == 930.0
    assert totals["gross_profit_mad"] == 410.0

    print("Financial totals:", totals)

    print("TEST 6: POSITIVE CASE PASSED")

    # Cas invalides

    invalid_cases = [
        ("net_revenue_mad", 999.0),
        ("total_cost_mad", 999.0),
        ("gross_profit_mad", 999.0)
    ]

    for column, value in invalid_cases:

        invalid_sales = sales.copy()

        invalid_sales.loc[0, column] = value

        try:
            validate_financial_consistency(
                invalid_sales
            )

        except ValidationError as error:

            assert column in str(error)

            print(f"Expected error: {error}")

        else:

            raise AssertionError(
                f"{column}: financial error not detected"
            )

    print("TEST 6: ALL NEGATIVE CASES PASSED")


test_financial_consistency()

# TEST 7 : Politique de qualité

def test_rejection_rate():

    print("\n--- TEST 7: REJECTION RATE ---")

    # Cas valide : données de notre transformation

    rate = validate_rejection_rate(
        raw_count=63074,
        rejected_count=400,
        max_rate=0.05
    )

    assert rate < 0.05

    print("TEST 7: POSITIVE CASE PASSED")

    # Cas limite : exactement 5 %

    rate = validate_rejection_rate(
        raw_count=100,
        rejected_count=5,
        max_rate=0.05
    )

    assert rate == 0.05

    print("TEST 7: BOUNDARY CASE PASSED")

    # Cas invalides

    invalid_cases = [
        ("Excessive rejection rate", 100, 10, 0.05),
        ("Empty source", 0, 0, 0.05),
        ("Invalid threshold", 100, 5, 1.5)
    ]

    for name, raw, rejected, threshold in invalid_cases:

        try:

            validate_rejection_rate(
                raw, rejected, threshold
            )

        except ValidationError as error:

            print(f"{name}: Expected error: {error}")

        else:

            raise AssertionError(
                f"{name}: error not detected"
            )

    print("TEST 7: ALL NEGATIVE CASES PASSED")


test_rejection_rate()

# TEST 8 : Rapport de qualité JSON

def test_quality_report():

    print("\n--- TEST 8: QUALITY REPORT ---")

    report = {
        "run_id": "test_001",
        "status": "PASSED",
        "warehouse_publication_allowed": True,

        "counts": {
            "raw_sales": 100,
            "accepted": 90,
            "cancelled": 5,
            "duplicates": 2,
            "rejected": 3
        },

        "rejection_rate": 0.03,
        "errors": []
    }

    with TemporaryDirectory() as temp_dir:

        output_folder = Path(temp_dir)

        report_path = save_quality_report(
            report,
            output_folder
        )

        # Vérifier que le fichier existe

        assert report_path.exists()

        # Relire le fichier JSON

        with report_path.open(
            "r", encoding="utf-8"
        ) as file:

            saved_report = json.load(file)

        # Comparer le contenu

        assert saved_report == report

        print("JSON file exists")
        print("JSON content is correct")

    print("TEST 8 PASSED")


test_quality_report()

# TEST 9 : Sauvegarde des lignes rejetées

def test_rejected_rows():

    print("\n--- TEST 9: REJECTED ROWS ---")

    rejected = pd.DataFrame({

        "line_id": ["L001", "L002", "L003"],

        "quantity": [-5, 3, 2],

        "product_id": ["P001", "P999", "P003"],

        "discount_rate": [0.1, 0.2, 1.5],

        "rejection_reason": [
            "invalid_quantity",
            "unknown_product",
            "invalid_discount"
        ]
    })

    with TemporaryDirectory() as temp_dir:

        output_folder = Path(temp_dir)

        rejected_path = save_rejected_rows(
            rejected,
            output_folder
        )

        # Vérifier que le fichier existe

        assert rejected_path.exists()

        # Relire le fichier Parquet

        saved_rejected = pd.read_parquet(
            rejected_path
        )

        # Comparer les deux DataFrames

        pd.testing.assert_frame_equal(
            rejected,
            saved_rejected
        )

        print("Parquet file exists")
        print("Rejected records are preserved")
        print("Rejection reasons are preserved")

    print("TEST 9 PASSED")


test_rejected_rows()

# TEST 10 : Réconciliation des enregistrements

def test_record_partition():

    print("\n--- TEST 10: RECORD PARTITION ---")

    raw_sales = pd.DataFrame({
        "_source_row_id": [0, 1, 2, 3, 4, 5]
    })

    accepted = pd.DataFrame({
        "_source_row_id": [0, 1, 2]
    })

    cancelled = pd.DataFrame({
        "_source_row_id": [3]
    })

    duplicates = pd.DataFrame({
        "_source_row_id": [4]
    })

    rejected = pd.DataFrame({
        "_source_row_id": [5]
    })

    # Cas valide

    validate_record_partition(
        raw_sales,
        accepted,
        cancelled,
        duplicates,
        rejected
    )

    print("TEST 10: POSITIVE CASE PASSED")

    # Cas invalides

    invalid_cases = [
        ("Overlapping records", [2]),
        ("Unknown source record", [99]),
        ("Missing source record", [])
    ]

    for name, ids in invalid_cases:

        invalid_rejected = pd.DataFrame({
            "_source_row_id": pd.Series(
                ids, dtype="int64"
            )
        })

        try:

            validate_record_partition(
                raw_sales,
                accepted,
                cancelled,
                duplicates,
                invalid_rejected
            )

        except ValidationError as error:

            print(f"{name}: Expected error: {error}")

        else:

            raise AssertionError(
                f"{name}: error not detected"
            )

    print("TEST 10: ALL NEGATIVE CASES PASSED")


test_record_partition()