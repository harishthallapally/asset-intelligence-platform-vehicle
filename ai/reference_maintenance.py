"""
Service schedule and incident history per station - the operational RECORD,
as distinct from telemetry.

Why this is a reference table and not something derived from the parquet
tables: the generated telemetry window is 91 days (see
scripts/generate_multi_station_dataset.py's DATE_START). Two of the demo's
questions cannot be answered from 91 days of telemetry no matter how it is
analysed:

  * "this station failed during last year's monsoon, will it again?"
    - needs multiple YEARS, so the same season can be compared across them.
  * "this station fails often" - needs a failure COUNT over a period long
    enough for a rate to mean anything.

Real fleets do not answer those from telemetry either. They answer them from
the work-order / CMMS system, which is a different record with a different
retention: telemetry tells you what a station is doing now, the service log
tells you what has been done to it and what broke before. This module is that
second record, and every engine reading it stamps its output with a `basis`
saying so (see ai/engines/maintenance_due.py, ai/engines/recurrence_risk.py),
exactly as ai/reference.py's climate table does for seasonal projections.

Dates are demo fixtures, chosen against the dataset's own window (which ends
2026-09-10) so "overdue by N days" and "N days into the monsoon window" line
up with what the telemetry shows. They are not real SUN Mobility records.
"""

from __future__ import annotations

from datetime import date

