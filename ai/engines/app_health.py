"""
POC-03 equivalent at software-cohort granularity - V3.0 addendum §17 (the six
health dimensions and their weights) and §10 (what each dimension monitors).

Weights come from config/asset_models.json via ai/asset_config.py on every
call, with the §17 table mirrored below as a fallback, exactly as the 2W EV
engine does.

Dimension membership is where the asset-specific judgement lives:

  - `stability` owns the four terminations the platform can observe. Which of
    them actually EXIST depends on the platform (§8): an iOS cohort has no
    anr_rate and an Android cohort has no watchdog_rate, so the shared check
    loop skips the absent metric and the dimension scores on the rest. That is
    §17's "the dimension's membership is reduced" implemented literally - and
    it is why the shortfall has to be carried by confidence rather than by
    quietly treating an unobservable failure mode as one that did not happen.
  - `resources` holds memory_pressure_critical_share even though that is a
    DEVICE quantity rather than an application one. It is the evidence for
    APP-05, and resource contention is a resource problem whoever caused it.
    Separating APP-05 from APP-01 is then done on the anomaly SIGNALS, not on
    the dimensions - see ai/engines/app_risk.py.
  - `operational` owns background_termination_rate, which is §9.3's OEM signal.
    It sits here rather than in stability deliberately: being killed by the
    device's power policy is not the application crashing, and scoring it as
    though it were would send an engineering team after a defect that does not
    exist in their code.
  - `performance` deliberately excludes cold_start_p50_ms, keeping only the
    p95. The median start time barely moves under the blocking that APP-02
    describes - the damage is all in the tail - and including both would let a
    healthy median dilute the one half of the distribution that matters.

NOT SCORED (§19.3, §24). A cohort whose scoring-window exposure is below the
floor is not scored at all: health_score and every dimension come back NaN with
classification NOT_SCORED. It is emitted rather than dropped because the
Command Center has to be able to show it - "we cannot see this cohort" and
"this cohort is fine" are different statements, and the one thing that must
never happen is a thinly-observed cohort rendering as HEALTHY.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ai.asset_config import resolve_health_weights
from ai.engines.health import MetricCheck, compute_dimension_health_scores
from ai.engines.scoring_utils import exposure_confidence

# §17's table, verbatim. Overridable via config/asset_models.json.
APP_HEALTH_WEIGHTS = {
    "stability": 0.30,
    "performance": 0.20,
    "resources": 0.15,
    "network": 0.15,
    "peripheral": 0.10,
    "operational": 0.10,
}

APP_HEALTH_CHECKS: dict[str, list[MetricCheck]] = {
    "stability": [
        MetricCheck("crash_rate", "high_bad"),
        MetricCheck("anr_rate", "high_bad"),
        MetricCheck("oom_rate", "high_bad"),
        MetricCheck("watchdog_rate", "high_bad"),
    ],
    "performance": [
        MetricCheck("cold_start_p95_ms", "high_bad"),
        MetricCheck("main_thread_block_p95_ms", "high_bad"),
        MetricCheck("frozen_frame_rate", "high_bad"),
        MetricCheck("hang_seconds_per_session", "high_bad"),
    ],
    "resources": [
        MetricCheck("peak_rss_mb_p95", "high_bad"),
        MetricCheck("cpu_seconds_per_session", "high_bad"),
        MetricCheck("energy_mah_per_hour", "high_bad"),
        MetricCheck("thermal_throttled_share", "high_bad"),
        MetricCheck("memory_pressure_critical_share", "high_bad"),
    ],
    "network": [
        MetricCheck("api_error_rate", "high_bad"),
        MetricCheck("api_latency_p95_ms", "high_bad"),
        MetricCheck("api_timeout_rate", "high_bad"),
        MetricCheck("retry_rate", "high_bad"),
    ],
    "peripheral": [
        MetricCheck("ble_connect_success_rate", "low_bad"),
        MetricCheck("ble_gatt_error_rate", "high_bad"),
        MetricCheck("ble_scan_to_connect_p95_ms", "high_bad"),
        MetricCheck("location_fix_p95_ms", "high_bad"),
    ],
    "operational": [
        MetricCheck("swap_flow_completion_rate", "low_bad"),
        MetricCheck("force_quit_rate", "high_bad"),
        MetricCheck("background_termination_rate", "high_bad"),
    ],
}

# §19.3 gives the exposure floor and the full-confidence point in sessions per
# 6-hour detection window. This engine scores on the platform's standard 7-day
# window, so both are converted at 28 six-hour windows per 7 days. Converting
# here rather than restating the numbers keeps one source of truth: if §19.3's
# floor moves, only SESSIONS_PER_* changes.
SIX_HOUR_WINDOWS_PER_SCORING_WINDOW = 28
EXPOSURE_FLOOR_SESSIONS_6H = 30
FULL_CONFIDENCE_SESSIONS_6H = 200
EXPOSURE_FLOOR = EXPOSURE_FLOOR_SESSIONS_6H * SIX_HOUR_WINDOWS_PER_SCORING_WINDOW      # 840
FULL_CONFIDENCE_EXPOSURE = FULL_CONFIDENCE_SESSIONS_6H * SIX_HOUR_WINDOWS_PER_SCORING_WINDOW  # 5600

SCORING_WINDOW_DAYS = 7

NOT_SCORED = "NOT_SCORED"


def window_exposure(scoring_features: pd.DataFrame) -> pd.Series:
    """Total sessions observed in the scoring window.

    Prefers `window_sessions`, which ai/features/app_pipeline.py sums exactly
    over the window. Falls back to mean daily sessions x window length only
    when that column is absent (an older scoring_features parquet). The
    fallback agrees exactly whenever a cohort reported on every day of the
    window and OVERSTATES exposure whenever it did not - so it errs toward
    scoring a cohort the floor should have excluded, which is the wrong
    direction to err in.

    Computed in one place because every exposure decision in this asset type -
    the floor, the confidence, the NOT_SCORED state - has to agree on what
    "exposure" means.
    """
    if "window_sessions" in scoring_features.columns:
        exact = scoring_features["window_sessions"].astype(float)
        if exact.notna().any():
            return exact
    return scoring_features["sessions"].astype(float) * SCORING_WINDOW_DAYS


def compute_app_health_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
) -> pd.DataFrame:
    result = compute_dimension_health_scores(
        scoring_features,
        baselines,
        id_col="asset_id",
        weights=resolve_health_weights("APP_MOBILE", APP_HEALTH_WEIGHTS),
        checks=APP_HEALTH_CHECKS,
    )
    if result.empty:
        return result

    exposure = pd.Series(
        window_exposure(scoring_features).to_numpy(), index=scoring_features["asset_id"]
    )
    result["window_sessions"] = result["asset_id"].map(exposure).round(0)
    result["exposure_confidence"] = result["window_sessions"].map(
        lambda n: round(exposure_confidence(n, EXPOSURE_FLOOR, FULL_CONFIDENCE_EXPOSURE), 2)
    )

    below_floor = result["window_sessions"].fillna(0) < EXPOSURE_FLOOR
    dimension_cols = [c for c in result.columns if c.endswith("_score") and c != "health_score"]
    result.loc[below_floor, ["health_score", *dimension_cols]] = np.nan
    result.loc[below_floor, "classification"] = NOT_SCORED
    result.loc[below_floor, "contributing_signals"] = (
        "Not scored - exposure below the §19.3 floor of "
        f"{EXPOSURE_FLOOR:,} sessions in the {SCORING_WINDOW_DAYS}-day window"
    )
    return result
