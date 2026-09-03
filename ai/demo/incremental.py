"""
Scoped ("incremental") rescore - the live-update path's alternative to
re-deriving the whole fleet every background tick.

Why this exists: ai/demo/orchestration.py's live-update cycle only ever
changes a small batch of assets per tick (see DRIFT_ASSET_COUNTS /
CAMPAIGN_POOL_COUNTS - roughly 100 of 3,124 batteries), but the whole-fleet
pipeline it originally called re-computed baselines, trends, health, anomaly,
risk and recommendations for EVERY asset, every 2 minutes. That is what made
each tick's peak allocation large enough to OOM a 1GB Railway container.

This module recomputes exactly the touched assets and merges their new rows
back over the existing full tables. Safe to do because every scoring engine
in ai/engines/* is strictly row-independent - each asset's scores depend only
on its own scoring-features row and its own baseline row (verified: no rank,
quantile, percentile or fleet-wide aggregate anywhere in those engines). An
untouched asset therefore recomputes to exactly the value already on disk, so
skipping it changes nothing.

Two invariants this code must hold, both learned the hard way:

1. `as_of` MUST be the fleet-wide max date, not the subset's own max. The
   feature functions derive their window's right edge from the frame handed
   to them (ai/features/baselines.py), so a subset whose newest row predates
   the fleet's newest row would silently score against a shifted window.

2. Merged tables MUST be re-sorted the way their engine sorts them. Each
   engine returns a sorted frame (health ascending by score, anomaly/risk
   descending, recommendations by priority then risk) and downstream readers
   - manifest `.head(5)` blocks, repository "top N" queries - take the head
   of the table as-is.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.engines.anomaly import compute_anomaly_scores
from ai.engines.battery_anomaly import compute_battery_anomaly_scores
from ai.engines.battery_health import compute_battery_health_scores
from ai.engines.battery_recommendations import compute_battery_recommendations
from ai.engines.battery_risk import compute_battery_predictive_risk
from ai.engines.charger_anomaly import compute_charger_anomaly_scores
from ai.engines.charger_health import compute_charger_health_scores
from ai.engines.charger_recommendations import compute_charger_recommendations
from ai.engines.charger_risk import compute_charger_predictive_risk
from ai.engines.health import compute_health_scores
from ai.engines.recommendations import compute_recommendations
from ai.engines.risk import compute_predictive_risk
from ai.engines.station_anomaly import compute_station_anomaly_scores
from ai.engines.station_health import compute_station_health_scores
from ai.engines.station_recommendations import compute_station_recommendations
from ai.engines.station_risk import compute_station_predictive_risk
from ai.engines.vehicle_anomaly import compute_vehicle_anomaly_scores
from ai.engines.vehicle_health import compute_vehicle_health_scores
from ai.engines.vehicle_recommendations import compute_vehicle_recommendations
from ai.engines.vehicle_risk import compute_vehicle_predictive_risk
from ai.features.baselines import (
    BASELINE_METRICS,
    TREND_METRICS,
    compute_baselines,
    compute_latest_window,
    compute_trends,
)
from ai.features.battery_engineering import BATTERY_BASELINE_METRICS
from ai.features.battery_engineering import TREND_METRICS as BATTERY_TREND_METRICS
from ai.features.battery_pipeline import BATTERY_MAX_METRICS
from ai.features.charger_engineering import CHARGER_BASELINE_METRICS
from ai.features.charger_engineering import TREND_METRICS as CHARGER_TREND_METRICS
from ai.features.charger_pipeline import CHARGER_MAX_METRICS
from ai.features.vehicle_engineering import TREND_METRICS as VEHICLE_TREND_METRICS
from ai.features.vehicle_engineering import VEHICLE_BASELINE_METRICS, VEHICLE_MAX_METRICS
from ai.features.pipeline import write_parquet
from ai.features.station_engineering import STATION_BASELINE_METRICS, STATION_MAX_METRICS
from ai.features.station_engineering import TREND_METRICS as STATION_TREND_METRICS

# Sort specs mirror each engine's own final sort_values() call - see the
# module docstring's invariant 2.
_HEALTH_SORT = (["health_score"], [True])
_ANOMALY_SORT = (["anomaly_score"], [False])
_RISK_SORT = (["risk_score"], [False])
_RECS_SORT = (["priority", "risk_score"], [True, False])

INCREMENTAL_TARGETS: dict[str, dict] = {
    "dock": {
        "daily_features_table": "asset_daily_features",
        "baselines_table": "asset_baselines",
        "scoring_features_table": "asset_scoring_features",
        "health_table": "asset_health_scores",
        "anomaly_table": "asset_anomaly_scores",
        "risk_table": "asset_predictive_risk",
        "recommendations_table": "asset_recommendations",
        "id_col": "asset_id",
        "baseline_metrics": BASELINE_METRICS,
        "trend_metrics": TREND_METRICS,
        "max_metrics": None,  # compute_latest_window's dock-level default
        "compute_health": compute_health_scores,
        "compute_anomaly": compute_anomaly_scores,
        "compute_risk": compute_predictive_risk,
        "compute_recommendations": compute_recommendations,
    },
    "battery": {
        "daily_features_table": "battery_daily_features",
        "baselines_table": "battery_baselines",
        "scoring_features_table": "battery_scoring_features",
        "health_table": "battery_health_scores",
        "anomaly_table": "battery_anomaly_scores",
        "risk_table": "battery_predictive_risk",
        "recommendations_table": "battery_recommendations",
        "id_col": "battery_id",
        "baseline_metrics": BATTERY_BASELINE_METRICS,
        "trend_metrics": BATTERY_TREND_METRICS,
        "max_metrics": BATTERY_MAX_METRICS,
        "compute_health": compute_battery_health_scores,
        "compute_anomaly": compute_battery_anomaly_scores,
        "compute_risk": compute_battery_predictive_risk,
        "compute_recommendations": compute_battery_recommendations,
    },
    "charger": {
        "daily_features_table": "charger_daily_features",
        "baselines_table": "charger_baselines",
        "scoring_features_table": "charger_scoring_features",
        "health_table": "charger_health_scores",
        "anomaly_table": "charger_anomaly_scores",
        "risk_table": "charger_predictive_risk",
        "recommendations_table": "charger_recommendations",
        "id_col": "charger_uid",
        "baseline_metrics": CHARGER_BASELINE_METRICS,
        "trend_metrics": CHARGER_TREND_METRICS,
        "max_metrics": CHARGER_MAX_METRICS,
        "compute_health": compute_charger_health_scores,
        "compute_anomaly": compute_charger_anomaly_scores,
        "compute_risk": compute_charger_predictive_risk,
        "compute_recommendations": compute_charger_recommendations,
    },
    "station": {
        "daily_features_table": "station_daily_features",
        "baselines_table": "station_baselines",
        "scoring_features_table": "station_scoring_features",
        "health_table": "station_health_scores",
        "anomaly_table": "station_anomaly_scores",
        "risk_table": "station_predictive_risk",
        "recommendations_table": "station_recommendations",
        "id_col": "station_id",
        "baseline_metrics": STATION_BASELINE_METRICS,
        "trend_metrics": STATION_TREND_METRICS,
        "max_metrics": STATION_MAX_METRICS,
        "compute_health": compute_station_health_scores,
        "compute_anomaly": compute_station_anomaly_scores,
        "compute_risk": compute_station_predictive_risk,
        "compute_recommendations": compute_station_recommendations,
    },
    "vehicle": {
        "daily_features_table": "vehicle_daily_features",
        "baselines_table": "vehicle_baselines",
        "scoring_features_table": "vehicle_scoring_features",
        "health_table": "vehicle_health_scores",
        "anomaly_table": "vehicle_anomaly_scores",
        "risk_table": "vehicle_predictive_risk",
        "recommendations_table": "vehicle_recommendations",
        # A vehicle's score tables key on asset_id, unlike battery/station -
        # §5 names the telemetry id column asset_id, so nothing is ever
        # renamed on the way out of the vehicle engines.
        "id_col": "asset_id",
        "baseline_metrics": VEHICLE_BASELINE_METRICS,
        "trend_metrics": VEHICLE_TREND_METRICS,
        "max_metrics": VEHICLE_MAX_METRICS,
        "compute_health": compute_vehicle_health_scores,
        "compute_anomaly": compute_vehicle_anomaly_scores,
        "compute_risk": compute_vehicle_predictive_risk,
        "compute_recommendations": compute_vehicle_recommendations,
    },
}


def _upsert(full: pd.DataFrame, subset: pd.DataFrame, id_col: str, sort: tuple) -> pd.DataFrame:
    """Replace `full`'s rows for the ids present in `subset`, append any that
    are new, then restore the engine's own ordering. Columns are reindexed to
    `full`'s so a concat can't reorder or drop them."""
    if full.empty:
        result = subset
    else:
        subset = subset.reindex(columns=full.columns)
        keep = full[~full[id_col].isin(subset[id_col])]
        result = pd.concat([keep, subset], ignore_index=True)
    by, ascending = sort
    by = [c for c in by if c in result.columns]
    if by:
        result = result.sort_values(by=by, ascending=ascending[: len(by)])
    return result.reset_index(drop=True)


def rescore_touched(
    kind: str,
    processed_data_dir: Path,
    daily_features: pd.DataFrame,
    touched_ids: list[str],
) -> None:
    """Recompute features + all four score tables for `touched_ids` only, then
    merge those rows over the existing full tables and write.

    `daily_features` is the FULL, already-mutated frame - it still gets written
    whole (parquet has no in-place row update), but nothing downstream of it is
    recomputed fleet-wide."""
    if not touched_ids:
        return
    cfg = INCREMENTAL_TARGETS[kind]
    id_col = cfg["id_col"]

    # Invariant 1 (see module docstring): anchor every window to the fleet's
    # newest date, taken from the full frame, before slicing to the subset.
    as_of = daily_features["date"].max()
    touched = set(touched_ids)
    sub_daily = daily_features[daily_features["asset_id"].isin(touched)]
    if sub_daily.empty:
        return

    # --- features, for the touched assets only -----------------------------
    sub_baselines = compute_baselines(sub_daily, metrics=cfg["baseline_metrics"], as_of=as_of)
    sub_latest = compute_latest_window(
        sub_daily, metrics=cfg["baseline_metrics"], max_metrics=cfg["max_metrics"], as_of=as_of
    )
    sub_trends = compute_trends(sub_daily, metrics=cfg["trend_metrics"], as_of=as_of)
    sub_scoring = sub_latest.merge(sub_trends, on="asset_id", how="left")

    # scoring_features/baselines key on `asset_id` for every asset type (see
    # ai/features/battery_engineering.py's docstring), unlike the score tables
    # below which use battery_id/station_id.
    baselines_full = _upsert(load_processed_table(cfg["baselines_table"]), sub_baselines, "asset_id", ([], []))
    scoring_full = _upsert(load_processed_table(cfg["scoring_features_table"]), sub_scoring, "asset_id", ([], []))

    write_parquet(daily_features, processed_data_dir / f"{cfg['daily_features_table']}.parquet")
    write_parquet(baselines_full, processed_data_dir / f"{cfg['baselines_table']}.parquet")
    write_parquet(scoring_full, processed_data_dir / f"{cfg['scoring_features_table']}.parquet")

    # --- scores, for the touched assets only -------------------------------
    sub_health = cfg["compute_health"](sub_scoring, sub_baselines)
    sub_anomaly = cfg["compute_anomaly"](sub_scoring, sub_baselines)
    sub_risk = cfg["compute_risk"](sub_health, sub_anomaly)
    sub_recs = cfg["compute_recommendations"](sub_risk)

    for table_key, sub, sort in (
        ("health_table", sub_health, _HEALTH_SORT),
        ("anomaly_table", sub_anomaly, _ANOMALY_SORT),
        ("risk_table", sub_risk, _RISK_SORT),
        ("recommendations_table", sub_recs, _RECS_SORT),
    ):
        merged = _upsert(load_processed_table(cfg[table_key]), sub, id_col, sort)
        write_parquet(merged, processed_data_dir / f"{cfg[table_key]}.parquet")
