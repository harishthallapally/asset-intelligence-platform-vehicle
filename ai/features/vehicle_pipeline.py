from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.asset_config import active_vehicle_models
from ai.datastore import load_processed_table
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.pipeline import write_parquet
from ai.features.vehicle_engineering import (
    TREND_METRICS,
    VEHICLE_BASELINE_METRICS,
    VEHICLE_MAX_METRICS,
    build_vehicle_daily_features,
)


def compute_and_write_vehicle_features(daily_features: pd.DataFrame, processed_data_dir: Path) -> dict:
    """2W EV equivalent of ai/features/battery_pipeline.py's
    compute_and_write_battery_features(). Kept as its own function rather than
    a parameterised shared one for the same reason that one is: step 8's demo
    orchestrator calls each asset type's feature stage independently (see
    DRIFT_TARGETS in ai/demo/orchestration.py) and threading a metrics config
    through a single shared function would make that wiring harder to read,
    not easier."""
    baselines = compute_baselines(daily_features, metrics=VEHICLE_BASELINE_METRICS)
    latest_window = compute_latest_window(
        daily_features, metrics=VEHICLE_BASELINE_METRICS, max_metrics=VEHICLE_MAX_METRICS
    )
    trends = compute_trends(daily_features, metrics=TREND_METRICS)

    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    outputs = {
        "vehicle_daily_features": write_parquet(
            daily_features, processed_data_dir / "vehicle_daily_features.parquet"
        ),
        "vehicle_baselines": write_parquet(baselines, processed_data_dir / "vehicle_baselines.parquet"),
        "vehicle_scoring_features": write_parquet(
            scoring_features, processed_data_dir / "vehicle_scoring_features.parquet"
        ),
    }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "vehicle_count": int(daily_features["asset_id"].nunique()),
        "daily_feature_rows": len(daily_features),
        "date_range": {
            "start": str(daily_features["date"].min()),
            "end": str(daily_features["date"].max()),
        },
        "outputs": outputs,
    }
    manifest_path = processed_data_dir / "vehicle_feature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    return {
        "outputs": outputs,
        "manifest_path": str(manifest_path),
        "vehicle_count": manifest["vehicle_count"],
        "daily_feature_rows": manifest["daily_feature_rows"],
    }


def run_vehicle_feature_engineering(processed_data_dir: Path) -> dict:
    """Returns a zero-count result rather than raising when the current
    dataset has no vehicles.

    Vehicle tables are optional (ai/ingestion/schemas.py's
    OPTIONAL_CSV_FILES), so this stage has to be a no-op on the QIS-only
    datasets - reset_demo() runs every asset type's feature stage
    unconditionally, and a missing-table exception there would take down the
    whole /demo/reset for datasets that are perfectly valid."""
    try:
        telemetry = load_processed_table("vehicle_telemetry")
        master = load_processed_table("vehicle_master")
    except FileNotFoundError:
        return {"outputs": {}, "manifest_path": None, "vehicle_count": 0, "daily_feature_rows": 0}

    # §25 keeps Phase 1 to 2W. A class that is configured but inactive is
    # excluded here rather than in the engines, so an inactive class costs
    # nothing downstream and its rows never reach a baseline.
    active_sub_types = {m.asset_sub_type for m in active_vehicle_models()}
    if "asset_sub_type" in master.columns:
        master = master[master["asset_sub_type"].isin(active_sub_types)]
        telemetry = telemetry[telemetry["asset_id"].isin(set(master["asset_id"]))]

    if master.empty or telemetry.empty:
        return {"outputs": {}, "manifest_path": None, "vehicle_count": 0, "daily_feature_rows": 0}

    daily_features = build_vehicle_daily_features(
        {"vehicle_telemetry": telemetry, "vehicle_master": master}
    )
    return compute_and_write_vehicle_features(daily_features, processed_data_dir)
