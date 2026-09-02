"""POC-06 equivalent, at battery granularity. SLA and business-impact maps
are reused directly from ai/engines/recommendations.py (priority tiers P1-P4
mean the same thing regardless of asset type) - only the field-checklist per
failure category is battery-specific."""

from __future__ import annotations

import pandas as pd

from ai.engines.recommendations import IMPACT_MAP, SLA_MAP

SUGGESTED_CHECKS = {
    "thermal": [
        "Inspect battery thermal management/cooling",
        "Check ambient temperature at the charging bay",
        "Verify cell temperature sensor readings",
        "Reduce fast-charging rate if in use",
        "Review recent error codes",
    ],
    "cell_imbalance": [
        "Run a cell-balancing cycle",
        "Inspect BMS cell-balancing circuit",
        "Check individual cell voltages",
        "Review charge/discharge history for irregular cycling",
        "Review recent error codes",
    ],
    "capacity_degradation": [
        "Run a full capacity test",
        "Review cycle count and depth-of-discharge history",
        "Check for repeated overcharging/undercharging",
        "Flag for possible retirement/replacement if capacity test confirms",
        "Review recent error codes",
    ],
    "charging_anomaly": [
        "Inspect charging module and DC output connectors",
        "Test output current sensor calibration",
        "Check charger firmware version",
        "Verify charging profile settings for this battery",
        "Review recent error codes",
    ],
    "operational": [
        "Inspect BMS communication module",
        "Check swap mechanism engagement for this battery",
        "Review recent swap-failure logs",
        "Verify battery firmware version",
        "Review recent error codes",
    ],
    None: [
        "No action required - battery operating within normal parameters",
    ],
}


def compute_battery_recommendations(risk: pd.DataFrame) -> pd.DataFrame:
    records: list[dict] = []
    for _, row in risk.iterrows():
        priority = row["priority"]
        issue_code = row["likely_issue_code"]
        checks = SUGGESTED_CHECKS.get(issue_code, SUGGESTED_CHECKS[None])

        records.append(
            {
                "battery_id": row["battery_id"],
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
