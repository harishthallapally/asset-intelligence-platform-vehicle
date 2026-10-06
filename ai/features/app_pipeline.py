from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.features.app_engineering import (
    APP_BASELINE_METRICS,
    APP_MAX_METRICS,
    TREND_METRICS,
    build_app_daily_features,
    build_app_exit_attribution,
    build_app_version_attribution,
)
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.pipeline import write_parquet

SCORING_WINDOW_DAYS = 7


def compute_and_write_app_features(
    daily_features: pd.DataFrame,
    processed_data_dir: Path,
    telemetry: pd.DataFrame | None = None,
    exit_events: pd.DataFrame | None = None,
    master: pd.DataFrame | None = None,
) -> dict:
    """Software-asset equivalent of compute_and_write_vehicle_features().

    Two extra merges onto scoring_features that the other asset types have no
    use for: §20's attributed_version, and §8's exit attribution. Both are
    scoring-window facts rather than daily metrics - there is no sensible
    60-day baseline for "which release is this cohort on" - so they are joined
    here rather than becoming columns in daily_features.
    """
    baselines = compute_baselines(daily_features, metrics=APP_BASELINE_METRICS)
    latest_window = compute_latest_window(
        daily_features, window_days=SCORING_WINDOW_DAYS,
        metrics=APP_BASELINE_METRICS, max_metrics=APP_MAX_METRICS,
    )
    trends = compute_trends(daily_features, window_days=SCORING_WINDOW_DAYS, metrics=TREND_METRICS)

    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    # Cohort attributes the engines need but that are not daily metrics.
    # platform in particular drives §20's observability term in confidence -
    # an iOS cohort is genuinely less observable than an Android one (§9.2) and
    # the risk record has to be able to say so.
    if master is not None and not master.empty:
        attrs = [c for c in ("platform", "device_class", "manufacturer", "os_major", "region",
                             "install_count") if c in master.columns]
        scoring_features = scoring_features.merge(
            master[["asset_id", *attrs]], on="asset_id", how="left")

    # §19.3's exposure floor is a count of sessions actually observed, so it is
    # summed exactly here rather than reconstructed downstream from
    # compute_latest_window()'s MEAN daily sessions. On this dataset the two
    # agree to the session, because every cohort has a row for all seven days -
    # but mean x SCORING_WINDOW_DAYS silently assumes exactly that, and the
    # assumption fails for precisely the cohorts the floor exists to catch: one
    # reporting on five days out of seven has its exposure overstated by 40% by
    # the multiplication, and could be scored on evidence the floor was meant
    # to reject. Summing cannot be wrong in that way.
    window_start = daily_features["date"].max() - pd.Timedelta(days=SCORING_WINDOW_DAYS - 1)
    exposure = (
        daily_features[daily_features["date"] >= window_start]
        .groupby("asset_id", as_index=False)["sessions"].sum()
        .rename(columns={"sessions": "window_sessions"})
    )
    scoring_features = scoring_features.merge(exposure, on="asset_id", how="left")
    if telemetry is not None and not telemetry.empty:
        scoring_features = scoring_features.merge(
            build_app_version_attribution(telemetry, window_start), on="asset_id", how="left")
    if exit_events is not None and not exit_events.empty:
        scoring_features = scoring_features.merge(
            build_app_exit_attribution(exit_events, window_start), on="asset_id", how="left")

    outputs = {
        "app_daily_features": write_parquet(
            daily_features, processed_data_dir / "app_daily_features.parquet"
        ),
        "app_baselines": write_parquet(baselines, processed_data_dir / "app_baselines.parquet"),
        "app_scoring_features": write_parquet(
            scoring_features, processed_data_dir / "app_scoring_features.parquet"
        ),
    }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort_count": int(daily_features["asset_id"].nunique()),
        "daily_feature_rows": len(daily_features),
        "date_range": {
            "start": str(daily_features["date"].min()),
            "end": str(daily_features["date"].max()),
        },
        "outputs": outputs,
    }
    manifest_path = processed_data_dir / "app_feature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    return {
        "outputs": outputs,
        "manifest_path": str(manifest_path),
        "cohort_count": manifest["cohort_count"],
        "daily_feature_rows": manifest["daily_feature_rows"],
    }


def run_app_feature_engineering(processed_data_dir: Path) -> dict:
    """Returns a zero-count result rather than raising when the dataset has no
    software assets.

    Same contract and same reason as run_vehicle_feature_engineering(): the app
    tables are optional (ai/ingestion/schemas.py's OPTIONAL_CSV_FILES), and
    reset_demo() runs every asset type's feature stage unconditionally, so a
    missing-table exception here would take down /demo/reset for every
    hardware-only dataset in data/raw_datasets/.
    """
    empty = {"outputs": {}, "manifest_path": None, "cohort_count": 0, "daily_feature_rows": 0}
    try:
        telemetry = load_processed_table("app_telemetry")
        master = load_processed_table("app_cohort_master")
    except FileNotFoundError:
        return empty

    # app_exit_events is optional even where the other two exist: a Tier 1 feed
    # (§31) built from Play Vitals exports has rollups but no per-event records,
    # and that should degrade to "no screen attribution", not to "no scoring".
    try:
        exit_events = load_processed_table("app_exit_events")
    except FileNotFoundError:
        exit_events = None

    if master.empty or telemetry.empty:
        return empty

    daily_features = build_app_daily_features(
        {"app_telemetry": telemetry, "app_cohort_master": master}
    )
    if daily_features.empty:
        return empty

    return compute_and_write_app_features(
        daily_features, processed_data_dir,
        telemetry=telemetry, exit_events=exit_events, master=master,
    )
