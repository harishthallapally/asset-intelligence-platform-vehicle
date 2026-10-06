"""POC-04 equivalent at software-cohort granularity. Same multivariate
deviation approach as the other asset types' anomaly engines, over the metrics
V3.0 addendum §11's five scenarios are defined in terms of.

Signal LABELS here are load-bearing, not cosmetic: ai/engines/app_risk.py maps
a subset of them onto exactly one §12-§16 scenario each, to break ties that
per-dimension deficits alone would leave ambiguous. Renaming one without
updating that map silently weakens issue attribution.

Two labels carry the whole APP-01 / APP-05 distinction, which is the hardest
call this engine makes because both scenarios end in terminations that look
identical in the exit table:

    "Application memory footprint increasing"  -> APP-01, the app grew
    "Device memory pressure increasing"        -> APP-05, the device shrank

They are separate checks on separate metrics (peak_rss_mb_p95 versus
memory_pressure_critical_share) precisely so that attribution can turn on which
one fired, rather than on a dimension score in which both are averaged together.

Cohorts below §19.3's exposure floor are skipped outright rather than scored
low-confidence. An anomaly score computed from a few hundred sessions is noise
with a number attached, and the health engine has already marked them
NOT_SCORED; emitting an anomaly row for one would put it back into the risk
join that NOT_SCORED exists to keep it out of.
"""

from __future__ import annotations

import pandas as pd

from ai.engines.anomaly import _anomaly_component
from ai.engines.app_health import EXPOSURE_FLOOR, window_exposure
from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score
from ai.engines.signal_text import describe_signal

APP_ANOMALY_CHECKS = [
    # §12 APP-01 memory growth to out-of-memory termination
    ("peak_rss_mb_p95", "high_bad", "Application memory footprint increasing"),
    ("oom_rate", "high_bad", "Out-of-memory terminations increasing"),
    # §13 APP-02 main-thread blocking to ANR
    ("main_thread_block_p95_ms", "high_bad", "Main thread blocking increasing"),
    ("frozen_frame_rate", "high_bad", "Frozen frames increasing"),
    ("hang_seconds_per_session", "high_bad", "Hang time increasing"),
    ("anr_rate", "high_bad", "ANR rate increasing"),
    # §14 APP-03 Bluetooth peripheral session degradation
    ("ble_connect_success_rate", "low_bad", "Bluetooth connect success declining"),
    ("ble_gatt_error_rate", "high_bad", "Bluetooth GATT errors increasing"),
    ("ble_scan_to_connect_p95_ms", "high_bad", "Bluetooth connect latency increasing"),
    ("swap_flow_completion_rate", "low_bad", "Swap flow completion declining"),
    # §15 APP-04 network and API degradation
    ("api_error_rate", "high_bad", "API error rate increasing"),
    ("api_latency_p95_ms", "high_bad", "API latency increasing"),
    ("api_timeout_rate", "high_bad", "API timeouts increasing"),
    ("retry_rate", "high_bad", "Request retries increasing"),
    # §16 APP-05 cross-application resource pressure
    ("memory_pressure_critical_share", "high_bad", "Device memory pressure increasing"),
    ("background_termination_rate", "high_bad", "Background terminations increasing"),
    ("device_available_mem_mb_p50", "low_bad", "Device available memory declining"),
    ("thermal_throttled_share", "high_bad", "Thermal throttling increasing"),
    # Shared outcomes - evidence for several scenarios, attributable to none
    # on their own, which is why they are absent from app_risk.py's
    # unambiguous-signal map.
    ("crash_rate", "high_bad", "Crash rate increasing"),
    ("cold_start_p95_ms", "high_bad", "Cold start time increasing"),
    ("force_quit_rate", "high_bad", "Force quits increasing"),
]

