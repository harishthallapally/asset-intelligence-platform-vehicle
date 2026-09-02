#!/usr/bin/env python3
"""Step 4: Compute predictive risk (POC-05) from health + anomaly scores."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.pipeline import run_predictive_risk  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = run_predictive_risk(settings.processed_data_dir)
    risk = result["risk"]

    print("Predictive risk scoring complete.")
    print(f"  Manifest: {result['manifest_path']}")
    print(f"  Outputs:")
    for name, path in result["outputs"].items():
        print(f"    - {name}: {path}")

    print("\n  Risk category summary:")
    print(risk["risk_category"].value_counts().to_string())

    print("\n  Top 5 at-risk assets:")
    for _, row in risk.head(5).iterrows():
        print(
            f"    {row['asset_id']}: risk={row['risk_score']}% ({row['risk_category']}, {row['priority']})"
            f" — {row['likely_issue']} — window: {row['prediction_window']}"
        )


if __name__ == "__main__":
    main()
