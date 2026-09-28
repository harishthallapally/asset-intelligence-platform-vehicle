"""POC-04 equivalent at 2W EV granularity. Same multivariate deviation
approach as ai/engines/anomaly.py and ai/engines/battery_anomaly.py, over the
vehicle metrics §7-§10's four scenarios are defined in terms of.

Signal LABELS here are load-bearing, not cosmetic: ai/engines/vehicle_risk.py
maps a subset of them onto exactly one §7-§10 scenario each to break ties
that per-dimension deficits alone would leave ambiguous. Renaming one without
updating that map silently weakens issue attribution.
"""

from __future__ import annotations

import pandas as pd

from ai.engines.anomaly import _anomaly_component
from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score
from ai.engines.signal_text import describe_signal

VEHICLE_ANOMALY_CHECKS = [
    # §7 EV-01 battery thermal
    ("battery_temperature_mean", "high_bad", "Battery temperature increasing"),
    ("battery_temperature_std", "high_bad", "Battery temperature variance increasing"),
    ("charging_duration_mean", "high_bad", "Charging duration increasing"),
    # §8 EV-02 battery performance
    ("energy_per_km", "high_bad", "Energy consumption increasing"),
    ("range_full_estimate", "low_bad", "Range estimate declining"),
    ("charge_session_count", "high_bad", "Charging frequency increasing"),
    # §9 EV-03 motor thermal
    ("motor_temperature_mean", "high_bad", "Motor temperature increasing"),
    ("motor_current_mean", "high_bad", "Motor current increasing"),
    ("vehicle_speed_mean", "low_bad", "Vehicle performance declining"),
    # §10 EV-04 telematics
    ("connectivity_uptime", "low_bad", "Connectivity degrading"),
    ("offline_rate", "high_bad", "Offline periods increasing"),
    ("comm_error_count", "high_bad", "Communication errors increasing"),
    # §11 operational behaviour
    ("error_count", "high_bad", "Error events increasing"),
    ("deep_discharge_count", "high_bad", "Deep discharge events increasing"),
]

# Thresholds calibrated against this dataset's own normal fleet rather than
# guessed: each sits clear of the 170 healthy vehicles' p95 (or p05 for the
# declining ones) so an ordinary week cannot trip it, while staying well
# under the degrading cohorts' observed means. Measured normal p95 / cohort
# mean per line below.
TREND_SIGNALS = [
    ("battery_temperature_mean_slope", 0.30, "Battery temperature trend rising"),      # p95 0.23 / 0.85
    ("energy_per_km_slope", 1.20, "Energy consumption trend rising"),                  # p95 1.14 / 1.38
    ("range_full_estimate_slope", -0.60, "Range trend declining"),                     # p05 -0.33 / -3.07
    ("motor_temperature_mean_slope", 0.60, "Motor temperature trend rising"),          # p95 0.45 / 1.68
    ("motor_current_mean_slope", 0.70, "Motor current trend rising"),                  # p95 0.58 / 0.63
    ("connectivity_uptime_slope", -0.02, "Connectivity trend declining"),              # p05 -0.013 / -0.038
    # reading_count is the one metric that works ONLY here. Its baseline
    # standard deviation is zero for any regular reporter, so as a z-score
    # check it is capped at ±1.0 and can never fire (see
    # ai/engines/vehicle_health.py). As a trend it needs no baseline std at
    # all, and it separates perfectly: the normal fleet's slope is exactly
    # 0.0000 with zero variance, against -0.17 for the §10 cohort.
    ("reading_count_slope", -0.05, "Reporting frequency declining"),                   # p05 0.0000 / -0.17
]


# Reference number of checks to average over, matching the dock/battery
# engines' total check counts (~13 and ~12) so this engine's larger check set
# does not dilute its scores. See the aggregation in
# compute_vehicle_anomaly_scores().
ANOMALY_REFERENCE_BREADTH = 13


def compute_vehicle_anomaly_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    z_threshold: float = 1.5,
) -> pd.DataFrame:
    baseline_index = baselines.set_index("asset_id")
    records: list[dict] = []

    for _, row in scoring_features.iterrows():
        asset_id = row["asset_id"]
        if asset_id not in baseline_index.index:
            continue

        baseline_row = baseline_index.loc[asset_id]
        components: list[float] = []
        detected_signals: list[str] = []
        # Metrics whose point check fired, so the trend loop can suppress a
        # redundant "<metric> trend rising" label when "<metric> increasing"
        # is already shown - see the trend loop below.
        point_fired_metrics: set[str] = set()

        for metric, direction, label in VEHICLE_ANOMALY_CHECKS:
            current = row.get(metric)
            mean_key = f"{metric}_mean"
            std_key = f"{metric}_std"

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
            components.append(abs(slope / threshold) if threshold < 0 else slope / threshold)
            # Suppress the trend label when this metric's point check already
            # fired: "Battery temperature increasing" and "Battery temperature
            # trend rising" are one finding to a reader. The trend still feeds
            # the score (component appended above) - only the duplicate LABEL is
            # dropped. A trend that fires on its own (point check quiet, or a
            # trend-only metric like reading_count) keeps its label.
            metric = slope_col[: -len("_slope")] if slope_col.endswith("_slope") else slope_col
            if metric not in point_fired_metrics:
                detected_signals.append(label)

        if components:
            # Normalize by a FIXED reference breadth, not len(components).
            # This engine evaluates 22 checks (14 point + 8 trend) against §5's
            # broad telemetry, versus ~13 for the dock engine - and a plain
            # mean over all evaluated checks penalizes a vehicle for monitoring
            # MORE signals: a single scenario fires ~4-5 checks, so dividing by
            # 22 instead of ~13 roughly halves the score and a battery-thermal
            # injection that reaches risk 71 on a dock lands at 26 on a vehicle
            # for the identical shift. Dividing by a reference breadth equal to
            # the dock/battery check count makes a vehicle's anomaly directly
            # comparable per-signal; the clamp still caps a genuinely
            # multi-system failure at 100. Measured: normal fleet stays ~5
            # (LOW) while the four §7-§10 cohorts land 46-80.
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

    result = pd.DataFrame(records).sort_values("anomaly_score", ascending=False)
    result["detected_signals"] = result["detected_signals"].apply(
        lambda signals: "; ".join(signals) if signals else "No anomalies detected"
    )
    return result
