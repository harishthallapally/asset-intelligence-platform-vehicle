#!/usr/bin/env python3
"""
Station-level equivalent of scripts/run_features.py + run_scoring.py +
run_risk.py + run_recommendations.py combined - runs all four stages against
charger_data/swap_records/peripheral_data aggregated by station_id, not
dock_id. See ai/features/station_engineering.py for why this is genuinely
new signal (HVAC/DOOR peripheral telemetry the dock-level pipeline drops
entirely).

Requires scripts/run_ingestion.py to have been run first.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.station_pipeline import (  # noqa: E402
    run_station_health_and_anomaly_scoring,
    run_station_predictive_risk,
    run_station_recommendations,
)
from ai.features.station_pipeline import run_station_feature_engineering  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    features_result = run_station_feature_engineering(settings.processed_data_dir)
    print(
        f"Station features: {features_result['station_count']} stations, "
        f"{features_result['daily_feature_rows']} daily rows"
    )

    scoring_result = run_station_health_and_anomaly_scoring(settings.processed_data_dir)
    print(f"Station health/anomaly: {scoring_result['health_scores']['classification'].value_counts().to_dict()}")

    risk_result = run_station_predictive_risk(settings.processed_data_dir)
    print(f"Station risk: {risk_result['risk']['risk_category'].value_counts().to_dict()}")

    run_station_recommendations(settings.processed_data_dir)

    print("\nStations by risk:")
    for _, row in risk_result["risk"].iterrows():
        print(
            f"  {row['station_id']}: risk={row['risk_score']}% ({row['risk_category']}, {row['priority']}) "
            f"— {row['likely_issue']}"
        )


if __name__ == "__main__":
    main()
