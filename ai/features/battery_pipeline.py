from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.battery_engineering import (
    BATTERY_BASELINE_METRICS,
    TREND_METRICS,
    build_battery_daily_features,
)
from ai.features.pipeline import write_parquet

BATTERY_MAX_METRICS = ["battery_temperature_max", "cell_voltage_delta_max", "bms_fault_count", "charger_fault_count"]


def compute_and_write_battery_features(daily_features: pd.DataFrame, processed_data_dir: Path) -> dict:
    """Battery-metric equivalent of ai/features/pipeline.py's
    compute_and_write_features() - kept separate (rather than reusing that
    function with parameters) so step 8's demo orchestrator can call each
    asset type independently without threading a metrics config through a
    shared function."""
    baselines = compute_baselines(daily_features, metrics=BATTERY_BASELINE_METRICS)
    latest_window = compute_latest_window(
        daily_features, metrics=BATTERY_BASELINE_METRICS, max_metrics=BATTERY_MAX_METRICS
    )
    trends = compute_trends(daily_features, metrics=TREND_METRICS)

    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    outputs = {
        "battery_daily_features": write_parquet(
            daily_features, processed_data_dir / "battery_daily_features.parquet"
        ),
        "battery_baselines": write_parquet(baselines, processed_data_dir / "battery_baselines.parquet"),
        "battery_scoring_features": write_parquet(
            scoring_features, processed_data_dir / "battery_scoring_features.parquet"
        ),
    }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "battery_count": int(daily_features["asset_id"].nunique()),
        "daily_feature_rows": len(daily_features),
        "date_range": {
            "start": str(daily_features["date"].min()),
            "end": str(daily_features["date"].max()),
        },
        "outputs": outputs,
    }
    manifest_path = processed_data_dir / "battery_feature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    return {
        "outputs": outputs,
        "manifest_path": str(manifest_path),
        "battery_count": manifest["battery_count"],
        "daily_feature_rows": manifest["daily_feature_rows"],
    }


def run_battery_feature_engineering(processed_data_dir: Path) -> dict:
    tables = {
        "battery_data": load_processed_table("battery_data"),
        "charger_data": load_processed_table("charger_data"),
        "swap_records": load_processed_table("swap_records"),
    }
    daily_features = build_battery_daily_features(tables)
    return compute_and_write_battery_features(daily_features, processed_data_dir)
