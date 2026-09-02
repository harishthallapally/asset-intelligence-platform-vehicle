"""
POC-03 equivalent, at station granularity.

Dimensions map to requirements §6.4's "Station Performance Degradation"
scenario (swap success ↓, charging duration ↑, error events ↑, station
throughput ↓) plus an environment dimension from HVAC telemetry that no
other engine in this codebase consumes - see
ai/features/station_engineering.py.
"""

from __future__ import annotations

import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.health import MetricCheck, compute_dimension_health_scores

STATION_HEALTH_WEIGHTS = {
    "throughput": 0.35,
    "charging": 0.20,
    "environment": 0.20,
    "reliability": 0.25,
}

STATION_HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "throughput": [
        MetricCheck("swap_count", "low_bad"),
        MetricCheck("swap_success_rate", "low_bad"),
    ],
    "charging": [
        MetricCheck("charging_duration_mean", "high_bad"),
        MetricCheck("charger_fault_count", "high_bad"),
    ],
    "environment": [
        MetricCheck("hvac_temperature_mean", "high_bad"),
        MetricCheck("hvac_humidity_mean", "high_bad"),
    ],
    "reliability": [
        MetricCheck("alert_count", "high_bad"),
        MetricCheck("critical_alert_count", "high_bad"),
    ],
}


def compute_station_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    """Thin wrapper over the shared vectorized engine (ai/engines/health.py)
    - scoring_features/baselines carry the station_id in an `asset_id`
    column (same convention as the battery pipeline), so this just renames
    the output back to `station_id`."""
    result = compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("station", STATION_HEALTH_WEIGHTS),
        checks=STATION_HEALTH_CHECKS,
    )
    return result.rename(columns={"asset_id": "station_id"})
