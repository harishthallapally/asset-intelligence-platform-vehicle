from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.scoring_utils import classify_health, deviation_penalty_vectorized, z_score_vectorized

# Weights from requirements (POC-03)
HEALTH_WEIGHTS = {
    "temperature": 0.25,
    "charging": 0.25,
    "electrical": 0.20,
    "connectivity": 0.10,
    "operational": 0.20,
}


@dataclass(frozen=True)
class MetricCheck:
    metric: str
    direction: str  # high_bad | low_bad | either
    # Floor on the baseline standard deviation, in the metric's own units.
    #
    # A z-score assumes the baseline spread describes the metric's normal
    # range. That breaks for a metric whose day-to-day spread is far tighter
    # than its operationally meaningful variation: battery efficiency has a
    # baseline std of 1.6 percentage points, but a healthy pack still drops
    # 11.8pp at p90 simply by being charged on a different unit. Scored
    # literally that is 6.5 sigma and costs ~97 of the metric's 100 points, so
    # 666 perfectly healthy batteries fell out of HEALTHY the moment the
    # efficiency signal started working at all.
    #
    # The floor says "deviations smaller than this are not meaningful for this
    # metric" without touching the shared 15-points-per-sigma slope. None (the
    # default) leaves every existing check scoring exactly as before.
    min_std: float | None = None


HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "temperature": [
        MetricCheck("charger_temperature_mean", "high_bad"),
        MetricCheck("battery_temperature_mean", "high_bad"),
    ],
    "charging": [
        MetricCheck("charging_duration_mean", "high_bad"),
        MetricCheck("efficiency_mean", "low_bad"),
    ],
    "electrical": [
        MetricCheck("output_current_std", "either"),
        MetricCheck("cell_voltage_delta_mean", "high_bad"),
    ],
    "connectivity": [
        MetricCheck("offline_rate", "high_bad"),
    ],
    "operational": [
        MetricCheck("swap_success_rate", "low_bad"),
        MetricCheck("alert_count", "high_bad"),
        MetricCheck("fault_count", "high_bad"),
    ],
}


# A dimension score of exactly 0 is a display problem, not a maths problem.
# It is reachable - deviation_penalty_vectorized() clips at 0, so any metric
# more than ~6.7 sigma off its own baseline saturates there - and 371 of them
# exist across the fleet. But "0" in a UI reads as "no data" or "sensor
# broken" rather than "as bad as this dimension gets", which is the opposite
# of the intended message on the worst assets in the fleet.
#
# Safe to floor because 0 is never how missing data is represented here: a
# dimension whose metrics are all absent falls back to 100.0 (see the
# dim_values fallback below), never 0. So flooring cannot mask a gap in the
# data - it only changes how a genuinely saturated dimension reads.
#
# Applied to the value used for BOTH the reported *_score column and the
# overall weighted sum, so the two stay consistent: a reader adding up the
# weighted dimensions still gets the reported health_score.
MIN_DIMENSION_SCORE = 10.0


