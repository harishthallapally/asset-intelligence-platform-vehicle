"""
POC-03 equivalent, at battery granularity.

Dimensions differ from the dock-level engine (ai/engines/health.py) because a
battery's failure modes aren't the same as a dock's: no "connectivity"
dimension (that's the charger/dock's concern), but a dedicated cell-balance
and capacity (state-of-health) dimension, since those are the two classic
battery-degradation signals and map directly to the "Cell Imbalance" /
capacity-loss failure reasons a battery-swap operator actually cares about.
"""

from __future__ import annotations

import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.health import MetricCheck, compute_dimension_health_scores

BATTERY_HEALTH_WEIGHTS = {
    "thermal": 0.25,
    "cell_balance": 0.20,
    "capacity": 0.20,
    "charging_electrical": 0.20,
    "operational": 0.15,
}

BATTERY_HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "thermal": [
        MetricCheck("battery_temperature_mean", "high_bad"),
    ],
    "cell_balance": [
        MetricCheck("cell_voltage_delta_mean", "high_bad"),
    ],
    "capacity": [
        MetricCheck("soh_mean", "low_bad"),
    ],
    "charging_electrical": [
        # 4pp floor: measured, the healthy fleet's own p90 efficiency drop is
        # 11.8pp against a 1.6pp baseline std, while the charging-anomaly
        # cohort drops a median 18.9pp. The floor puts a healthy pack at 2.9
        # sigma and a genuine fault at 4.7, so the fault still separates while
        # ordinary charger-to-charger variation stops reading as degradation.
        MetricCheck("efficiency_mean", "low_bad", min_std=4.0),
        MetricCheck("output_current_std", "either"),
    ],
    "operational": [
        MetricCheck("swap_success_rate", "low_bad"),
        MetricCheck("bms_fault_count", "high_bad"),
    ],
}


def compute_battery_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    """Thin wrapper over the shared vectorized engine (ai/engines/health.py)
    - scoring_features/baselines carry the battery_id in an `asset_id`
    column (see ai/features/battery_engineering.py's module docstring for
    why), so this just renames the output back to `battery_id`."""
    result = compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("battery", BATTERY_HEALTH_WEIGHTS),
        checks=BATTERY_HEALTH_CHECKS,
    )
    return result.rename(columns={"asset_id": "battery_id"})
