#!/usr/bin/env python3
"""Step 3: Compute asset health and anomaly scores."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.pipeline import run_health_and_anomaly_scoring  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = run_health_and_anomaly_scoring(settings.processed_data_dir)

    print("Health & anomaly scoring complete.")
    print(f"  Manifest: {result['manifest_path']}")
    print(f"  Outputs:")
    for name, path in result["outputs"].items():
        print(f"    - {name}: {path}")

    print("\n  Health summary:")
    print(result["health_scores"]["classification"].value_counts().to_string())

    print("\n  Top 5 anomalies:")
    top = result["anomaly_scores"].head(5)
    for _, row in top.iterrows():
        print(f"    {row['asset_id']}: score={row['anomaly_score']}, severity={row['severity']}")
        print(f"      Signals: {row['detected_signals']}")


if __name__ == "__main__":
    main()
