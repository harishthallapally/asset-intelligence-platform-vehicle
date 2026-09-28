"""POC-04 equivalent, at station granularity. Same multivariate deviation
approach as ai/engines/anomaly.py, over station-specific metrics mapping to
requirements §6.4's Station Performance Degradation signals."""

from __future__ import annotations

import pandas as pd

from ai.engines.anomaly import _anomaly_component
from ai.engines.scoring_utils import classify_anomaly_severity, clamp, z_score
from ai.engines.signal_text import describe_signal

STATION_ANOMALY_CHECKS = [
    ("swap_count", "low_bad", "Station throughput declining"),
    ("swap_success_rate", "low_bad", "Swap success declining"),
    ("charging_duration_mean", "high_bad", "Charging duration increasing"),
    ("charger_fault_count", "high_bad", "Charger fault events increasing"),
    ("hvac_temperature_mean", "high_bad", "Station temperature increasing"),
    ("hvac_humidity_mean", "high_bad", "Station humidity increasing"),
    ("alert_count", "high_bad", "Error events increasing"),
    ("critical_alert_count", "high_bad", "Critical alert events increasing"),
]

TREND_SIGNALS = [
    ("swap_count_slope", -0.5, "Throughput trend declining"),
    ("swap_success_rate_slope", -0.01, "Swap success trend declining"),
    ("charging_duration_mean_slope", 5.0, "Charging duration trend rising"),
    ("hvac_temperature_mean_slope", 0.05, "Station temperature trend rising"),
    ("alert_count_slope", 0.05, "Error event trend rising"),
]


def compute_station_anomaly_scores(
    scoring_features: pd.DataFrame,
    baselines: pd.DataFrame,
    z_threshold: float = 1.5,
) -> pd.DataFrame:
    baseline_index = baselines.set_index("asset_id")
    records: list[dict] = []

    for _, row in scoring_features.iterrows():
        station_id = row["asset_id"]
        if station_id not in baseline_index.index:
            continue

        baseline_row = baseline_index.loc[station_id]
        components: list[float] = []
        detected_signals: list[str] = []

        for metric, direction, label in STATION_ANOMALY_CHECKS:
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
                "station_id": station_id,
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