def compute_dimension_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    id_col: str,
    weights: dict[str, float],
    checks: dict[str, list[MetricCheck]],
) -> pd.DataFrame:
    """Shared, vectorized dimension/overall health-score computation - used
    by compute_health_scores() (dock-level) below, and reused as-is by
    ai/engines/battery_health.py and ai/engines/station_health.py with
    their own weights/checks (only the failure dimensions differ by asset
    type, not the math).

    This used to be a per-row Python loop (one _dimension_score() call per
    asset per dimension per check, ~30k Series lookups for a 3,000-battery
    fleet) - confirmed by profiling to be the dominant cost behind a slow
    /dashboard/command-center at multi-station scale (it's called 7x by
    the battery health trend alone). Merging scoring_features and
    baselines once up front, then computing every check's z-score and
    penalty as a single column operation across all assets at once,
    produces numerically identical output (verified against the old
    per-row implementation on synthetic data) at a fraction of the cost.
    """
    merged = scoring_features.merge(baselines, on=id_col, how="inner")
    output_cols = [id_col, "health_score", "classification", *[f"{d}_score" for d in weights], "contributing_signals", "scored_at"]
    if merged.empty:
        return pd.DataFrame(columns=output_cols)

    dimension_cols: dict[str, str] = {}
    label_cols: list[str] = []

    for dimension, dim_checks in checks.items():
        sub_score_cols: list[str] = []
        for check in dim_checks:
            mean_col, std_col = f"{check.metric}_mean", f"{check.metric}_std"
            if check.metric not in merged.columns or mean_col not in merged.columns:
                continue

            current = merged[check.metric]
            mean = merged[mean_col]
            std = merged[std_col] if std_col in merged.columns else pd.Series(0.0, index=merged.index)
            # Applied before the z-score so the floor widens the band a
            # deviation is measured against - see MetricCheck.min_std.
            if check.min_std is not None:
                std = std.clip(lower=check.min_std)
            valid = current.notna() & mean.notna()

            z = z_score_vectorized(current, mean, std)
            sub_score = deviation_penalty_vectorized(z, check.direction).where(valid)

            sub_col = f"__sub_{dimension}_{check.metric}"
            merged[sub_col] = sub_score
            sub_score_cols.append(sub_col)

            label_text = check.metric.replace("_", " ")
            if check.direction == "high_bad":
                fires, template = valid & (z >= 1.5), f"{label_text} elevated (+{{}}σ)"
            elif check.direction == "low_bad":
                fires, template = valid & (z <= -1.5), f"{label_text} degraded ({{}}σ)"
            else:
                fires, template = valid & (z.abs() >= 1.5), f"{label_text} unstable ({{}}σ)"

            label_col = f"__label_{dimension}_{check.metric}"
            label_values = pd.Series([template.format(v) for v in z.round(1)], index=merged.index, dtype=object)
            merged[label_col] = label_values.where(fires, np.nan)
            label_cols.append(label_col)

        dim_col = f"__dim_{dimension}"
        if sub_score_cols:
            # .fillna(100.0): no usable metric for this dimension on this asset
            # -> treat as unpenalised, NOT as zero. The floor below therefore
            # only ever lifts a genuinely saturated dimension.
            dim_values = merged[sub_score_cols].mean(axis=1, skipna=True).fillna(100.0)
            merged[dim_col] = dim_values.clip(lower=MIN_DIMENSION_SCORE)
        else:
            merged[dim_col] = 100.0
        dimension_cols[dimension] = dim_col

    # Weights always sum to 1.0 for every HEALTH_WEIGHTS-shaped dict in this
    # codebase and every dimension always contributes (falls back to 100.0
    # rather than being omitted - see the dim_col fallback above), so this
    # is a plain weighted sum; dividing by sum(weights) is defensive, not a
    # renormalization (matches the old code's active_weight branch, which
    # was always a no-op for the same reason).
    overall = sum(merged[dimension_cols[d]] * w for d, w in weights.items()) / sum(weights.values())

    if label_cols:
        label_df = merged[label_cols]
        contributing = label_df.apply(lambda row: "; ".join(v for v in row if isinstance(v, str)), axis=1)
        contributing = contributing.where(contributing != "", "No significant deviations")
    else:
        contributing = pd.Series("No significant deviations", index=merged.index)

    result = pd.DataFrame({id_col: merged[id_col]})
    result["health_score"] = overall.round(1)
    result["classification"] = overall.map(classify_health)
    for dimension, col in dimension_cols.items():
        result[f"{dimension}_score"] = merged[col].round(1)
    result["contributing_signals"] = contributing
    result["scored_at"] = merged["window_end"] if "window_end" in merged.columns else None

    return result.sort_values("health_score")


def compute_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    return compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("dock", HEALTH_WEIGHTS),
        checks=HEALTH_CHECKS,
    )
