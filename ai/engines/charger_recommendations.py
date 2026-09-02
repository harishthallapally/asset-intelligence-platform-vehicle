"""POC-06 equivalent, at charger granularity. SLA and business-impact maps are
reused directly from ai/engines/recommendations.py (priority tiers P1-P4 mean
the same thing regardless of asset type) - only the field-checklist per failure
category is charger-specific."""

from __future__ import annotations

import pandas as pd

from ai.engines.recommendations import IMPACT_MAP, SLA_MAP

SUGGESTED_CHECKS = {
    "thermal": [
        "Inspect charger cooling fan and air intake for blockage",
        "Check heatsink mounting and thermal paste on power stage",
        "Verify charger temperature sensor calibration",
        "Confirm cabinet ventilation and ambient temperature at the bay",
        "Review recent CHG_TEMP_HIGH fault codes",
    ],
    "power_delivery": [
        "Measure actual DC output against rated output under load",
        "Inspect DC output connectors and cabling for wear or corrosion",
        "Test output current/voltage sensor calibration",
        "Check power stage (IGBT/MOSFET) for degradation",
        "Review recent error codes",
    ],
    "efficiency_loss": [
        "Compare input vs output power to quantify conversion loss",
        "Inspect power conversion stage and filter capacitors",
        "Check for derating caused by thermal throttling",
        "Verify charger firmware version and charging profile",
        "Review recent error codes",
    ],
    "supply_quality": [
        "Measure incoming AC supply voltage stability at the panel",
        "Check upstream breaker, contactor and input wiring terminations",
        "Review site power quality (sags/surges) with the facility team",
        "Inspect input filter stage",
        "Escalate to site electrical if instability is upstream of the charger",
    ],
    "reliability": [
        "Check charger communication module and network link",
        "Inspect control board and internal wiring harness",
        "Review fault-code history for a repeating pattern",
        "Power-cycle the unit and confirm it rejoins the network",
        "Verify firmware version against the fleet baseline",
    ],
    None: [
        "No action required - charger operating within normal parameters",
    ],
}


def compute_charger_recommendations(risk: pd.DataFrame) -> pd.DataFrame:
    records: list[dict] = []
    for _, row in risk.iterrows():
        priority = row["priority"]
        issue_code = row["likely_issue_code"]
        checks = SUGGESTED_CHECKS.get(issue_code, SUGGESTED_CHECKS[None])

        records.append(
            {
                "charger_uid": row["charger_uid"],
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
