"""POC-04 equivalent, at battery granularity. Same multivariate deviation
approach as ai/engines/anomaly.py, over battery-specific metrics."""

from __future__ import annotations

import pandas as pd

from ai.engines.anomaly import _anomaly_component
from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score

BATTERY_ANOMALY_CHECKS = [
    ("battery_temperature_mean", "high_bad", "Battery temperature increasing"),
    ("cell_voltage_delta_mean", "high_bad", "Cell voltage imbalance increasing"),
    ("soh_mean", "low_bad", "State of health declining"),
    ("efficiency_mean", "low_bad", "Charging efficiency decreasing"),
    ("output_current_std", "either", "Current variability increasing"),
    ("swap_success_rate", "low_bad", "Swap success declining"),
    ("bms_fault_count", "high_bad", "BMS fault events increasing"),
]

TREND_SIGNALS = [
    ("battery_temperature_mean_slope", 0.05, "Temperature trend rising"),
    ("cell_voltage_delta_mean_slope", 0.001, "Cell imbalance trend rising"),
    ("soh_mean_slope", -0.05, "State of health trend declining"),
    ("efficiency_mean_slope", -0.5, "Efficiency trend declining"),
    ("output_current_std_slope", 0.1, "Current instability trend rising"),
]


def compute_battery_anomaly_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    z_threshold: float = 1.5,
) -> pd.DataFrame:
    baseline_index = baselines.set_index("asset_id")
    records: list[dict] = []

    for _, row in scoring_features.iterrows():
        battery_id = row["asset_id"]
        if battery_id not in baseline_index.index:
            continue

        baseline_row = baseline_index.loc[battery_id]
        components: list[float] = []
        detected_signals: list[str] = []

        for metric, direction, label in BATTERY_ANOMALY_CHECKS:
            current = row.get(metric)
            mean_key = f"{metric}_mean"
            std_key = f"{metric}_std"

            if pd.isna(current) or mean_key not in baseline_row or pd.isna(baseline_row[mean_key]):
                continue

            z = z_score(float(current), float(baseline_row[mean_key]), float(baseline_row.get(std_key, 0) or 0))
            component = _anomaly_component(z, direction)
            components.append(component)

            if component >= z_threshold:
                detected_signals.append(label)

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
                "battery_id": battery_id,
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
