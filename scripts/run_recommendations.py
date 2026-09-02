#!/usr/bin/env python3
"""Step 5: Compute field recommendations (POC-06) from predictive risk."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.pipeline import run_recommendations  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = run_recommendations(settings.processed_data_dir)
    recs = result["recommendations"]

    print("Recommendation engine complete.")
    print(f"  Manifest: {result['manifest_path']}")
    print(f"  Outputs:")
    for name, path in result["outputs"].items():
        print(f"    - {name}: {path}")

    print("\n  Priority summary:")
    print(recs["priority"].value_counts().to_string())

    print("\n  Top 5 recommendations:")
    for _, row in recs.head(5).iterrows():
        print(f"    {row['asset_id']} [{row['priority']}] {row['likely_issue']} — SLA: {row['sla']}")
        print(f"      Checks: {row['suggested_checks']}")


if __name__ == "__main__":
    main()
