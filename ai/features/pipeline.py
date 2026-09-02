from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_all_processed
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.engineering import build_asset_daily_features


def write_parquet(df: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return str(path)


def compute_and_write_features(daily_features: pd.DataFrame, processed_data_dir: Path) -> dict:
    """
    Baselines + scoring-features computation and writes, given an already-built
    daily_features frame. Factored out of run_feature_engineering() so step 8's
    demo orchestrator can re-score against a daily_features frame it has
    injected a degradation pattern into, without this function re-deriving
    daily_features from raw telemetry and silently discarding the injection.
    """
    baselines = compute_baselines(daily_features)
    latest_window = compute_latest_window(daily_features)
    trends = compute_trends(daily_features)

    # Merge latest + trends into a single scoring-ready feature set
    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    outputs = {
        "asset_daily_features": write_parquet(
            daily_features, processed_data_dir / "asset_daily_features.parquet"
        ),
        "asset_baselines": write_parquet(
            baselines, processed_data_dir / "asset_baselines.parquet"
        ),
        "asset_scoring_features": write_parquet(
            scoring_features, processed_data_dir / "asset_scoring_features.parquet"
        ),
    }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "asset_count": int(daily_features["asset_id"].nunique()),
        "daily_feature_rows": len(daily_features),
        "date_range": {
            "start": str(daily_features["date"].min()),
            "end": str(daily_features["date"].max()),
        },
        "outputs": outputs,
    }
    manifest_path = processed_data_dir / "feature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    return {
        "outputs": outputs,
        "manifest_path": str(manifest_path),
        "asset_count": manifest["asset_count"],
        "daily_feature_rows": manifest["daily_feature_rows"],
    }


def run_feature_engineering(processed_data_dir: Path) -> dict:
    tables = load_all_processed()
    daily_features = build_asset_daily_features(tables)
    return compute_and_write_features(daily_features, processed_data_dir)
