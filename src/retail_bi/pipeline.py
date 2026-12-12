"""Pipeline ETL complet : extract → transform → load."""
import subprocess
import sys
import time
from pathlib import Path


def run_step(label: str, module: str) -> None:
    print(f"\n{'='*50}")
    print(f"  {label}")
    print(f"{'='*50}")
    t0 = time.time()
    result = subprocess.run(
        [sys.executable, "-m", module],
        cwd=Path(__file__).resolve().parents[2]
    )
    if result.returncode != 0:
        print(f"\n[FAILED] {label}")
        sys.exit(1)
    print(f"[OK] {label} — {time.time() - t0:.1f}s")


def main() -> None:
    t0 = time.time()
    print("\nATLAS RETAIL BI — PIPELINE ETL")

    run_step("1/3  EXTRACT   (raw Parquet)", "retail_bi.extract")
    run_step("2/3  TRANSFORM (processed + quality gate)", "retail_bi.transform")
    run_step("3/3  LOAD      (DuckDB warehouse)", "retail_bi.load")

    print(f"\nPIPELINE COMPLETED — {time.time() - t0:.1f}s total\n")


if __name__ == "__main__":
    main()