# Thresholds calibrated against this dataset's own normal cohorts rather than
# guessed - each sits clear of the healthy fleet's p95 (or p05 for the declining
# ones) so an ordinary week cannot trip it, while staying well under the
# degrading cohorts' observed means. Measured normal p95 / scenario cohort mean
# noted per line; RE-MEASURE after any change to the generator or the feature
# layer - this table has now been wrong twice for exactly that reason. The first
# draft set the memory threshold below the healthy fleet's own p95; the move
# from hourly to six-hourly rollups then roughly doubled every normal-cohort
# slope percentile, because a daily mean built from four samples is noisier than
# one built from twenty-four, and 6.00 went stale the same way.
TREND_SIGNALS = [
    ("peak_rss_mb_p95_slope", 14.0, "Memory footprint trend rising"),                 # p95 6.33 / 39.8
    ("main_thread_block_p95_ms_slope", 12.0, "Main thread blocking trend rising"),     # p95 7.07 / 335
    ("ble_connect_success_rate_slope", -0.004, "Bluetooth success trend declining"),   # p05 -0.0016 / -0.0171
    ("api_error_rate_slope", 0.0020, "API error trend rising"),                        # p95 0.00027 / 0.0096
    ("memory_pressure_critical_share_slope", 0.0060, "Device memory pressure trend rising"),  # p95 0.00075 / 0.0283
    # crash_rate_slope was here and has been REMOVED rather than retuned.
    # Measured, it does not separate: the healthy fleet's p95 slope is 0.00031
    # against a degrading-cohort mean of 0.00040, so no threshold exists that
    # catches the scenarios without firing on one healthy cohort in twenty.
    # That is the expected result rather than a surprise - the crash rate is a
    # shared OUTCOME of APP-01, APP-02 and APP-05 (which is also why it is
    # absent from app_risk.py's unambiguous-signal map), and each scenario's
    # own leading indicator separates by one to two orders of magnitude more.
    # Its point check remains in APP_ANOMALY_CHECKS, where a level shift is
    # still evidence; only the trend was noise.
]

# Matches the other engines' check counts so this engine's broader check set
# does not dilute its scores - see ai/engines/vehicle_anomaly.py for the
# measurement behind this.
ANOMALY_REFERENCE_BREADTH = 13


def compute_app_anomaly_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    z_threshold: float = 1.5,
) -> pd.DataFrame:
    baseline_index = baselines.set_index("asset_id")
    exposure = pd.Series(
        window_exposure(scoring_features).to_numpy(), index=scoring_features["asset_id"]
    )
    records: list[dict] = []

    for _, row in scoring_features.iterrows():
        asset_id = row["asset_id"]
        if asset_id not in baseline_index.index:
            continue
        if float(exposure.get(asset_id, 0.0) or 0.0) < EXPOSURE_FLOOR:
            continue

        baseline_row = baseline_index.loc[asset_id]
        components: list[float] = []
        detected_signals: list[str] = []
        point_fired_metrics: set[str] = set()

        for metric, direction, label in APP_ANOMALY_CHECKS:
            current = row.get(metric)
            mean_key, std_key = f"{metric}_mean", f"{metric}_std"

            # A metric the platform cannot observe (§8) is absent, not zero -
            # it contributes no component and no signal, which is what keeps
            # an iOS cohort from being scored as though it had no ANRs.
            if pd.isna(current) or mean_key not in baseline_row or pd.isna(baseline_row[mean_key]):
                continue

            z = z_score(float(current), float(baseline_row[mean_key]), float(baseline_row.get(std_key, 0) or 0))
            component = _anomaly_component(z, direction)
            components.append(component)

            if component >= z_threshold:
                detected_signals.append(
                    describe_signal(label, metric, float(current), float(baseline_row[mean_key]))
                )
                point_fired_metrics.add(metric)

        for slope_col, threshold, label in TREND_SIGNALS:
            slope = row.get(slope_col)
            if pd.isna(slope):
                continue
            fired = slope <= threshold if threshold < 0 else slope >= threshold
            if not fired:
                continue
            components.append(abs(slope / threshold))
            # Suppress the trend label where the point check on the same metric
            # already fired - one finding to a reader. The trend still feeds the
            # score; only the duplicate label is dropped.
            metric = slope_col[: -len("_slope")] if slope_col.endswith("_slope") else slope_col
            if metric not in point_fired_metrics:
                detected_signals.append(label)

        if components:
            raw = sum(components) / ANOMALY_REFERENCE_BREADTH
            anomaly_score = clamp(min(100.0, raw * 20.0))
        else:
            anomaly_score = 0.0

        records.append(
            {
                "asset_id": asset_id,
                "anomaly_score": round(anomaly_score, 1),
                "severity": classify_anomaly_severity(anomaly_score),
                "detected_signals": detected_signals,
                "signal_count": len(detected_signals),
                "scored_at": row.get("window_end"),
            }
        )

    if not records:
        return pd.DataFrame(
            columns=["asset_id", "anomaly_score", "severity", "detected_signals", "signal_count", "scored_at"]
        )

    result = pd.DataFrame(records).sort_values("anomaly_score", ascending=False)
    result["detected_signals"] = result["detected_signals"].apply(
        lambda signals: "; ".join(signals) if signals else "No anomalies detected"
    )
    return result
