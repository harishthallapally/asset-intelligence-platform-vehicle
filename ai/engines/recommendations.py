"""
POC-06 — Recommendation Engine.

Converts a predictive-risk row (POC-05) into an actionable field
recommendation: priority, SLA/intervention window, business impact, and a
suggested-checks list keyed off the risk engine's `likely_issue_code`. Pure
lookup/derivation over the risk engine's output — no new scoring happens
here, consistent with keeping "ML/rules produce structured results" (§12.1)
in one place.
"""

from __future__ import annotations

import pandas as pd

# SLA text per priority. Priority itself comes from the risk engine
# (ai/engines/risk.py PRIORITY_MAP) — this only attaches the field-facing
# intervention wording requirements §10.2 expects.
SLA_MAP = {
    "P1": "Within 12 hours",
    "P2": "Within 24 hours",
    "P3": "Within 3 days",
    "P4": "Routine monitoring - no immediate action required",
}

# Requirements §10.2's own worked example gives P1 -> High impact, P2 ->
# Medium impact; P3/P4 extrapolated downward since neither represents an
# active near-term risk. This is a coarse proxy, not a modeled business-
# impact score (that would need asset/station criticality data we don't
# have yet) — documented here so it isn't mistaken for one later.
IMPACT_MAP = {
    "P1": "High",
    "P2": "Medium",
    "P3": "Low",
    "P4": "Low",
}

# One checklist per POC-02 failure category, modeled on the requirements
# §10.2 example for cooling. Each ends on "Review recent error codes" per
# §10.1's "Historical Patterns" input.
SUGGESTED_CHECKS = {
    "cooling": [
        "Inspect cooling fan",
        "Check thermal sensor",
        "Inspect cooling path/airflow",
        "Check charging module for heat-related wear",
        "Review recent error codes",
    ],
    "charging": [
        "Inspect charging module and DC output connectors",
        "Test output current sensor calibration",
        "Check charger firmware version",
        "Inspect for connector wear or corrosion",
        "Review recent error codes",
    ],
    "connectivity": [
        "Check network/communication module",
        "Inspect antenna and signal strength",
        "Restart charger communication module",
        "Verify firmware connectivity settings",
        "Review recent error codes",
    ],
    "station_performance": [
        "Inspect swap mechanism/robotic arm",
        "Check dock sensor calibration",
        "Inspect battery dock alignment",
        "Review station throughput logs",
        "Review recent error codes",
    ],
    None: [
        "No action required - asset operating within normal parameters",
    ],
}


def compute_recommendations(risk: pd.DataFrame) -> pd.DataFrame:
    records: list[dict] = []
    for _, row in risk.iterrows():
        priority = row["priority"]
        issue_code = row["likely_issue_code"]
        checks = SUGGESTED_CHECKS.get(issue_code, SUGGESTED_CHECKS[None])

        records.append(
            {
                "asset_id": row["asset_id"],
                "priority": priority,
                "sla": SLA_MAP[priority],
                "business_impact": IMPACT_MAP[priority],
                "likely_issue_code": issue_code,
                "likely_issue": row["likely_issue"],
                "suggested_checks": "; ".join(checks),
                "risk_score": row["risk_score"],
                "risk_category": row["risk_category"],
                "prediction_window": row["prediction_window"],
                "detected_signals": row["detected_signals"],
                "risk_note": row["risk_note"],
                "scored_at": row.get("scored_at"),
            }
        )

    return pd.DataFrame(records).sort_values(
        by=["priority", "risk_score"], ascending=[True, False]
    ).reset_index(drop=True)
