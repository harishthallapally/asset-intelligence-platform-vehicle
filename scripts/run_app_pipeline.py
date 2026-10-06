#!/usr/bin/env python3
"""Runs the full software-asset pipeline: features -> health/anomaly -> risk ->
recommendations. The software-side equivalent of run_vehicle_pipeline.py."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.app_pipeline import (  # noqa: E402
    run_app_health_and_anomaly_scoring,
    run_app_predictive_risk,
    run_app_recommendations,
)
from ai.features.app_pipeline import run_app_feature_engineering  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    out = settings.processed_data_dir

    features = run_app_feature_engineering(out)
    if not features["cohort_count"]:
        print("No software-asset data in the current dataset - nothing to score.")
        return
    print(f"Features:        {features['cohort_count']} cohorts, {features['daily_feature_rows']} daily rows")

    scoring = run_app_health_and_anomaly_scoring(out)
    print(f"Health:          {scoring['health_scores']['classification'].value_counts().to_dict()}")
    print(f"  not scored:    {scoring['not_scored_count']} (below the §19.3 exposure floor)")
    print(f"Anomaly:         {scoring['anomaly_scores']['severity'].value_counts().to_dict()}")

    risk = run_app_predictive_risk(out)
    print(f"Risk:            {risk['risk']['risk_category'].value_counts().to_dict()}")
    print(f"Scenarios:       {risk['risk']['scenario_id'].fillna('none').value_counts().to_dict()}")

    recs = run_app_recommendations(out)
    print(f"Recommendations: {recs['recommendations']['priority'].value_counts().to_dict()}")
    print(f"Actions:         {recs['recommendations']['action_class'].value_counts().to_dict()}")
    print(f"\nManifests written to {out}")


if __name__ == "__main__":
    main()
