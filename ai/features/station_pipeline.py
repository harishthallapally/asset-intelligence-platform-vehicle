from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.pipeline import write_parquet
from ai.features.station_engineering import (
    STATION_BASELINE_METRICS,
    STATION_MAX_METRICS,
    TREND_METRICS,
    build_station_daily_features,
)


def compute_and_write_station_features(daily_features: pd.DataFrame, processed_data_dir: Path) -> dict:
    """Station-metric equivalent of ai/features/battery_pipeline.py's
    compute_and_write_battery_features() - kept separate so step 8's demo
    orchestrator can run each asset type independently."""
    baselines = compute_baselines(daily_features, metrics=STATION_BASELINE_METRICS)
    latest_window = compute_latest_window(
        daily_features, metrics=STATION_BASELINE_METRICS, max_metrics=STATION_MAX_METRICS
    )
    trends = compute_trends(daily_features, metrics=TREND_METRICS)

    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    outputs = {
        "station_daily_features": write_parquet(
            daily_features, processed_data_dir / "station_daily_features.parquet"
        ),
        "station_baselines": write_parquet(baselines, processed_data_dir / "station_baselines.parquet"),
        "station_scoring_features": write_parquet(
            scoring_features, processed_data_dir / "station_scoring_features.parquet"
        ),
    }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "station_count": int(daily_features["asset_id"].nunique()),
        "daily_feature_rows": len(daily_features),
        "date_range": {
            "start": str(daily_features["date"].min()),
            "end": str(daily_features["date"].max()),
        },
        "outputs": outputs,
    }
    manifest_path = processed_data_dir / "station_feature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    return {
        "outputs": outputs,
        "manifest_path": str(manifest_path),
        "station_count": manifest["station_count"],
        "daily_feature_rows": manifest["daily_feature_rows"],
    }


def run_station_feature_engineering(processed_data_dir: Path) -> dict:
    tables = {
        "charger_data": load_processed_table("charger_data"),
        "swap_records": load_processed_table("swap_records"),
        "peripheral_data": load_processed_table("peripheral_data"),
    }
    daily_features = build_station_daily_features(tables)
    return compute_and_write_station_features(daily_features, processed_data_dir)
