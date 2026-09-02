"""
POC-03 equivalent, at charger granularity.

Dimensions are deliberately narrower than the dock engine's
(ai/engines/health.py): this scores the charger UNIT, so every check is a
power-electronics signal the charger itself owns. No battery-side metric
appears here - a degrading battery sitting in the dock must not drag the
charger's score down, and vice versa. See ai/features/charger_engineering.py's
module docstring for the dock-vs-charger distinction.
"""

from __future__ import annotations

import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.health import MetricCheck, compute_dimension_health_scores

CHARGER_HEALTH_WEIGHTS = {
    "thermal": 0.25,
    "power_delivery": 0.25,
    "efficiency": 0.20,
    "supply": 0.10,
    "reliability": 0.20,
}

CHARGER_HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "thermal": [
        MetricCheck("charger_temperature_mean", "high_bad"),
        MetricCheck("charger_temperature_max", "high_bad"),
    ],
    "power_delivery": [
        MetricCheck("output_power_mean", "low_bad"),
        MetricCheck("output_current_std", "either"),
    ],
    "efficiency": [
        MetricCheck("efficiency_mean", "low_bad"),
        MetricCheck("efficiency_min", "low_bad"),
    ],
    # Input side is the grid/supply feeding this unit. Weighted lowest because
    # an unstable feed is usually a site problem rather than a charger fault -
    # but it still belongs here, since it is the thing that distinguishes
    # "this charger is failing" from "this charger is being fed badly".
    "supply": [
        MetricCheck("input_voltage_std", "either"),
    ],
    "reliability": [
        MetricCheck("fault_count", "high_bad"),
        MetricCheck("offline_rate", "high_bad"),
    ],
}


def compute_charger_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    """Thin wrapper over the shared vectorized engine (ai/engines/health.py) -
    scoring_features/baselines carry the composite charger key in an
    `asset_id` column (same convention as the battery and station pipelines),
    so this just renames the output back to `charger_uid`."""
    result = compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("charger", CHARGER_HEALTH_WEIGHTS),
        checks=CHARGER_HEALTH_CHECKS,
    )
    return result.rename(columns={"asset_id": "charger_uid"})
