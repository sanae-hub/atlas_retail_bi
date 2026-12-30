"""
Benchmark : loop (Decimal) vs vectorisé (NumPy)
================================================
Ce script mesure et compare deux implémentations de calculate_financial_metrics :

  - LOOP     : l'ancienne version — itère ligne par ligne avec Decimal (précision
               comptable maximale mais très lente sur de grands volumes).
  - VECTORIZED : la nouvelle version — opérations NumPy sur des tableaux entiers
               en une seule passe (x10 à x50 plus rapide).

Tailles testées : 50 000 lignes (volume réel du projet) et 250 000 lignes.

Métriques collectées :
  - runtime (secondes) : mesuré avec time.perf_counter(), moyenne de 3 répétitions
    pour réduire le bruit système.
  - peak memory (MiB)  : mesuré avec tracemalloc — différence entre l'état mémoire
    avant et après l'appel (snapshot peak).

Usage :
    python scripts/benchmark.py
"""

import time
import tracemalloc
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Génération des données synthétiques
# ---------------------------------------------------------------------------

def make_sales(n: int, seed: int = 42) -> pd.DataFrame:
    """Crée un DataFrame de n lignes avec les colonnes financières nécessaires."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "quantity":      rng.integers(1, 6, n).astype(np.int64),
        "unit_price_mad": np.round(rng.uniform(30, 8000, n), 2),
        "discount_rate":  rng.choice([0.0, 0.05, 0.10, 0.20], n,
                                     p=[0.60, 0.20, 0.15, 0.05]),
        "unit_cost_mad":  np.round(rng.uniform(20, 7000, n), 2),
    })


# ---------------------------------------------------------------------------
# Implémentation 1 : LOOP avec Decimal (ancienne version)
# ---------------------------------------------------------------------------

def calc_loop(sales: pd.DataFrame) -> pd.DataFrame:
    """Calcul ligne par ligne avec Decimal — précis mais lent."""
    sales = sales.copy()
    centime = Decimal("0.01")
    net_revenues, total_costs, gross_profits = [], [], []

    for row in sales.itertuples(index=False):
        qty      = Decimal(int(row.quantity))
        price    = Decimal(str(row.unit_price_mad))
        discount = Decimal(str(row.discount_rate))
        cost     = Decimal(str(row.unit_cost_mad))

        net_rev   = (qty * price * (Decimal("1") - discount)).quantize(centime, rounding=ROUND_HALF_UP)
        tot_cost  = (qty * cost).quantize(centime, rounding=ROUND_HALF_UP)
        gross_p   = net_rev - tot_cost

        net_revenues.append(net_rev)
        total_costs.append(tot_cost)
        gross_profits.append(gross_p)

    sales["net_revenue_mad"]  = net_revenues
    sales["total_cost_mad"]   = total_costs
    sales["gross_profit_mad"] = gross_profits
    return sales


# ---------------------------------------------------------------------------
# Implémentation 2 : VECTORIZED avec NumPy (nouvelle version)
# ---------------------------------------------------------------------------

def calc_vectorized(sales: pd.DataFrame) -> pd.DataFrame:
    """Calcul vectorisé NumPy — toutes les lignes en une seule opération."""
    sales = sales.copy()
    qty      = sales["quantity"].to_numpy(dtype=np.float64)
    price    = sales["unit_price_mad"].to_numpy(dtype=np.float64)
    discount = sales["discount_rate"].to_numpy(dtype=np.float64)
    cost     = sales["unit_cost_mad"].to_numpy(dtype=np.float64)

    net_revenue  = np.round(qty * price * (1.0 - discount), 2)
    total_cost   = np.round(qty * cost, 2)
    gross_profit = np.round(net_revenue - total_cost, 2)

    sales["net_revenue_mad"]  = net_revenue
    sales["total_cost_mad"]   = total_cost
    sales["gross_profit_mad"] = gross_profit
    return sales


# ---------------------------------------------------------------------------
# Mesure : runtime + peak memory
# ---------------------------------------------------------------------------

def measure(func, df: pd.DataFrame, repeats: int = 3) -> dict:
    """
    Exécute func(df) `repeats` fois et retourne :
      - runtime_s  : temps moyen en secondes
      - peak_mib   : pic mémoire en MiB (mesuré sur la 1ère exécution)
    """
    # Peak memory — 1 seule mesure (tracemalloc a un overhead non négligeable)
    tracemalloc.start()
    func(df)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Runtime moyen sur `repeats` répétitions
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        func(df)
        times.append(time.perf_counter() - t0)

    return {
        "runtime_s": round(sum(times) / len(times), 4),
        "peak_mib":  round(peak / 1024 / 1024, 2),
    }


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------

def print_report(results: list[dict]) -> None:
    header = f"{'Taille':>10}  {'Méthode':>12}  {'Runtime (s)':>12}  {'Pic mém. (MiB)':>15}  {'Accélération':>13}"
    print("\n" + "=" * len(header))
    print(header)
    print("=" * len(header))
    for r in results:
        speedup = f"x{r['speedup']:.1f}" if r["speedup"] else "référence"
        print(
            f"{r['n']:>10,}  {r['method']:>12}  "
            f"{r['runtime_s']:>12.4f}  {r['peak_mib']:>15.2f}  {speedup:>13}"
        )
    print("=" * len(header))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    sizes = [50_000, 250_000]
    repeats = 3

    print(f"\nBenchmark — {repeats} répétitions par mesure")
    print("Génération des données synthétiques...")

    results = []

    for n in sizes:
        df = make_sales(n)

        loop_m = measure(calc_loop, df, repeats)
        vec_m  = measure(calc_vectorized, df, repeats)

        speedup = round(loop_m["runtime_s"] / vec_m["runtime_s"], 1) if vec_m["runtime_s"] > 0 else None

        results.append({"n": n, "method": "loop",        **loop_m, "speedup": None})
        results.append({"n": n, "method": "vectorized",  **vec_m,  "speedup": speedup})

        # Vérification numérique : les deux méthodes donnent les mêmes résultats
        out_loop = calc_loop(df)
        out_vec  = calc_vectorized(df)
        for col in ["net_revenue_mad", "total_cost_mad", "gross_profit_mad"]:
            max_diff = (out_loop[col].astype(float) - out_vec[col].astype(float)).abs().max()
            status = "OK" if max_diff <= 0.01 else f"DIFF={max_diff:.4f}"
            print(f"  n={n:,}  {col}: {status}  (diff max = {max_diff:.6f})")

    print_report(results)
    print("\nConclusion :")
    for r in results:
        if r["speedup"]:
            print(f"  n={r['n']:,} lignes : vectorized est {r['speedup']}x plus rapide que loop")


if __name__ == "__main__":
    main()
