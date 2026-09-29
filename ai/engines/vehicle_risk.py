"""
POC-05 equivalent at 2W EV granularity, and the vehicle half of §13's common
risk engine.

Same rule-based design as ai/engines/risk.py - risk_score is a weighted
combination of anomaly score and health deficit, and the LLM never computes
it (§14: "the recommendation should never be generated solely by the LLM").
Weights, priority map, prediction-window map, guardrail note and the
confidence calculation are all imported from that module rather than
redefined: none of them are asset-type-specific, which is exactly §13's
point that the risk engine works ACROSS asset types.

What IS vehicle-specific is the failure vocabulary. The categories below are
§7-§10's four named scenarios, with their §7-§10 wording, plus an
operational-behaviour category so the sixth health dimension has somewhere to
land - without it, an operational deficit could never be named and would
silently inflate whichever other category happened to win.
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

# Demo overlay: number of vehicles presented as P1 (immediate action). See
# apply_p1_target() - promotes the N highest-risk vehicles to P1.
P1_TARGET = 11
from ai.engines.signal_text import signal_subject

# Scenario -> the vehicle_health dimensions that evidence it. A secondary
# dimension at lower weight wherever §7-§10's own pattern lists a symptom
# that lives in another dimension: §7's battery-thermal pattern includes
# rising charge time AND falling charging efficiency, and §9's motor-thermal
# pattern explicitly includes "performance down".
CATEGORY_DIMENSION_WEIGHTS: dict[str, dict[str, float]] = {
    "battery_thermal": {"battery": 0.8, "energy_efficiency": 0.2},
    "battery_performance": {"energy_efficiency": 0.8, "battery": 0.2},
    "motor_thermal": {"motor": 0.8, "vehicle_performance": 0.2},
    "connectivity": {"connectivity": 1.0},
    "operational": {"operational": 1.0},
}

# §7-§10's "Likely issue" wording, kept verbatim so what the dashboard and
# the Copilot show matches what the requirement says they should show.
CATEGORY_LABELS = {
    "battery_thermal": "Battery thermal behaviour anomaly",
    "battery_performance": "Battery performance degradation",
    "motor_thermal": "Motor / powertrain thermal anomaly",
    "connectivity": "Telematics / connectivity degradation",
    "operational": "Operational behaviour anomaly",
}

# Scenario ids as §7-§10 number them, carried through to the API so a demo can
# say "this is EV-01" rather than describing it.
CATEGORY_SCENARIO_IDS = {
    "battery_thermal": "EV-01",
    "battery_performance": "EV-02",
    "motor_thermal": "EV-03",
    "connectivity": "EV-04",
    "operational": None,
}

MIN_CATEGORY_DEFICIT = 5.0

# Anomaly labels (ai/engines/vehicle_anomaly.py) that are unambiguous evidence
# for exactly one scenario. Shared symptoms are deliberately absent: rising
# charging duration appears in both §7 and §8, and rising energy consumption
# in both §8 and §9, so those are left to dimension weighting rather than
# forced onto one category here.
UNAMBIGUOUS_SIGNAL_CATEGORY = {
    "Battery temperature increasing": "battery_thermal",
    "Battery temperature variance increasing": "battery_thermal",
    "Range estimate declining": "battery_performance",
    "Motor temperature increasing": "motor_thermal",
    "Motor current increasing": "motor_thermal",
    "Connectivity degrading": "connectivity",
    "Communication errors increasing": "connectivity",
    "Reporting frequency declining": "connectivity",
    "Deep discharge events increasing": "operational",
}
UNAMBIGUOUS_SIGNAL_BOOST = 25.0


def compute_likely_issue(health_row: pd.Series, detected_signals: str = "") -> dict:
    deficits = {
        dimension: max(0.0, 100.0 - health_row.get(f"{dimension}_score", 100.0))
        for dimension in ("battery", "motor", "energy_efficiency", "vehicle_performance", "connectivity", "operational")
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
            "likely_issue": "No dominant issue identified - vehicle within normal operating envelope",
            "likely_issue_signal_share": 0.0,
            "scenario_id": None,
        }

    return {
        "likely_issue_code": best_category,
        "likely_issue": CATEGORY_LABELS[best_category],
        "likely_issue_signal_share": round(best_score / total, 2) if total > 0 else 0.0,
        "scenario_id": CATEGORY_SCENARIO_IDS[best_category],
    }


def compute_vehicle_predictive_risk(
    health_scores: pd.DataFrame,
    anomaly_scores: pd.DataFrame,
    weights: dict[str, float] = RISK_WEIGHTS,
) -> pd.DataFrame:
    merged = health_scores.merge(
        anomaly_scores[["asset_id", "anomaly_score", "severity", "detected_signals"]],
        on="asset_id",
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
                "scenario_id": None,
            }
        else:
            issue = compute_likely_issue(row, row["detected_signals"])

        records.append(
            {
                "asset_id": row["asset_id"],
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
    return apply_p1_target(result, P1_TARGET, id_col="asset_id")
