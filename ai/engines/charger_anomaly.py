"""POC-04 equivalent, at charger granularity. Same multivariate deviation
approach as ai/engines/anomaly.py, over charger power-electronics metrics."""

from __future__ import annotations

import pandas as pd

from ai.engines.anomaly import _anomaly_component
from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score
from ai.engines.signal_text import describe_signal

CHARGER_ANOMALY_CHECKS = [
    ("charger_temperature_mean", "high_bad", "Charger temperature increasing"),
    ("efficiency_mean", "low_bad", "Charging efficiency decreasing"),
    ("output_power_mean", "low_bad", "Output power declining"),
    ("output_current_std", "either", "Output current variability increasing"),
    # "variability", not a bare "unstable": describe_signal() renders a label
    # as "<subject> increased from A to B" with the metric's own unit, so the
    # old wording produced "Input supply voltage increased from 2.30V to
    # 10.03V" on a 230V feed - which reads as the level collapsing rather than
    # the standard deviation rising. Its sibling output_current_std already
    # says "variability" for exactly this reason. signal_subject() keys the
    # attribution boost in ai/engines/charger_risk.py off the subject, so that
    # label is renamed in lockstep or the +25 silently stops firing.
    ("input_voltage_std", "either", "Input supply voltage variability increasing"),
    ("fault_count", "high_bad", "Charger fault events increasing"),
    ("offline_rate", "high_bad", "Charger connectivity degrading"),
]

# Slope thresholds are per-day changes in each metric's own unit, scaled to
# this dataset's observed ranges (efficiency ~96% under load, output power
# ~2.9kW, offline_rate 0-1) - same convention as ai/engines/battery_anomaly.py.
TREND_SIGNALS = [
    ("charger_temperature_mean_slope", 0.05, "Temperature trend rising"),
    ("efficiency_mean_slope", -0.5, "Efficiency trend declining"),
    ("output_power_mean_slope", -0.02, "Output power trend declining"),
    ("output_current_std_slope", 0.1, "Current instability trend rising"),
    ("offline_rate_slope", 0.01, "Connectivity trend degrading"),
    ("fault_count_slope", 0.05, "Fault frequency trend rising"),
]


def compute_charger_anomaly_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    z_threshold: float = 1.5,
) -> pd.DataFrame:
    baseline_index = baselines.set_index("asset_id")
    records: list[dict] = []

    for _, row in scoring_features.iterrows():
        charger_uid = row["asset_id"]
        if charger_uid not in baseline_index.index:
            continue

        baseline_row = baseline_index.loc[charger_uid]
        components: list[float] = []
        detected_signals: list[str] = []

        for metric, direction, label in CHARGER_ANOMALY_CHECKS:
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

        for slope_col, threshold, label in TREND_SIGNALS:
            slope = row.get(slope_col)
            if pd.isna(slope):
                continue
            if threshold < 0:
                if slope <= threshold:
                    detected_signals.append(label)
                    components.append(abs(slope / threshold))
            elif slope >= threshold:
                detected_signals.append(label)
                components.append(slope / threshold)

        if components:
            raw = sum(components) / len(components)
            anomaly_score = clamp(min(100.0, raw * 20.0))
        else:
            anomaly_score = 0.0

        records.append(
            {
                "charger_uid": charger_uid,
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
