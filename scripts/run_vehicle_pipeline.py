#!/usr/bin/env python3
"""Runs the full 2W EV pipeline: features -> health/anomaly -> risk ->
recommendations. The vehicle-side equivalent of run_battery_pipeline.py."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.vehicle_pipeline import (  # noqa: E402
    run_vehicle_health_and_anomaly_scoring,
    run_vehicle_predictive_risk,
    run_vehicle_recommendations,
)
from ai.features.vehicle_pipeline import run_vehicle_feature_engineering  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    out = settings.processed_data_dir

    features = run_vehicle_feature_engineering(out)
    if not features["vehicle_count"]:
        print("No 2W EV data in the current dataset - nothing to score.")
        return
    print(f"Features:        {features['vehicle_count']} vehicles, {features['daily_feature_rows']} daily rows")

    scoring = run_vehicle_health_and_anomaly_scoring(out)
    print(f"Health:          {scoring['health_scores']['classification'].value_counts().to_dict()}")
    print(f"Anomaly:         {scoring['anomaly_scores']['severity'].value_counts().to_dict()}")

    risk = run_vehicle_predictive_risk(out)
    print(f"Risk:            {risk['risk']['risk_category'].value_counts().to_dict()}")
    print(f"Scenarios:       {risk['risk']['scenario_id'].fillna('none').value_counts().to_dict()}")

    recs = run_vehicle_recommendations(out)
    print(f"Recommendations: {recs['recommendations']['priority'].value_counts().to_dict()}")
    print(f"\nManifests written to {out}")


if __name__ == "__main__":
    main()
