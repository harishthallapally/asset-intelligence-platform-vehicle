"""
POC-03 equivalent at 2W EV granularity - Phase 1 addendum §11 (the health
dimensions and their weights) and §12 ("the platform should not use the same
health formula for every asset").

The six dimensions and their weights come straight from §11's table. They are
resolved through ai/asset_config.py on every call, so config/asset_models.json
is the live definition and §11's "the weights must be configurable" is
satisfied at runtime rather than at deploy time.

VEHICLE_HEALTH_WEIGHTS below mirrors that table in code as a fallback. Phase 1
originally treated config as the ONLY definition for 2W EV; that is revised
here deliberately. A missing or unreadable config file should not silently
disable an entire asset type when it disables none of the other four, and
having the shipped default visible next to the checks it weights is easier to
review than a JSON file in another directory. Config still wins whenever it
is present.

Dimension membership is where the asset-specific judgement lives:

  - `battery` covers the pack's own condition (§6 "Battery"), including
    charging duration - §7's battery-thermal pattern lists rising charge time
    as a symptom of the pack, not of the charger.
  - `energy_efficiency` owns consumption AND range together, because §8's
    degradation pattern is precisely the pair moving in opposite directions;
    splitting them across dimensions would dilute both halves of one signal.
  - `connectivity` scores uptime / offline rate / comm errors and deliberately
    NOT reading_count or max_gap_minutes. Those two are constant for a
    regular reporter, so their baseline standard deviation is zero, and the
    shared z-score's std==0 convention caps any deviation at ±1.0 - below the
    ±1.5 a check needs to register at all. They are still computed and
    surfaced for §18's Asset 360, and ai/engines/vehicle_anomaly.py picks
    reading_count up as a TREND signal, where no baseline std is involved and
    it separates cleanly.
  - `vehicle_performance` is speed and utilisation - §6's "vehicle usage
    pattern" and §9's "performance down". utilisation_index is checked in
    BOTH directions: a vehicle that suddenly runs far more or far less than
    its own norm is a usage-pattern deviation either way, and which one is
    bad depends on operational context this engine does not have.
"""

from __future__ import annotations

import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.health import MetricCheck, compute_dimension_health_scores

# §11's table, verbatim. Overridable via config/asset_models.json.
VEHICLE_HEALTH_WEIGHTS = {
    "battery": 0.30,
    "motor": 0.20,
    "energy_efficiency": 0.15,
    "vehicle_performance": 0.15,
    "connectivity": 0.10,
    "operational": 0.10,
}

VEHICLE_HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "battery": [
        MetricCheck("battery_temperature_mean", "high_bad"),
        MetricCheck("battery_temperature_max", "high_bad"),
        MetricCheck("charging_duration_mean", "high_bad"),
    ],
    "motor": [
        MetricCheck("motor_temperature_mean", "high_bad"),
        MetricCheck("motor_temperature_max", "high_bad"),
        MetricCheck("motor_current_mean", "high_bad"),
    ],
    "energy_efficiency": [
        MetricCheck("energy_per_km", "high_bad"),
        MetricCheck("range_full_estimate", "low_bad"),
    ],
    "vehicle_performance": [
        MetricCheck("vehicle_speed_mean", "low_bad"),
        MetricCheck("utilisation_index", "either"),
    ],
    "connectivity": [
        MetricCheck("connectivity_uptime", "low_bad"),
        MetricCheck("offline_rate", "high_bad"),
        MetricCheck("comm_error_count", "high_bad"),
    ],
    "operational": [
        MetricCheck("error_count", "high_bad"),
        MetricCheck("deep_discharge_count", "high_bad"),
    ],
}


def compute_vehicle_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    """Thin wrapper over the shared vectorized engine (ai/engines/health.py).

    Unlike the battery engine, no column rename is needed on the way out:
    vehicle telemetry carries §5's own `asset_id` field name end to end, so
    the id column is already what every consumer expects."""
    return compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("2W_EV", VEHICLE_HEALTH_WEIGHTS),
        checks=VEHICLE_HEALTH_CHECKS,
    )
