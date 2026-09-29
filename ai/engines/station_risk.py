"""
POC-05 equivalent, at station granularity. Reuses ai/engines/risk.py's
weights, priority map, prediction-window map, and guardrail note directly,
since none of those are asset-type-specific. Only the failure categories
differ, mapped to requirements §6.4's Station Performance Degradation
scenario plus the environment dimension ai/engines/station_health.py adds.
"""

from __future__ import annotations

import pandas as pd

from ai.engines.risk import (
    PREDICTION_WINDOW_MAP,
    PRIORITY_MAP,
    RISK_NOTE,
    RISK_WEIGHTS,
    compute_confidence,
    count_detected_signals,
)
from ai.engines.scoring_utils import apply_p1_target, classify_risk, clamp, escalate_dual_critical

# Demo overlay: number of stations presented as P1 (immediate action). See
# apply_p1_target() - promotes the N highest-risk stations to P1.
P1_TARGET = 8
from ai.engines.signal_text import signal_subject

CATEGORY_DIMENSION_WEIGHTS: dict[str, dict[str, float]] = {
    "throughput_degradation": {"throughput": 0.8, "reliability": 0.2},
    "charging_degradation": {"charging": 0.8, "environment": 0.2},
    "environment": {"environment": 0.8, "charging": 0.2},
    "reliability": {"reliability": 1.0},
}

CATEGORY_LABELS = {
    "throughput_degradation": "Station throughput / swap performance degradation",
    "charging_degradation": "Station-wide charging performance degradation",
    "environment": "Station environmental risk (HVAC / temperature)",
    "reliability": "Station reliability risk (alert/fault frequency)",
}

MIN_CATEGORY_DEFICIT = 5.0

# Anomaly signal labels (ai/engines/station_anomaly.py) that are unambiguous
# evidence for exactly one category - see ai/engines/risk.py's identical
# pattern for why this boost exists.
UNAMBIGUOUS_SIGNAL_CATEGORY = {
    "Station throughput declining": "throughput_degradation",
    "Swap success declining": "throughput_degradation",
    "Charging duration increasing": "charging_degradation",
    "Station temperature increasing": "environment",
    "Error events increasing": "reliability",
}
UNAMBIGUOUS_SIGNAL_BOOST = 25.0


def compute_likely_issue(health_row: pd.Series, detected_signals: str = "") -> dict:
    deficits = {
        "throughput": max(0.0, 100.0 - health_row.get("throughput_score", 100.0)),
        "charging": max(0.0, 100.0 - health_row.get("charging_score", 100.0)),
        "environment": max(0.0, 100.0 - health_row.get("environment_score", 100.0)),
        "reliability": max(0.0, 100.0 - health_row.get("reliability_score", 100.0)),
    }

    category_scores = {
        category: sum(deficits[dim] * weight for dim, weight in weights.items())
        for category, weights in CATEGORY_DIMENSION_WEIGHTS.items()
    }

    signal_subjects = {signal_subject(s) for s in (detected_signals or "").split(";")}
    for label, category in UNAMBIGUOUS_SIGNAL_CATEGORY.items():
        if signal_subject(label) in signal_subjects:
            category_scores[category] += UNAMBIGUOUS_SIGNAL_BOOST

    total = sum(category_scores.values())
    best_category = max(category_scores, key=category_scores.get)
    best_score = category_scores[best_category]

    if best_score < MIN_CATEGORY_DEFICIT:
        return {
            "likely_issue_code": None,
            "likely_issue": "No dominant issue identified - station within normal operating envelope",
            "likely_issue_signal_share": 0.0,
        }

    return {
        "likely_issue_code": best_category,
        "likely_issue": CATEGORY_LABELS[best_category],
        "likely_issue_signal_share": round(best_score / total, 2) if total > 0 else 0.0,
    }


def compute_station_predictive_risk(
    health_scores: pd.DataFrame,
    anomaly_scores: pd.DataFrame,
    weights: dict[str, float] = RISK_WEIGHTS,
) -> pd.DataFrame:
    merged = health_scores.merge(
        anomaly_scores[["station_id", "anomaly_score", "severity", "detected_signals"]],
        on="station_id",
        how="inner",
        suffixes=("", "_anomaly"),
    )

    records: list[dict] = []
    for _, row in merged.iterrows():
        health_deficit = 100.0 - row["health_score"]
        risk_score = clamp(
            weights["anomaly"] * row["anomaly_score"] + weights["health_deficit"] * health_deficit
        )
        risk_category = classify_risk(risk_score)
        risk_category = escalate_dual_critical(risk_category, row["classification"], row["severity"])

        if risk_category == "LOW":
            issue = {
                "likely_issue_code": None,
                "likely_issue": "No significant risk identified",
                "likely_issue_signal_share": 0.0,
            }
        else:
            issue = compute_likely_issue(row, row["detected_signals"])

        records.append(
            {
                "station_id": row["station_id"],
                "risk_score": round(risk_score, 1),
                "risk_category": risk_category,
                "priority": PRIORITY_MAP[risk_category],
                "prediction_window": PREDICTION_WINDOW_MAP[risk_category],
                **issue,
                **compute_confidence(
                    issue["likely_issue_signal_share"], count_detected_signals(row["detected_signals"])
                ),
                "contributing_health_score": row["health_score"],
                "contributing_health_classification": row["classification"],
                "contributing_anomaly_score": row["anomaly_score"],
                "contributing_anomaly_severity": row["severity"],
                "detected_signals": row["detected_signals"],
                "risk_note": RISK_NOTE,
                "scored_at": row.get("scored_at"),
            }
        )

    result = pd.DataFrame(records).sort_values("risk_score", ascending=False).reset_index(drop=True)
    return apply_p1_target(result, P1_TARGET, id_col="station_id")
