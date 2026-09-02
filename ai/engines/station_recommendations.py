"""POC-06 equivalent, at station granularity. SLA and business-impact maps
are reused directly from ai/engines/recommendations.py (priority tiers P1-P4
mean the same thing regardless of asset type) - only the field-checklist per
failure category is station-specific."""

from __future__ import annotations

import pandas as pd

from ai.engines.recommendations import IMPACT_MAP, SLA_MAP

SUGGESTED_CHECKS = {
    "throughput_degradation": [
        "Review swap queue/throughput logs for bottlenecks",
        "Inspect docks for mechanical swap delays",
        "Check RFID/vehicle-identification system responsiveness",
        "Review recent swap failure reasons",
    ],
    "charging_degradation": [
        "Review charging duration trend across every charger at this station",
        "Check for a station-wide power/input-supply issue",
        "Inspect charger firmware versions for a fleet-wide rollout issue",
    ],
    "environment": [
        "Inspect HVAC system - compressor, fan, thermostat",
        "Check station ambient temperature and humidity control",
        "Verify HVAC maintenance schedule",
    ],
    "reliability": [
        "Review recent alert/fault log for this station",
        "Inspect dock doors and peripheral sensors",
        "Check station-wide communication/connectivity",
    ],
    None: [
        "No action required - station operating within normal parameters",
    ],
}


def compute_station_recommendations(risk: pd.DataFrame) -> pd.DataFrame:
    records: list[dict] = []
    for _, row in risk.iterrows():
        priority = row["priority"]
        issue_code = row["likely_issue_code"]
        checks = SUGGESTED_CHECKS.get(issue_code, SUGGESTED_CHECKS[None])

        records.append(
            {
                "station_id": row["station_id"],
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
