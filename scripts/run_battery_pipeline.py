#!/usr/bin/env python3
"""
Battery-level equivalent of scripts/run_features.py + run_scoring.py +
run_risk.py + run_recommendations.py combined - runs all four stages against
battery_data/charger_data/swap_records directly (grouped by battery_id, not
by dock), since a battery moves between docks and its health should follow
the battery, not whichever dock it's currently plugged into.

Requires scripts/run_ingestion.py to have been run first (needs the raw
processed tables it produces).
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.battery_pipeline import (  # noqa: E402
    run_battery_health_and_anomaly_scoring,
    run_battery_predictive_risk,
    run_battery_recommendations,
)
from ai.features.battery_pipeline import run_battery_feature_engineering  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    features_result = run_battery_feature_engineering(settings.processed_data_dir)
    print(f"Battery features: {features_result['battery_count']} batteries, "
          f"{features_result['daily_feature_rows']} daily rows")

    scoring_result = run_battery_health_and_anomaly_scoring(settings.processed_data_dir)
    print(f"Battery health/anomaly: {scoring_result['health_scores']['classification'].value_counts().to_dict()}")

    risk_result = run_battery_predictive_risk(settings.processed_data_dir)
    print(f"Battery risk: {risk_result['risk']['risk_category'].value_counts().to_dict()}")

    run_battery_recommendations(settings.processed_data_dir)

    print("\nTop 5 at-risk batteries:")
    top = risk_result["risk"].head(5)
    for _, row in top.iterrows():
        print(
            f"  {row['battery_id']}: risk={row['risk_score']}% ({row['risk_category']}, {row['priority']}) "
            f"— {row['likely_issue']}"
        )


if __name__ == "__main__":
    main()
