#!/usr/bin/env python3
"""Step 1: Ingest raw CSV sample data into processed Parquet tables."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.ingestion.pipeline import run_ingestion  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = run_ingestion(settings.raw_data_dir, settings.processed_data_dir)

    print("Ingestion complete.")
    print(f"  Assets registered: {result['asset_count']}")
    print(f"  Manifest: {result['manifest_path']}")
    print("  Tables written:")
    for table_name, path in result["tables_written"].items():
        print(f"    - {table_name}: {path}")

    for load_result in result["load_results"]:
        ranges = load_result.timestamp_range or {"n/a": "n/a"}
        range_str = ", ".join(f"{k}: {v}" for k, v in ranges.items())
        print(f"  {load_result.table_name}: {load_result.row_count} rows ({range_str})")


if __name__ == "__main__":
    main()