# ---------------------------------------------------------------------------
# Preventive-maintenance plan. `interval_days` is the station's service cycle,
# `last_service` the last completed visit. Overdue = last_service +
# interval_days is in the past relative to the data's own newest date.
# ---------------------------------------------------------------------------
STATION_SERVICE_PLAN: dict[str, dict] = {
    # --- the headline: healthy on telemetry, badly overdue on the calendar ---
    "QIS007": {"last_service": "2026-01-05", "interval_days": 180, "vendor": "EastZone FieldOps"},
    # --- approaching, useful as "schedule these next" ---
    "QIS013": {"last_service": "2026-03-30", "interval_days": 180, "vendor": "Central FieldOps"},
    "QIS002": {"last_service": "2026-03-18", "interval_days": 180, "vendor": "West FieldOps"},
    # --- mildly overdue ---
    "QIS020": {"last_service": "2026-02-28", "interval_days": 180, "vendor": "West FieldOps"},
    # --- everything else on schedule ---
    "QIS001": {"last_service": "2026-06-20", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS003": {"last_service": "2026-07-02", "interval_days": 180, "vendor": "North FieldOps"},
    "QIS004": {"last_service": "2026-06-11", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS005": {"last_service": "2026-05-29", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS006": {"last_service": "2026-07-24", "interval_days": 180, "vendor": "West FieldOps"},
    "QIS008": {"last_service": "2026-06-05", "interval_days": 180, "vendor": "West FieldOps"},
    "QIS009": {"last_service": "2026-07-15", "interval_days": 180, "vendor": "North FieldOps"},
    "QIS010": {"last_service": "2026-06-28", "interval_days": 180, "vendor": "North FieldOps"},
    "QIS011": {"last_service": "2026-08-01", "interval_days": 180, "vendor": "North FieldOps"},
    "QIS012": {"last_service": "2026-07-08", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS014": {"last_service": "2026-06-16", "interval_days": 180, "vendor": "West FieldOps"},
    "QIS015": {"last_service": "2026-05-21", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS016": {"last_service": "2026-06-02", "interval_days": 180, "vendor": "West FieldOps"},
    "QIS017": {"last_service": "2026-07-19", "interval_days": 180, "vendor": "Central FieldOps"},
    "QIS018": {"last_service": "2026-06-24", "interval_days": 180, "vendor": "East FieldOps"},
    "QIS019": {"last_service": "2026-07-11", "interval_days": 180, "vendor": "East FieldOps"},
    "QIS021": {"last_service": "2026-08-06", "interval_days": 180, "vendor": "West FieldOps"},
    "QIS022": {"last_service": "2026-06-30", "interval_days": 180, "vendor": "East FieldOps"},
    "QIS023": {"last_service": "2026-07-27", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS024": {"last_service": "2026-08-12", "interval_days": 180, "vendor": "East FieldOps"},
    "QIS025": {"last_service": "2026-06-09", "interval_days": 180, "vendor": "South FieldOps"},
    "QIS026": {"last_service": "2026-07-31", "interval_days": 180, "vendor": "South FieldOps"},
}

# ---------------------------------------------------------------------------
# Closed incident history (work orders). Only stations with a history worth
# learning from are listed - an absent station means "no recorded incidents",
# not "no data".
#
# `season` is the India Meteorological Department season the incident fell in,
# stored explicitly rather than re-derived from the date so the seasonal
# recurrence check reads the same label the field team would have written.
# ---------------------------------------------------------------------------
STATION_INCIDENTS: dict[str, list[dict]] = {
    # Guwahati, Assam - the wettest station in the fleet. Comms/water incidents
    # in BOTH previous monsoons, and the dataset's own window ends inside the
    # 2026 monsoon, so history and live telemetry point the same way.
    "QIS022": [
        {"date": "2024-07-29", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 19.5, "root_cause": "Backhaul link loss during heavy rainfall"},
        {"date": "2024-08-21", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 26.0, "root_cause": "Repeat backhaul loss; temporary LTE failover deployed"},
        {"date": "2025-08-06", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 31.5, "root_cause": "Backhaul link loss during heavy rainfall"},
        {"date": "2025-09-02", "season": "monsoon", "category": "water_ingress",
         "downtime_hours": 44.0, "root_cause": "Water ingress into cabinet; two chargers replaced"},
    ],
    # Pune - no seasonal pattern, but a high and steady failure RATE, with one
    # root cause behind most of it. This is the "fix the cause, not the
    # symptom" story.
    "QIS006": [
        {"date": "2025-07-18", "season": "monsoon", "category": "charger_fault",
         "downtime_hours": 8.0, "root_cause": "Power module failure - charger CHG04"},
        {"date": "2025-09-26", "season": "post_monsoon", "category": "charger_fault",
         "downtime_hours": 11.5, "root_cause": "Power module failure - charger CHG09"},
        {"date": "2025-12-04", "season": "winter", "category": "swap_mechanism",
         "downtime_hours": 6.0, "root_cause": "Swap actuator jam - dock D07"},
        {"date": "2026-02-15", "season": "winter", "category": "charger_fault",
         "downtime_hours": 9.5, "root_cause": "Power module failure - charger CHG04"},
        {"date": "2026-04-28", "season": "summer", "category": "swap_mechanism",
         "downtime_hours": 7.0, "root_cause": "Swap actuator jam - dock D07"},
        {"date": "2026-07-20", "season": "monsoon", "category": "charger_fault",
         "downtime_hours": 13.0, "root_cause": "Power module failure - charger CHG04"},
    ],
    # Delhi - winter cold-snap recurrence. Charge-acceptance faults in BOTH
    # previous winters; as_of sits before the next winter window, so this
    # surfaces as "similar behaviour observed earlier, season approaching".
    "QIS003": [
        {"date": "2024-12-18", "season": "winter", "category": "charger_fault",
         "downtime_hours": 7.5, "root_cause": "Charge-acceptance fault in cold ambient - charger CHG05"},
        {"date": "2025-01-22", "season": "winter", "category": "charger_fault",
         "downtime_hours": 9.0, "root_cause": "Charge-acceptance fault in cold ambient - charger CHG05"},
        {"date": "2025-12-30", "season": "winter", "category": "charger_fault",
         "downtime_hours": 8.5, "root_cause": "Charge-acceptance fault in cold ambient - charger CHG11"},
        {"date": "2026-01-14", "season": "winter", "category": "battery_thermal",
         "downtime_hours": 6.5, "root_cause": "Slow charge acceptance, low pack temperature"},
    ],
    # Chennai - a steady, regular failure RATE with no seasonal tie: a charger
    # fault roughly every two months. The "recurring cause" story.
    "QIS009": [
        {"date": "2025-11-10", "season": "post_monsoon", "category": "charger_fault",
         "downtime_hours": 6.0, "root_cause": "Cooling fan failure - charger CHG03"},
        {"date": "2026-01-15", "season": "winter", "category": "charger_fault",
         "downtime_hours": 7.5, "root_cause": "Cooling fan failure - charger CHG07"},
        {"date": "2026-03-20", "season": "summer", "category": "charger_fault",
         "downtime_hours": 8.0, "root_cause": "Cooling fan failure - charger CHG03"},
        {"date": "2026-05-25", "season": "summer", "category": "charger_fault",
         "downtime_hours": 9.5, "root_cause": "Thermal derating under high ambient - charger CHG12"},
        {"date": "2026-07-30", "season": "monsoon", "category": "charger_fault",
         "downtime_hours": 8.5, "root_cause": "Cooling fan failure - charger CHG03"},
    ],
    # Kolkata - monsoon water-ingress / connectivity recurrence across two years.
    "QIS013": [
        {"date": "2024-07-15", "season": "monsoon", "category": "water_ingress",
         "downtime_hours": 22.0, "root_cause": "Cabinet water ingress during heavy rainfall"},
        {"date": "2024-08-20", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 15.5, "root_cause": "Backhaul loss during storm"},
        {"date": "2025-07-10", "season": "monsoon", "category": "water_ingress",
         "downtime_hours": 27.0, "root_cause": "Cabinet water ingress; door seal replaced"},
        {"date": "2025-08-25", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 18.0, "root_cause": "Backhaul loss during storm"},
    ],
    # Jaipur - regular swap-mechanism failure rate, one dominant cause.
    "QIS020": [
        {"date": "2025-12-05", "season": "winter", "category": "swap_mechanism",
         "downtime_hours": 5.5, "root_cause": "Swap actuator wear - dock D03"},
        {"date": "2026-02-28", "season": "winter", "category": "swap_mechanism",
         "downtime_hours": 6.0, "root_cause": "Swap actuator wear - dock D03"},
        {"date": "2026-05-15", "season": "summer", "category": "swap_mechanism",
         "downtime_hours": 7.0, "root_cause": "Swap actuator wear - dock D09"},
        {"date": "2026-08-01", "season": "monsoon", "category": "swap_mechanism",
         "downtime_hours": 6.5, "root_cause": "Swap actuator wear - dock D03"},
    ],
    # A couple of low-count histories so the engines are exercised against
    # stations that must NOT trigger - one incident is not a pattern.
    "QIS018": [
        {"date": "2026-05-11", "season": "summer", "category": "throughput",
         "downtime_hours": 5.0, "root_cause": "Swap queue backlog during peak demand"},
    ],
    "QIS017": [
        {"date": "2025-11-19", "season": "post_monsoon", "category": "charger_fault",
         "downtime_hours": 4.5, "root_cause": "Contactor replacement - charger CHG02"},
    ],
}

# Incident history for NON-station assets (vehicles, batteries, chargers),
# keyed by the same asset_id the scoring engines use. Same shape and same
# recurrence engine as STATION_INCIDENTS - surfaced under each asset's own AI
# Insight panel via ai/engines/recurrence_risk.py's build_incident_insights().
# Only a handful of assets carry a history worth a pattern; the rest simply
# have none, which the engine treats as "no recorded incidents".
ASSET_INCIDENTS: dict[str, list[dict]] = {
    # --- 2W EV vehicles ---
    # Repeated battery-thermal shutdowns, one recurring cause - a rate story.
    "EV-2W-1005": [
        {"date": "2025-11-22", "season": "post_monsoon", "category": "battery_thermal",
         "downtime_hours": 5.0, "root_cause": "Pack over-temperature shutdown - cell block B"},
        {"date": "2026-01-28", "season": "winter", "category": "battery_thermal",
         "downtime_hours": 6.5, "root_cause": "Pack over-temperature shutdown - cell block B"},
        {"date": "2026-04-05", "season": "summer", "category": "battery_thermal",
         "downtime_hours": 7.0, "root_cause": "Pack over-temperature shutdown - cell block B"},
        {"date": "2026-06-18", "season": "monsoon", "category": "charging",
         "downtime_hours": 4.5, "root_cause": "Slow charge acceptance after thermal event"},
        {"date": "2026-08-24", "season": "monsoon", "category": "battery_thermal",
         "downtime_hours": 8.0, "root_cause": "Pack over-temperature shutdown - cell block B"},
    ],
    # Motor/controller heat events - a rate story with a dominant cause.
    "EV-2W-1032": [
        {"date": "2025-12-11", "season": "winter", "category": "motor_thermal",
         "downtime_hours": 6.0, "root_cause": "Controller thermal derating under load"},
        {"date": "2026-02-27", "season": "winter", "category": "motor_thermal",
         "downtime_hours": 7.5, "root_cause": "Controller thermal derating under load"},
        {"date": "2026-05-30", "season": "summer", "category": "motor_thermal",
         "downtime_hours": 9.0, "root_cause": "Controller thermal derating under load"},
        {"date": "2026-08-12", "season": "monsoon", "category": "motor_thermal",
         "downtime_hours": 8.5, "root_cause": "Motor bearing wear - vibration flagged"},
    ],
    # --- batteries ---
    # Recurring cell imbalance / BMS faults on one pack - a rate story.
    "BAT02050": [
        {"date": "2025-12-02", "season": "winter", "category": "cell_imbalance",
         "downtime_hours": 3.0, "root_cause": "Cell imbalance flagged by BMS - block 3"},
        {"date": "2026-02-20", "season": "winter", "category": "bms_fault",
         "downtime_hours": 4.0, "root_cause": "Cell imbalance flagged by BMS - block 3"},
        {"date": "2026-05-08", "season": "summer", "category": "cell_imbalance",
         "downtime_hours": 3.5, "root_cause": "Cell imbalance flagged by BMS - block 3"},
        {"date": "2026-07-25", "season": "monsoon", "category": "bms_fault",
         "downtime_hours": 5.0, "root_cause": "BMS comms error during balancing"},
    ],
    # --- chargers ---
    # Cooling-fan failures on one charger unit - a rate story.
    "QIS019-CHG06": [
        {"date": "2025-11-30", "season": "post_monsoon", "category": "charger_fault",
         "downtime_hours": 6.0, "root_cause": "Cooling fan failure"},
        {"date": "2026-02-10", "season": "winter", "category": "charger_fault",
         "downtime_hours": 7.0, "root_cause": "Cooling fan failure"},
        {"date": "2026-04-22", "season": "summer", "category": "charger_fault",
         "downtime_hours": 8.5, "root_cause": "Cooling fan failure"},
        {"date": "2026-07-15", "season": "monsoon", "category": "charger_fault",
         "downtime_hours": 7.5, "root_cause": "Thermal derating; fan replaced"},
    ],
    # Monsoon comms/water recurrence on a charger unit - a seasonal story.
    "QIS018-CHG07": [
        {"date": "2025-07-20", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 9.0, "root_cause": "Comms loss during heavy rainfall"},
        {"date": "2025-09-01", "season": "monsoon", "category": "water_ingress",
         "downtime_hours": 12.0, "root_cause": "Moisture in charger cabinet"},
        {"date": "2026-07-11", "season": "monsoon", "category": "connectivity",
         "downtime_hours": 10.0, "root_cause": "Comms loss during heavy rainfall"},
        {"date": "2026-08-28", "season": "monsoon", "category": "water_ingress",
         "downtime_hours": 11.5, "root_cause": "Moisture in charger cabinet"},
    ],
}


# Curated AI-Insight scenarios (Phase 1 demo). Unlike the incident-history
# insights above, these are scripted findings attached to named assets - a
# firmware correlation, a post-update regression, an ineffective repair - that
# express operational context the telemetry alone cannot. Each entry is already
# in the AIInsight shape the asset panels render, so backend/repository.py only
# has to append them.
CURATED_INSIGHTS: dict[str, list[dict]] = {
    # Item 1: firmware correlation - the seasonal story for this vehicle is
    # replaced by "another vehicle on the same software has the same issue".
    "EV-2W-1015": [
        {
            "category": "firmware_correlation", "label": "Fleet / firmware correlation",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Similar issue reported on another vehicle running the same software version 2.2.0",
            "detail": (
                "EV-2W-1075, also on firmware 2.2.0, is showing the same telematics / connectivity "
                "degradation. Software 2.2.0 is over-represented among at-risk vehicles - this looks "
                "like a software issue, not an isolated vehicle fault."
            ),
            "recommended_action": "Review the 2.2.0 rollout across the fleet before dispatching per-vehicle field work.",
            "note": "Cross-vehicle correlation by software version, not a single-vehicle telemetry finding.",
        },
    ],
    # Item 3: abnormal behaviour after the latest software update (2.2.3)
    "EV-2W-1112": [
        {
            "category": "firmware_regression", "label": "Post-update regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Abnormal behaviour observed after update to software version 2.2.3",
            "detail": (
                "This vehicle was updated to 2.2.3 (latest). Connectivity and power-management anomalies "
                "began after the update - the behaviour was not present on the prior build."
            ),
            "recommended_action": "Consider rolling 2.2.3 back on this cohort and hold further rollout pending review.",
            "note": "Regression correlated with the 2.2.3 update, not a standalone telemetry deviation.",
        },
    ],
    "EV-2W-1158": [
        {
            "category": "firmware_regression", "label": "Post-update regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Abnormal behaviour observed after update to software version 2.2.3",
            "detail": (
                "Updated to 2.2.3 (latest). Battery / energy-management behaviour turned anomalous after "
                "the update; earlier builds ran within range."
            ),
            "recommended_action": "Hold the 2.2.3 rollout; validate energy-management calibration on this build.",
            "note": "Regression correlated with the 2.2.3 update.",
        },
    ],
    "EV-2W-1144": [
        {
            "category": "firmware_regression", "label": "Post-update regression",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Abnormal behaviour observed after update to software version 2.2.3",
            "detail": "Updated to 2.2.3 (latest); telematics anomalies appeared post-update.",
            "recommended_action": "Include in the 2.2.3 rollback cohort.",
            "note": "Regression correlated with the 2.2.3 update.",
        },
    ],
    # Item 4: "observed three times in the last three months"
    "EV-2W-1005": [
        {
            "category": "recurring_pattern", "label": "Recurring pattern",
            "severity": "HIGH", "basis": "incident_history", "contributes_uplift": True,
            "headline": "This pattern has been observed three times in the last three months",
            "detail": (
                "The same battery-thermal signature recurred in the last three monthly cycles. A repeating "
                "pattern at this cadence points to a root cause that has not been cleared."
            ),
            "recommended_action": "Treat as a recurring root cause, not three separate events.",
            "note": "Pattern recurrence from the service log plus telemetry.",
        },
    ],
    "QIS019-CHG06": [
        {
            "category": "recurring_pattern", "label": "Recurring pattern",
            "severity": "HIGH", "basis": "incident_history", "contributes_uplift": True,
            "headline": "This pattern has been observed three times in the last three months",
            "detail": "The cooling-fan / thermal fault has recurred in each of the last three months on this charger.",
            "recommended_action": "Replace the recurring component and verify the thermal path end-to-end.",
            "note": "Pattern recurrence from the charger's service log.",
        },
    ],
    "QIS006": [
        {
            "category": "recurring_pattern", "label": "Recurring pattern",
            "severity": "HIGH", "basis": "incident_history", "contributes_uplift": True,
            "headline": "This pattern has been observed three times in the last three months",
            "detail": "The same power-module failure has recurred three times in the last three months at this station.",
            "recommended_action": "Address the common power-module root cause across the affected bays.",
            "note": "Pattern recurrence from the station's incident log.",
        },
    ],
    # Item 5: ineffective repair (a second vehicle besides EV-2W-1015 above)
    "EV-2W-1032": [
        {
            "category": "ineffective_repair", "label": "Prior repair ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "Instrument cluster unit replaced three months ago, but the issue persists",
            "detail": (
                "Cluster/controller unit replaced ~3 months ago following motor-thermal warnings. The same "
                "signature has returned - the replacement did not resolve the underlying fault."
            ),
            "recommended_action": "Inspect the motor/controller wiring and cooling path rather than re-replacing the unit.",
            "note": "From the field service log.",
        },
    ],
    "EV-2W-1044": [
        {
            "category": "ineffective_repair", "label": "Prior repair ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "Instrument cluster unit replaced three months ago, but the issue persists",
            "detail": "Cluster unit replaced ~3 months ago; the fault signature has re-emerged.",
            "recommended_action": "Escalate root-cause analysis beyond unit replacement.",
            "note": "From the field service log.",
        },
    ],
    # Item 5 (moved off EV-2W-1015): a fresh, non-repeated vehicle with a
    # motor/powertrain fault whose earlier unit replacement did not hold.
    "EV-2W-1095": [
        {
            "category": "ineffective_repair", "label": "Prior repair ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "Instrument cluster unit replaced three months ago, but the issue persists",
            "detail": (
                "A cluster/controller unit replacement was carried out ~3 months ago following "
                "motor/powertrain thermal warnings. The same signature has returned, so the "
                "replacement did not address the root cause."
            ),
            "recommended_action": "Inspect the motor/controller wiring and cooling path rather than re-replacing the unit.",
            "note": "From the field service log, cross-referenced with current telemetry.",
        },
    ],
    # Item 6: field issue closed but persists (non-vehicle assets)
    "BAT02050": [
        {
            "category": "ineffective_field_action", "label": "Field action ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "A field issue was closed three weeks ago, but the problem persists",
            "detail": (
                "A field ticket for cell-imbalance on this pack was closed ~3 weeks ago. Telemetry shows "
                "the imbalance has re-emerged, so the closure was premature."
            ),
            "recommended_action": "Re-open the ticket; run a full balancing cycle and re-test before closing.",
            "note": "Field ticket status cross-referenced with current telemetry.",
        },
    ],
    "QIS009": [
        {
            "category": "ineffective_field_action", "label": "Field action ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "A field issue was closed three weeks ago, but the problem persists",
            "detail": (
                "A charger-fault ticket at this station was closed ~3 weeks ago. The same fault rate has "
                "returned - the fix did not hold."
            ),
            "recommended_action": "Re-open and address the dominant recurring cause rather than the symptom.",
            "note": "Field ticket status cross-referenced with current telemetry.",
        },
    ],
}


def curated_insights_for(asset_id: str) -> list[dict]:
    """Scripted demo AI-Insight scenarios attached to a specific asset, or []."""
    return CURATED_INSIGHTS.get(asset_id, [])


def asset_incidents_for(asset_id: str) -> list[dict]:
    """Incident history for any non-station asset (vehicle / battery / charger),
    or [] if none is on record."""
    return ASSET_INCIDENTS.get(asset_id, [])


# IMD season windows (month, day) inclusive-start / inclusive-end. Monsoon is
# the one that matters for this fleet; the rest are here so a season label in
# STATION_INCIDENTS always resolves.
SEASON_WINDOWS: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "winter": ((12, 1), (2, 28)),
    "summer": ((3, 1), (5, 31)),
    "monsoon": ((6, 1), (9, 30)),
    "post_monsoon": ((10, 1), (11, 30)),
}

SEASON_LABELS = {
    "winter": "winter",
    "summer": "summer",
    "monsoon": "monsoon",
    "post_monsoon": "post-monsoon",
}


def service_plan_for(station_id: str) -> dict | None:
    return STATION_SERVICE_PLAN.get(station_id)


def incidents_for(station_id: str) -> list[dict]:
    return STATION_INCIDENTS.get(station_id, [])


def season_contains(season: str, day: date) -> bool:
    """True if `day` falls inside `season`'s window. Handles winter wrapping
    across the year boundary (Dec -> Feb)."""
    window = SEASON_WINDOWS.get(season)
    if window is None:
        return False
    (sm, sd), (em, ed) = window
    start_ord, end_ord, day_ord = (sm, sd), (em, ed), (day.month, day.day)
    if start_ord <= end_ord:
        return start_ord <= day_ord <= end_ord
    return day_ord >= start_ord or day_ord <= end_ord  # wraps the year


def season_bounds(season: str, ref: date) -> tuple[date, date] | None:
    """The concrete start/end dates of `season`'s occurrence containing (or
    most recently before) `ref`."""
    window = SEASON_WINDOWS.get(season)
    if window is None:
        return None
    (sm, sd), (em, ed) = window
    year = ref.year
    start = date(year, sm, sd)
    if (sm, sd) <= (em, ed):
        end = date(year, em, ed)
    else:  # winter: starts this year, ends next
        end = date(year + 1, em, ed)
    if ref < start:  # ref is before this year's occurrence - use last year's
        start = date(year - 1, sm, sd)
        end = date(year if (sm, sd) <= (em, ed) else year, em, ed)
    return start, end
