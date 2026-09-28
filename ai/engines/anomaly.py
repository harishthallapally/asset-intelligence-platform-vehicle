from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score
from ai.engines.signal_text import describe_signal

# Multi-variate checks for anomaly detection — deviation from baseline matters together
ANOMALY_CHECKS = [
    ("charger_temperature_mean", "high_bad", "Temperature increasing"),
    ("charging_duration_mean", "high_bad", "Charging duration increasing"),
    ("output_current_std", "either", "Current variability increasing"),
    ("efficiency_mean", "low_bad", "Charging efficiency decreasing"),
    ("offline_rate", "high_bad", "Connectivity degrading"),
    ("alert_count", "high_bad", "Alert frequency increasing"),
    ("swap_success_rate", "low_bad", "Swap success declining"),
    ("fault_count", "high_bad", "Fault events increasing"),
]

TREND_SIGNALS = [
    ("charger_temperature_mean_slope", 0.05, "Temperature trend rising"),
    ("charging_duration_mean_slope", 5.0, "Charging duration trend rising"),
    ("output_current_std_slope", 0.1, "Current instability trend rising"),
    ("alert_count_slope", 0.05, "Alert trend rising"),
    ("efficiency_mean_slope", -0.5, "Efficiency trend declining"),
]


@dataclass(frozen=True)
class AnomalyCheck:
    metric: str
    direction: str
    label: str


def _anomaly_component(z: float, direction: str) -> float:
    if direction == "high_bad":
        return max(0.0, z)
    if direction == "low_bad":
        return max(0.0, -z)
    return abs(z)


def compute_anomaly_scores(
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

        for metric, direction, label in ANOMALY_CHECKS:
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

        # Trend-based signals (recent 7-day slope)
        for slope_col, threshold, label in TREND_SIGNALS:
            slope = row.get(slope_col)
            if pd.isna(slope):
                continue
            if slope_col.endswith("_slope") and "efficiency" in slope_col:
                if slope <= threshold:
                    detected_signals.append(label)
                    components.append(abs(slope / threshold))
            elif slope >= threshold:
                detected_signals.append(label)
                components.append(slope / threshold)

        if components:
            # Scale combined z-components to 0-100 anomaly score
            raw = sum(components) / len(components)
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
