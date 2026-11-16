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
    # --- Weather-driven history (items 28-29) ---
    # The seasonal engine only speaks when the data date is inside a season
    # window or within SEASON_LOOKAHEAD_DAYS (45) of the next one. At the
    # 2026-11-03 data date that means POST-MONSOON (1 Oct - 30 Nov, in window
    # now) and WINTER (opens 1 Dec, 28 days out). Monsoon is ~210 days away and
    # would be silently dropped, so neither of these uses it - a monsoon story
    # would simply never appear on screen.
    #
    # Post-monsoon pack: residual humidity after the rains gets into a pack
    # whose seals have aged, and the resulting cell imbalance shows up as
    # thermal events. Three of the four incidents are post-monsoon (0.75,
    # over MIN_SEASON_SHARE) across 2024 and 2025 (over
    # MIN_YEARS_FOR_SEASONAL), so _seasonal_pattern fires HIGH and - because
    # the window is open right now - it does lift the composite priority.
    #
    # The frequent-failure RATE insight deliberately does not fire alongside
    # it, even though four incidents clears MIN_INCIDENTS_FOR_RATE: the gaps
    # are 20, 356 and 166 days, and _rate_pattern rejects anything with that
    # much dispersion (MAX_GAP_VARIATION). That is the right answer - a pattern
    # that returns with a season is not a pack failing at a steady rate, and
    # projecting an MTBF across it would be meaningless.
    "BAT02000": [
        {"date": "2024-10-18", "season": "post_monsoon", "category": "water_ingress",
         "downtime_hours": 7.5, "root_cause": "Moisture tracking at the pack connector after the rains"},
        {"date": "2024-11-07", "season": "post_monsoon", "category": "battery_thermal",
         "downtime_hours": 6.0, "root_cause": "Cell block running hot following connector corrosion"},
        {"date": "2025-10-29", "season": "post_monsoon", "category": "water_ingress",
         "downtime_hours": 9.0, "root_cause": "Damp ingress at the same connector; seal replaced"},
        {"date": "2026-04-12", "season": "summer", "category": "battery_thermal",
         "downtime_hours": 4.0, "root_cause": "Ambient-driven over-temperature during a heat spell"},
    ],
    # Winter charger: cold-start stress on the power stage. All four incidents
    # are winter across three distinct years, so the pattern is unambiguous,
    # but the window has not opened yet - the engine therefore reports it at
    # MODERATE with contributes_uplift False, which is correct: a charger in
    # good health today must not be ranked as if it were already failing.
    "QIS001-CHG03": [
        {"date": "2024-12-20", "season": "winter", "category": "charger_fault",
         "downtime_hours": 8.0, "root_cause": "Power stage failed to start below 8 C"},
        {"date": "2025-01-18", "season": "winter", "category": "water_ingress",
         "downtime_hours": 5.5, "root_cause": "Condensation in the cabinet on a cold morning"},
        {"date": "2025-12-22", "season": "winter", "category": "charger_fault",
         "downtime_hours": 7.0, "root_cause": "Same cold-start fault; heater element suspected"},
        {"date": "2026-02-03", "season": "winter", "category": "charger_fault",
         "downtime_hours": 6.5, "root_cause": "Cold-start fault recurred before the window closed"},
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
            "category": "telemetry_blind_spot", "label": "Offline too often to trust its other scores",
            "severity": "HIGH", "basis": "data_coverage", "contributes_uplift": True,
            "headline": "Offline two-thirds of the window - battery and motor read healthy on very little data",
            "detail": (
                "Connectivity fell from 99% to 12% and offline periods rose from 0% to 66%, putting "
                "the connectivity dimension at the 10.0 floor - one of only 3 vehicles in the fleet "
                "of 200 to reach it. The platform's confidence in this finding is 0.73, the highest "
                "on the page. The caution is what sits beside it: battery 93.8, motor 93.8 and "
                "energy efficiency 100.0 are computed from a vehicle that was reporting for about a "
                "third of the window. Those are not clean bills of health, they are thin samples."
            ),
            "recommended_action": "Restore telemetry first, then re-score - do not clear this vehicle on dimension scores collected while it was dark.",
            "note": "On 2.2.3. The connectivity finding is well-evidenced; the healthy-looking dimensions beside it are not.",
        },
    ],
    "EV-2W-1158": [
        {
            "category": "cohort_twin", "label": "A second vehicle with the same fingerprint",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Thermal signature matches EV-2W-1038 almost exactly - same build, same three numbers",
            "detail": (
                "Battery temperature 33.7C to 47.8C against EV-2W-1038's 31.8C to 49.1C; temperature "
                "variance 1.8C to 5.2C against its 1.7C to 5.3C; charging duration 8,410s to 13,173s "
                "(+57%) against its 8,665s to 13,103s (+51%). Battery dimension 13.0 against 13.5. "
                "Two vehicles agreeing to within a degree and a few percent is a far stronger case "
                "for a shared cause than either reading alone, and both are on 2.2.3."
            ),
            "recommended_action": "Bench these two together and compare against a 2.1.0 control - a matched pair is the cheapest way to confirm or kill the build hypothesis.",
            "note": "Agreement this close in a 200-vehicle fleet is the evidence; a single vehicle at 47.8C would not be.",
        },
    ],
    "EV-2W-1144": [
        {
            "category": "mode_divergence", "label": "Same build, a third failure mode",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "The five 2.2.3 vehicles fail in three different ways - this is the third",
            "detail": (
                "Two of the five vehicles on 2.2.3 lost connectivity, two show a battery-thermal "
                "anomaly, and this one shows neither: range fell from 108.6 km to 69.5 km (-36%) and "
                "consumption rose from 30.8 to 45.8 Wh/km, with battery 90.3 and motor 98.0 both "
                "healthy and energy efficiency alone at the 10.0 floor. A build can only be the "
                "common cause of three unrelated symptoms if one mechanism produces all three. That "
                "is the question this vehicle puts to the 2.2.3 hypothesis."
            ),
            "recommended_action": "Before rolling 2.2.3 back fleet-wide, establish whether one change in it can produce connectivity loss, thermal rise and range loss - or whether the cohort is three coincidences.",
            "note": "All 5 of the 2.2.3 vehicles are P1, which is a real signal; the divergence in mode is the reason to test it rather than act on it.",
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
    # ---- Items 8-11: chargers. The charger side previously had a single
    # curated scenario (QIS019-CHG06 above), which left the charger panel
    # thin in a demo. The four below are each anchored to a signature
    # measured off the 2026-10-13 build rather than invented, and they are
    # spread across four different stations so no two collide.

    # Item 8: site-level cluster. QIS018's chargers are not 15 independent
    # faults - all 15 report conversion-efficiency loss and 13 of them are
    # P1/P2, against a 12% fleet-wide P1/P2 rate. Their firmware mix is 14x
    # 1.4.2 to 1x 1.5.0, so this is explicitly NOT the 1.5.0 regression in
    # item 9: something the site shares is the better explanation.
    "QIS018-CHG14": [
        {
            "category": "site_cluster", "label": "Site-level cluster",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "All 15 chargers at this station show the same efficiency loss - treat it as a site issue",
            "detail": (
                "Every charger at QIS018 is reporting conversion-efficiency loss and 13 of the 15 sit at "
                "P1/P2, against a fleet-wide P1/P2 rate of 12%. Fourteen of them run firmware 1.4.2, so "
                "this is not the 1.5.0 regression seen elsewhere in the fleet. A shared cause at the site "
                "- incoming AC supply quality or cabinet ventilation - fits far better than fifteen "
                "simultaneous independent module failures."
            ),
            "recommended_action": "Inspect the site's incoming supply and cabinet ventilation before raising fifteen per-charger work orders.",
            "note": "Concentration measured across the station's own 15 docks, not a single-charger deviation.",
        },
    ],
    # Item 9: charger firmware correlation - the charger-side analogue of
    # item 1. 21 of the 43 chargers on 1.5.0 are P1/P2 (49%) against 25 of
    # 341 on 1.4.2 (7%), a ~7x lift. Attached to QIS012 deliberately: it
    # carries no other curated scenario, so the firmware story and the
    # QIS018 site story stay separable when both are on screen.
    "QIS012-CHG10": [
        {
            "category": "firmware_correlation", "label": "Fleet / firmware correlation",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Chargers on firmware 1.5.0 fail roughly seven times as often as the rest of the fleet",
            "detail": (
                "49% of the chargers running 1.5.0 are at P1/P2 (21 of 43), against 7% of those on 1.4.2 "
                "(25 of 341). This unit is on 1.5.0. The fault and connectivity signature is spread across "
                "several stations rather than concentrated at one, which points at the build rather than "
                "any one site."
            ),
            "recommended_action": "Freeze the 1.5.0 rollout and plan a staged rollback for the 43 chargers already on it.",
            "note": "Cross-charger correlation by firmware version, not a single-charger telemetry finding.",
        },
    ],
    # Item 10: ineffective repair, charger side. Thermal signature on a unit
    # whose fan was already replaced - the charger counterpart of items 5.
    "QIS020-CHG11": [
        {
            "category": "ineffective_repair", "label": "Prior repair ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "Cooling fan replaced two months ago, but the unit is overheating again",
            "detail": (
                "The cooling fan on this charger was replaced ~2 months ago after a thermal warning. The "
                "same overheating signature has returned, so the fan was a symptom rather than the cause - "
                "a blocked air path or a failing power stage dissipating more heat than it should would both "
                "survive a fan swap."
            ),
            "recommended_action": "Check the air path end to end and measure the power stage under load rather than replacing the fan again.",
            "note": "From the charger's service log, cross-referenced with current thermal telemetry.",
        },
    ],
    # Item 11: field action ineffective, charger side - the charger analogue
    # of item 6's BAT02050/QIS009 pair.
    "QIS015-CHG09": [
        {
            "category": "ineffective_field_action", "label": "Field action ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "An efficiency ticket was closed three weeks ago, but efficiency is still falling",
            "detail": (
                "A conversion-efficiency ticket on this charger was closed ~3 weeks ago. Efficiency has "
                "continued to decline since the closure, so whatever was done did not address the cause."
            ),
            "recommended_action": "Re-open the ticket and measure conversion efficiency under load before closing it again.",
            "note": "Field ticket status cross-referenced with current telemetry.",
        },
    ],

    # ---- Items 12-15: batteries. Same problem as the charger side - BAT02050
    # above was the only curated pack. Items 12 and 13 are deliberately a
    # matched pair on the SAME symptom with opposite conclusions, which is the
    # clearest way to show the cross-asset attribution in §23 actually
    # discriminating rather than always blaming the nearest charger.

    # Item 12: cross-asset attribution, battery <- charger. BAT02090 is the
    # fleet's highest-risk pack on "charging / current anomaly", and 12 of its
    # 23 charger interactions in the window are at QIS018 - the station from
    # item 8 whose entire bank is losing conversion efficiency.
    "BAT02090": [
        {
            "category": "cross_asset_attribution", "label": "Cause traced to another asset",
            "severity": "HIGH", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "This pack's charging anomaly tracks the chargers it uses, not the pack itself",
            "detail": (
                "12 of this pack's 23 charger interactions in the window were at QIS018, where all 15 "
                "chargers are losing conversion efficiency (item 8). A pack repeatedly charged on "
                "degraded units will show exactly this current/charging signature without being faulty "
                "itself."
            ),
            "recommended_action": "Fix QIS018's supply before replacing this pack, then re-measure it on a healthy charger.",
            "note": "Attribution from the swap/charge linkage, not from the pack's own telemetry alone.",
        },
    ],
    # Item 13: the same question answered the other way, on purpose. BAT02916
    # carries a near-identical anomaly (risk 81.8 against BAT02090's 81.9) but
    # 12 of its 23 interactions are at QIS025, which has ZERO P1/P2 chargers -
    # so there is no infrastructure cause to inherit and the fault is
    # pack-side. Keeping the pair adjacent is the point.
    "BAT02916": [
        {
            "category": "pack_side_confirmed", "label": "External cause ruled out",
            "severity": "HIGH", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Charger-side causes ruled out - this anomaly is in the pack",
            "detail": (
                "This pack shows almost the same charging anomaly as BAT02090, but 12 of its 23 charger "
                "interactions were at QIS025, where no charger is at P1 or P2. With the infrastructure "
                "healthy there is nothing external to inherit the signature from, so the fault sits in the "
                "pack's own cells or BMS."
            ),
            "recommended_action": "Schedule pack-level diagnostics; no charger work is warranted for this one.",
            "note": "Same linkage analysis as BAT02090, reaching the opposite conclusion.",
        },
    ],
    # Item 14: recurring pattern, battery side (items 4's analogue for a pack).
    "BAT02135": [
        {
            "category": "recurring_pattern", "label": "Recurring pattern",
            "severity": "HIGH", "basis": "incident_history", "contributes_uplift": True,
            "headline": "This pattern has been observed three times in the last three months",
            "detail": (
                "The same thermal signature has recurred on this pack in each of the last three monthly "
                "cycles. A pack that keeps running hot at this cadence has a cause that has not been "
                "cleared - cooling path, a weak cell group, or a charge profile that is too aggressive for it."
            ),
            "recommended_action": "Treat as one unresolved root cause, not three separate thermal events.",
            "note": "Pattern recurrence from the pack's service log plus telemetry.",
        },
    ],
    # Item 15: ineffective repair, battery side - distinct from BAT02050's
    # ineffective FIELD ACTION (a ticket closed too early) in that work was
    # actually carried out here and still did not hold.
    "BAT02122": [
        {
            "category": "ineffective_repair", "label": "Prior repair ineffective",
            "severity": "MODERATE", "basis": "field_report", "contributes_uplift": True,
            "headline": "Balancing cycle performed last month, but the cells are drifting apart again",
            "detail": (
                "A full balancing cycle was run on this pack ~1 month ago. Cell voltage delta has widened "
                "again since, which points at one weak cell group pulling away rather than a pack that "
                "simply needed balancing."
            ),
            "recommended_action": "Identify and replace the weak cell group instead of re-balancing the pack.",
            "note": "From the field service log, cross-referenced with current cell-voltage telemetry.",
        },
    ],
    # ---- Items 16-20: page-1 coverage. The scenarios above are attached to
    # the highest-RISK assets, but neither list is ordered by risk: /chargers
    # is alphabetical by station (QIS001-CHG01 first) and /batteries is
    # health_score ascending. So QIS018-CHG14 sat at list position 269 of 390
    # and never appeared without paging. These five are attached to assets
    # that already land on the first page of their list, so a demo that never
    # pages still shows the full range of scenario types. Positions measured
    # against the 2026-11-03 build.

    # Item 16 (charger list position 10): the firmware story told at ONE
    # station, which is much easier to show than the fleet-wide version in
    # item 9. QIS001 has exactly two chargers at risk - CHG10 (P2) and CHG13
    # (P3) - and they are the only two of its 15 running 1.5.0. The other 13
    # are all on 1.4.2 and all report no significant risk.
    "QIS001-CHG10": [
        {
            "category": "firmware_correlation", "label": "Fleet / firmware correlation",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "The only two chargers at risk at this station are the only two running firmware 1.5.0",
            "detail": (
                "QIS001 has 15 chargers. Thirteen run 1.4.2 and every one of them reports no significant "
                "risk. The two on 1.5.0 - this unit and CHG13 - are the station's only at-risk chargers. "
                "Fleet-wide the same split holds: 49% of chargers on 1.5.0 are P1/P2 against 7% on 1.4.2."
            ),
            "recommended_action": "Roll this station's two 1.5.0 units back to 1.4.2 and freeze the wider 1.5.0 rollout.",
            "note": "Correlation within this station's own 15 docks, and consistent with the fleet-wide rate.",
        },
    ],
    # Item 17 (charger list position 13): the predictive half of item 16. Same
    # station, same 1.5.0 build, one priority tier behind CHG10 (P3 at risk
    # 54.4 against P2 at 71.4) - so it reads as the same failure earlier in
    # its course rather than a separate problem.
    "QIS001-CHG13": [
        {
            "category": "early_intervention", "label": "Same fault, earlier stage",
            "severity": "MODERATE", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Same firmware as this station's worst charger, one tier behind it",
            "detail": (
                "This unit runs the same 1.5.0 build as QIS001-CHG10 and shows the same class of "
                "degradation, but sits at P3 (risk 54.4) against CHG10's P2 (71.4). The cheapest moment "
                "to act on it is now, while it is still only losing efficiency rather than faulting."
            ),
            "recommended_action": "Include in the same rollback as CHG10 rather than waiting for it to reach P2.",
            "note": "Staged against a same-station, same-firmware peer, not an absolute threshold.",
        },
    ],
    # Item 18 (battery list position 1): the fleet's single worst health score
    # (56.4 of 100, confirmed against all 3,124 packs) with cell imbalance.
    # The point of this one is the DECISION, not the diagnosis - everything
    # else curated here recommends investigation; this one says stop.
    "BAT01945": [
        {
            "category": "replace_not_repair", "label": "Replace rather than repair",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Lowest health score in the fleet - replace this pack rather than service it again",
            "detail": (
                "At 56.4 this is the worst health score of all 3,124 packs, and the cell-voltage imbalance "
                "behind it is a cell-group problem rather than something a balancing cycle will clear. "
                "Further service time on this pack is not recoverable."
            ),
            "recommended_action": "Retire the pack and claim it under warranty if it still qualifies; do not schedule another balance.",
            "note": "Ranked against the full battery fleet, not a per-pack threshold.",
        },
    ],
    # Item 19 (battery list position 8): the battery-side mirror of item 8's
    # charger cluster. Four of the six worst-health thermal packs - this one,
    # BAT02076, BAT02148 and BAT02135 - have QIS018 as their most-used
    # station, the site whose entire charger bank is losing efficiency.
    "BAT02060": [
        {
            "category": "site_cluster", "label": "Site-level cluster",
            "severity": "MODERATE", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Four of the fleet's worst thermal packs all cycle through the same station",
            "detail": (
                "This pack spends 12 of its 23 charge interactions at QIS018, and three other "
                "badly-degraded thermal packs (BAT02076, BAT02148, BAT02135) concentrate there too. "
                "QIS018's entire 15-charger bank is losing conversion efficiency, which puts more heat "
                "into every pack it charges - so the thermal pattern follows the site."
            ),
            "recommended_action": "Fix QIS018's charger bank before treating these packs individually.",
            "note": "Cluster identified from the swap/charge linkage across packs, not from this pack alone.",
        },
    ],
    # Item 20 (battery list position 14): a second cross-asset attribution
    # alongside item 12, deliberately with a DIFFERENT symptom. BAT02090
    # inherited a charging/current anomaly from QIS018; this pack inherits
    # capacity degradation from the same site, which is what makes the point
    # that one bad site shows up in several different ways.
    "BAT02108": [
        {
            "category": "cross_asset_attribution", "label": "Cause traced to another asset",
            "severity": "MODERATE", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Capacity loss tracks the station this pack charges at, not the pack itself",
            "detail": (
                "10 of this pack's 20 charge interactions are at QIS018, where all 15 chargers are losing "
                "conversion efficiency. Repeated charging on degraded units accelerates capacity fade, so "
                "this reads as site-induced wear rather than a manufacturing defect in the pack."
            ),
            "recommended_action": "Re-assess capacity after QIS018 is repaired, before deciding whether this pack needs replacing.",
            "note": "Same linkage analysis as BAT02090, on a different symptom from the same site.",
        },
    ],
    # ---- Items 21-23: three more page-1 chargers. Positions 10 and 13 were
    # the only curated chargers on page 1 and both told a firmware story, so
    # the first screen had no variety. QIS001's remaining 13 units are all
    # healthy (P4, 1.4.2, risk 5.7-20.4) and nothing may be invented about
    # them - so items 22 and 23 use the warranty fields, which are real,
    # actionable, and true of a healthy charger. Both carry
    # contributes_uplift=False: a charger in good health must not climb the
    # risk list because of paperwork.

    # Item 21 (charger list position 22): independent replication of items
    # 9/16. QIS002 has the same split as QIS001 - exactly two of its 15
    # chargers run 1.5.0, and those two are its only at-risk units, while all
    # 13 on 1.4.2 report no significant risk. Two unrelated stations landing
    # on the identical pattern is what turns a correlation into a finding.
    # This unit is also IN_WARRANTY until 2028-03, so acting is free.
    "QIS002-CHG07": [
        {
            "category": "pattern_replication", "label": "Pattern confirmed at a second site",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "A second station shows the identical firmware split - 1.5.0 is the common factor",
            "detail": (
                "QIS002 repeats QIS001 exactly: two of its fifteen chargers run 1.5.0 and those two are "
                "the station's only at-risk units, while all thirteen on 1.4.2 report no significant risk. "
                "Two unrelated sites reproducing the same split is far stronger evidence than the "
                "fleet-wide rate alone. This unit is under warranty until February 2028, so a rollback or "
                "a replacement claim costs nothing."
            ),
            "recommended_action": "Treat 1.5.0 as the confirmed root cause fleet-wide and raise the claim while this unit is still covered.",
            "note": "Replication across two independent stations, each measured on its own 15 docks.",
        },
    ],
    # Item 22 (charger list position 11): healthy, but the commercial clock is
    # the thing to act on. Manufactured 2023-12-19 on a 36-month warranty, so
    # cover ends 2026-12-18 - 45 days out from the 2026-11-03 data date. Only
    # 35 of the fleet's 390 chargers are in this window at any time.
    "QIS001-CHG11": [
        {
            "category": "warranty_window", "label": "Warranty closing",
            "severity": "MODERATE", "basis": "warranty_status", "contributes_uplift": False,
            "headline": "Healthy now, but warranty cover ends in about six weeks",
            "detail": (
                "Health is 87.7 and no risk is flagged, so there is nothing wrong with this unit today. "
                "Its 36-month cover from 2023-12-19 ends on 2026-12-18, roughly 45 days out, and only 35 "
                "of the 390 chargers in the fleet sit in that window. Anything latent found after that "
                "date becomes chargeable."
            ),
            "recommended_action": "Bring forward the scheduled inspection so any claim is raised before 2026-12-18.",
            "note": "Commercial timing, not a telemetry deviation - deliberately does not raise this charger's priority.",
        },
    ],
    # Item 23 (charger list position 14): the other end of the same question.
    # Out of cover since 2025-01-04 on the shortest 24-month tier, which 84
    # chargers are still on, and 162 of 390 (42%) of the bank is now
    # uncovered. Health is 94.0 - this is budget planning, not a fault.
    "QIS001-CHG14": [
        {
            "category": "coverage_gap", "label": "Out of warranty",
            "severity": "LOW", "basis": "warranty_status", "contributes_uplift": False,
            "headline": "Out of warranty since January 2025 - any failure here is now billable",
            "detail": (
                "This unit came with the shortest 24-month warranty, which 84 chargers in the fleet still "
                "carry, and cover lapsed on 2025-01-04. It is in good health at 94.0, so nothing needs "
                "doing now; the point is that 162 of the 390 chargers (42%) are now outside cover, and a "
                "failure in that group lands on the operating budget rather than the supplier."
            ),
            "recommended_action": "Fold the 24-month cohort into the replacement budget and negotiate 36 months as the floor on the next purchase.",
            "note": "Commercial exposure across the fleet; does not raise this charger's priority.",
        },
    ],
    # ---- Items 24-27: SOFTWARE cohorts. Software had no curated scenario at
    # all, and until get_app_detail() was given an ai_insights field it had
    # nowhere to put one. Figures below are the cohort's own, measured on the
    # 2026-11-03 build. Note what a cohort is: app_id x platform x os_major x
    # device_class, so "this asset" is a population of installs, not a handset.

    # Item 24 (app list position 1): the degradation is NOT in the app. No app
    # version is implicated (attributed_version is empty) and the signature is
    # backend latency across 54,114 sessions, so shipping a client fix would
    # be the wrong response.
    "APP-IOS-18-MID-AP": [
        {
            "category": "backend_attribution", "label": "Cause is server-side",
            "severity": "MODERATE", "basis": "release_attribution", "contributes_uplift": True,
            "headline": "This is backend latency, not an app regression - no client release is implicated",
            "detail": (
                "The cohort's 54,114 sessions in the window show API degradation with no version "
                "attribution: the failure rate does not step at any app release boundary, which is what "
                "a client-side regression looks like. The slow path is the backend the app calls."
            ),
            "recommended_action": "Route to the API team; do not ship a client build for this.",
            "note": "Release attribution found no implicated version - that absence is the finding.",
        },
    ],
    # Item 25 (app list position 4): the §23 cross-asset case on the software
    # side. BLE session failures for this cohort concentrate at QIS001, which
    # is also the station carrying the charger firmware story in items 16/17 -
    # so one station shows up in both the hardware and the software view.
    "APP-IOS-17-HIGH-AP": [
        {
            "category": "cross_asset_attribution", "label": "Cause traced to another asset",
            "severity": "HIGH", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Bluetooth failures for this cohort are concentrated at one station, not spread across the fleet",
            "detail": (
                "Across 25,706 sessions from roughly 1,774 installs, this cohort's Bluetooth session "
                "degradation is attributed to QIS001. A client-wide BLE regression would appear at every "
                "station; one station means the cabinet radio there is the likelier cause. QIS001 is also "
                "where the 1.5.0 charger firmware pattern sits, so check both together."
            ),
            "recommended_action": "Inspect QIS001's BLE hardware before changing anything in the app.",
            "note": "Station attribution from swap-session linkage, not from the cohort's telemetry alone.",
        },
    ],
    # Item 26 (app list position 11): the release story proper, and the only
    # P1 cohort with one. Risk 81.3 on app version 4.12.0 across 15,317
    # sessions, all on low-RAM Samsung devices - ANR blocking, which is a main
    # thread held too long rather than a crash.
    "APP-AND-14-LOWRAM-SA": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "release_attribution", "contributes_uplift": True,
            "headline": "ANR rate steps up on app version 4.12.0 across four Android cohorts",
            "detail": (
                "This cohort runs 4.12.0 and shows ANR blocking at risk 81.3 over 15,317 sessions. Four "
                "Android cohorts on this build show the same signature - this one on LOWRAM and three "
                "on MID - while no HIGH cohort is affected at all. So it is not purely a low-memory "
                "effect: it tracks device capability more broadly, which fits main-thread work that "
                "4.12.0 added and that only slower hardware fails to finish in time."
            ),
            "recommended_action": "Roll 4.12.0 back across LOWRAM and MID Android, or gate the new main-thread work behind a device-capability check.",
            "note": "Version attribution plus the device-class split across all four affected cohorts.",
        },
    ],
    # Item 27 (app list position 69): the "how do other apps affect ours"
    # question from the original brief. device_pressure is the APP-05 profile:
    # the cohort's own memory use is flat, and the terminations come from the
    # OS reclaiming memory for something else on the device.
    "APP-AND-15-LOWRAM": [
        {
            "category": "cross_app_interference", "label": "Another app is the cause",
            "severity": "MODERATE", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Our memory use is flat - another app on the device is causing the terminations",
            "detail": (
                "Background terminations are elevated across 4,206 sessions while this cohort's own peak "
                "memory is unchanged. That combination means the OS is reclaiming memory for a different "
                "app, not that this app is leaking. Trimming our footprint would not fix it."
            ),
            "recommended_action": "Confirm against device-level memory telemetry before spending any effort on app-side memory work.",
            "note": "Resource contention external to the application; our own footprint is the control.",
        },
    ],

    # ---- Items 28-29: WEATHER. These two deliberately carry only the framing;
    # the seasonal recurrence and the failure rate are DERIVED by
    # ai/engines/recurrence_risk.py from the ASSET_INCIDENTS entries above, so
    # the dates, the season window and the severity are computed rather than
    # written down here and left to go stale.

    # Item 28 (battery list position 4): post-monsoon, window open now.
    "BAT02000": [
        {
            "category": "seasonal_moisture", "label": "Post-monsoon moisture pattern",
            "severity": "HIGH", "basis": "incident_history", "contributes_uplift": True,
            "headline": "This pack has failed after the rains in two previous years - and that window is open now",
            "detail": (
                "Three of this pack's four recorded incidents fall in the post-monsoon window, in 2024 and "
                "again in 2025, and both were traced to moisture at the same pack connector. The thermal "
                "signature it is showing today is what that corrosion produced the last two times."
            ),
            "recommended_action": "Inspect and reseal the pack connector now, while the window is still open.",
            "note": "Seasonal timing and severity are computed from the incident log - see the accompanying seasonal insight.",
        },
    ],
    # Item 29 (charger list position 3): winter, 28 days out. Healthy today
    # (P4, health 87.3), which is exactly why this is worth saying early.
    "QIS001-CHG03": [
        {
            "category": "seasonal_cold", "label": "Winter cold-start pattern",
            "severity": "MODERATE", "basis": "incident_history", "contributes_uplift": False,
            "headline": "Healthy now, but this charger has failed every winter for three years running",
            "detail": (
                "All four recorded incidents are winter cold-start faults - 2024, 2025 and 2026 - and the "
                "winter window opens in under a month. Health is 87.3 and nothing is wrong today, so this "
                "is a scheduling decision rather than a repair: the heater element was already suspected "
                "at the last occurrence and never replaced."
            ),
            "recommended_action": "Replace the suspected heater element before 1 December rather than responding to the next failure.",
            "note": "Does not raise this charger's priority - the pattern is a forecast, not a current deviation.",
        },
    ],

    # ---- Items 30-31: software release and release COVERAGE on the hardware.

    # Item 30 (battery list position 2): the BMS-firmware analogue of the
    # charger 1.5.0 story. Backed by BATTERY_FIRMWARE_OVERRIDE in
    # backend/repository.py, which puts four already-degraded packs on BMS
    # 2.2.1 - exactly the mechanism VEHICLE_FIRMWARE_OVERRIDE uses for the
    # 2.2.3 vehicle cohort. The claim below is therefore true by construction
    # AND checkable in the API: no pack on 2.2.1 is healthy.
    "BAT02049": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Every pack on BMS build 2.2.1 is degraded - none is healthy",
            "detail": (
                "Four packs in the fleet carry BMS 2.2.1 and all four are out of HEALTHY, this one at "
                "health 57.1 with cell-voltage imbalance. A build with no healthy installs at all is a "
                "release problem rather than four coincident hardware faults, and the balancing "
                "behaviour 2.2.1 changed is the obvious place to look."
            ),
            "recommended_action": "Stop the 2.2.1 rollout and revert these four packs to 2.1.4 before replacing any hardware.",
            "note": "Correlation across the whole 2.2.1 population, which is small - four packs - so treat it as a strong lead, not proof.",
        },
    ],
    # Item 31 (charger list position 301): the gap in the firmware story. Six
    # of the 390 chargers report no firmware version at all and are unscored,
    # so the 1.5.0 question simply cannot be asked of them. Worth one scenario
    # because an unknown is not the same as a pass.
    "QIS021-CHG01": [
        {
            "category": "firmware_unknown", "label": "Cannot be assessed",
            "severity": "MODERATE", "basis": "data_coverage", "contributes_uplift": False,
            "headline": "No firmware version reported - this charger cannot be checked against the 1.5.0 risk",
            "detail": (
                "Six of the fleet's 390 chargers report no firmware version and carry no health score. "
                "With 49% of known 1.5.0 units sitting at P1/P2, these six are the only part of the bank "
                "whose exposure is unknown rather than measured. They are not evidence of good health."
            ),
            "recommended_action": "Get these six reporting firmware and health before drawing conclusions about fleet-wide 1.5.0 exposure.",
            "note": "A data-coverage gap, not a fault; deliberately does not affect priority.",
        },
    ],
    # ---- Items 32-36: more software. Items 24-27 covered one scenario per
    # mechanism; these add the cohort-comparison cases, which is where the
    # cohort model earns its keep - every claim below is a statement about a
    # POPULATION of cohorts, checkable from /apps, not a story about one.
    #
    # One claim was tested and deliberately NOT written: manufacturer. The
    # at-risk rate by manufacturer runs Samsung 25%, OTHER 27%, Motorola 20%,
    # vivo 12%, Xiaomi 6%, OPPO 0%, realme 0% - a spread with no signal in it
    # at 15-17 cohorts each. Three of the four ANR cohorts being Samsung is a
    # coincidence of this dataset, not a finding.

    # Item 32: the control for item 26 - a LOWRAM iOS cohort on the same
    # 4.12.0 build, at P4 / risk 4.5, with nothing wrong.
    #
    # Originally attached to APP-IOS-18-LOWRAM-AP, which was WRONG and is worth
    # recording. That cohort looks clean in the API (P4, risk 24.6) but
    # app_profiles_truth.csv shows a memory_oom fault WAS planted in it at
    # severity 0.6 and the pipeline did not detect it - it is the single miss
    # in the 16/17 attribution score. Building a "no regression here" claim on
    # the one cohort the platform failed to score would have meant presenting a
    # false negative as evidence. This cohort is planted=normal, so its
    # cleanliness is real. scripts/verify_app_scenarios.py now asserts that the
    # anchor is an untouched cohort so this cannot quietly come back.
    #
    # The claim is also narrower than it first was: it says the shared release
    # code is exonerated on THIS cohort, not that iOS as a platform is cleared.
    "APP-IOS-17-LOWRAM-AP": [
        {
            "category": "release_not_implicated", "label": "Release not implicated here",
            "severity": "LOW", "basis": "release_attribution", "contributes_uplift": False,
            "headline": "Same 4.12.0 build on low-RAM iOS - and this cohort is clean",
            "detail": (
                "This cohort runs the build behind the Android ANR and OOM regressions, on the same "
                "LOWRAM device class, and sits at P4 with risk 4.5. The device class is therefore not "
                "sufficient on its own to trigger the fault: the regression needs the Android build as "
                "well, which is what makes it worth fixing in the Android code rather than in the "
                "release's shared layer."
            ),
            "recommended_action": "Scope the 4.12.0 investigation to the Android build; nothing here points at the shared release code.",
            "note": "A negative control. Ruling a combination out narrows the search, so it is reported rather than hidden.",
        },
    ],
    # Item 33 (app list position 36): the OS-version gradient. Android 11-12
    # run at 24% at-risk (10 of 42 cohorts) against 6% for 13-15 (4 of 63) -
    # a four-fold difference. This cohort is MID on OS 12 at P1.
    "APP-AND-12-MID-SA": [
        {
            "category": "os_version_correlation", "label": "Older OS majors carry the risk",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Android 11 and 12 fail four times as often as 13 through 15",
            "detail": (
                "24% of cohorts on Android 11-12 are at risk (10 of 42) against 6% on 13-15 (4 of 63). "
                "This cohort is on 12 and sits at P1 with ANR blocking. The old-OS population is where "
                "the 4.12.0 regression concentrates, so a rollback aimed at those majors covers most of "
                "the exposure for a fraction of the fleet."
            ),
            "recommended_action": "Target the 4.12.0 rollback at Android 11-12 first rather than rolling back everywhere.",
            "note": "Rates computed across all 105 Android cohorts; OS 16+ is excluded as too few cohorts to rate.",
        },
    ],
    # Item 34 (app list position 95): device class, and the sharpest version of
    # it - every OOM cohort in the fleet is LOWRAM Android, 3 of 3, and this
    # one is the worst at P1 / risk 82.2.
    "APP-AND-11-LOWRAM-VI": [
        {
            "category": "device_class_correlation", "label": "Confined to low-RAM devices",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Every out-of-memory cohort in the fleet is a low-RAM Android cohort",
            "detail": (
                "All three cohorts showing out-of-memory kills are LOWRAM Android; none is MID, HIGH or "
                "iOS. More broadly LOWRAM runs 23% at-risk against 5% for HIGH. This cohort is the worst "
                "of them at risk 82.2. A memory ceiling the app crosses only on constrained devices is "
                "the straightforward reading."
            ),
            "recommended_action": "Set an explicit memory budget for LOWRAM and fail the build that exceeds it, rather than tuning per release.",
            "note": "Measured across all 120 cohorts by device class.",
        },
    ],
    # Item 35 (app list position 82): BLE replication, the software mirror of
    # item 21. Three cohorts show Bluetooth degradation and each one is
    # attributed to a DIFFERENT station - QIS001, QIS008 and QIS015, one
    # apiece. A client-side BLE bug would hit all stations at once; three
    # separate single-station attributions is the opposite shape. QIS015 also
    # carries a curated charger scenario (item 11), so the two views meet.
    "APP-AND-12-MID-MO": [
        {
            "category": "pattern_replication", "label": "Station-specific, confirmed three times",
            "severity": "HIGH", "basis": "cross_asset_linkage", "contributes_uplift": True,
            "headline": "Three Bluetooth cohorts, three different stations - the cabinets are the variable, not the app",
            "detail": (
                "Bluetooth degradation appears in exactly three cohorts and each is attributed to a single, "
                "different station: QIS001, QIS008 and this one's QIS015. A regression in the app's BLE "
                "stack would degrade every station at once. Three independent single-station attributions "
                "say the radio hardware at those three sites is the variable."
            ),
            "recommended_action": "Audit the BLE modules at QIS001, QIS008 and QIS015 as one job; leave the app's BLE stack alone.",
            "note": "Each attribution is computed per cohort from swap-session linkage; the pattern is in the set of three.",
        },
    ],
    # Item 36 (app list position 114): the exposure floor from the spec's
    # SS19.3, which is the least obvious and most defensible thing the software
    # pipeline does. 698 sessions from about 45 installs over the window gives
    # exposure_confidence 0.0, so the cohort is NOT_SCORED - no health score,
    # no priority, no risk. Five cohorts are in this state.
    "APP-AND-11-HIGH-MO": [
        {
            "category": "below_exposure_floor", "label": "Not enough traffic to score",
            "severity": "LOW", "basis": "exposure_floor", "contributes_uplift": False,
            "headline": "Deliberately not scored - 698 sessions is too little to tell signal from noise",
            "detail": (
                "This cohort produced roughly 698 sessions from about 45 installs across the 91-day "
                "window. At that volume a single bad day moves a crash rate by more than a real "
                "regression would, so the pipeline returns NOT_SCORED rather than a number it cannot "
                "stand behind. Five of the 120 cohorts are in this state."
            ),
            "recommended_action": "Treat as no information, not as healthy. Merge it into a broader cohort if it needs watching.",
            "note": "An explicit refusal to score, not a missing value - see the exposure floor in the software spec.",
        },
    ],

    # =======================================================================
    # Page-1 scenarios (added 2026-11-05)
    #
    # Every asset below already sits inside the first 25 rows of its own list
    # in the DEFAULT order, so these scenarios are visible without paging and
    # without reordering anything. That was the explicit constraint: the lists
    # are left exactly as they were, and no priority moves - `contributes_uplift`
    # is consumed only by ai/engines/station_insights.py for the station
    # composite, so a curated insight on a battery, charger, vehicle or cohort
    # cannot change its priority. None of these is a station.
    #
    # Each claim was re-derived from the served data before it was written; the
    # denominators are in the text so a reader can check them. Two deliberate
    # refusals are recorded as findings in their own right: EV-2W-1016 is NOT
    # part of the firmware cohort (it is in the 2.1.0 minority) and
    # APP-AND-13-MID-SA documents why the brand split is not a brand signal.
    # =======================================================================

    # --- batteries: completes the BMS 2.2.1 cohort (BAT02049 carries the
    # headline finding; these are the other three packs, all on page 1) ---
    "BAT01972": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "On BMS 2.2.1 with charging control at the floor - and perfectly balanced cells",
            "detail": (
                "Four packs in the fleet run BMS 2.2.1 and all four are out of HEALTHY. This one "
                "scores 10.0 on charging/electrical - the floor - while its cell-balance dimension "
                "is a clean 100.0, so whatever 2.2.1 changed is not only a balancing problem. "
                "Charging efficiency fell from 95.3% to 70.0% and state of health from 95.0% to "
                "85.5% across the window. Only 15 of the 3,124 packs in the fleet sit at the "
                "charging floor, and three of those 15 are 2.2.1 packs."
            ),
            "recommended_action": "Revert this pack to 2.1.4 and re-measure charging efficiency before ordering a replacement.",
            "note": "This pack is out of warranty, so if 2.2.1 caused the fault the repair cost sits with the operator.",
        },
    ],
    "BAT02016": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Second 2.2.1 pack at the charging floor, this one with cells drifting too",
            "detail": (
                "Cell voltage imbalance widened from 0.054V to 0.182V and charging efficiency fell "
                "from 96.2% to 69.7%, leaving charging/electrical at the 10.0 floor and cell balance "
                "at 13.6. Capacity (93.2) and thermal (90.3) are both healthy, so this is neither an "
                "aged nor an overheating pack. Three of the four packs on BMS 2.2.1 now sit at the "
                "charging floor, against 15 of 3,124 across the whole fleet."
            ),
            "recommended_action": "Revert to 2.1.4 and recheck imbalance after one full charge cycle.",
            "note": "Out of warranty. Same build as BAT02049, BAT01972 and BAT02153 - treat the four as one cohort.",
        },
    ],
    "BAT02153": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Perfect capacity score, charging control at the floor - age is not the explanation",
            "detail": (
                "The capacity dimension is a full 100.0 on this pack, yet charging/electrical is at "
                "the 10.0 floor and cell balance at 10.3. Imbalance went from 0.049V to 0.165V and "
                "charging efficiency from 95.8% to 66.4% - the steepest fall of the four BMS 2.2.1 "
                "packs. A pack with no measurable capacity loss but collapsed charging behaviour "
                "points at control firmware rather than cell wear."
            ),
            "recommended_action": "Revert to 2.1.4. With capacity untouched this is the cleanest of the four for a before/after comparison.",
            "note": "Out of warranty. Capacity at 100.0 is what rules out the ageing explanation here.",
        },
    ],

    # --- chargers: QIS018 site cluster members + a second site showing it ---
    "QIS018-CHG05": [
        {
            "category": "site_cluster", "label": "Site-level cluster",
            "severity": "MODERATE", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "One of 15 chargers at QIS018 with the same fault - not a unit-level repair",
            "detail": (
                "All 15 chargers at QIS018 report conversion-efficiency loss, against a fleet rate "
                "of 30% for CRITICAL/AT_RISK chargers (114 of 384 scored units). This unit's "
                "efficiency dimension is at the 10.0 floor and power delivery is down to 44.9, but "
                "its supply score is 90.5 and it runs 1.4.2 like 13 of its neighbours. Fifteen "
                "simultaneous independent module failures is not a plausible reading of that."
            ),
            "recommended_action": "Fold this unit into the single QIS018 site investigation instead of raising a per-unit work order.",
            "note": "Context only - the escalating finding for this site is on QIS018-CHG14.",
        },
    ],
    "QIS018-CHG10": [
        {
            "category": "firmware_unknown", "label": "Firmware not implicated",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "The only charger at QIS018 on firmware 1.5.0 - and the site fault still applies to it",
            "detail": (
                "Fourteen of the 15 chargers at QIS018 run 1.4.2; this is the single 1.5.0 unit, and "
                "it shows the same conversion-efficiency loss as the other 14, with its efficiency "
                "dimension at the 10.0 floor. That separates the QIS018 site problem from the 1.5.0 "
                "regression seen elsewhere in the fleet: the fault does not need 1.5.0 to appear. "
                "Its thermal score of 17.6 is the worst at the station, while power delivery (97.9) "
                "and supply (99.4) are near perfect."
            ),
            "recommended_action": "Check this cabinet's ventilation specifically - its thermal score is the site's worst by a wide margin - but do not attribute the efficiency loss to 1.5.0.",
            "note": "One unit against fourteen is a useful contrast, not a controlled firmware test.",
        },
    ],
    "QIS018-CHG02": [
        {
            "category": "early_intervention", "label": "Catch it early",
            "severity": "LOW", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "One of only four chargers at QIS018 still above the efficiency floor",
            "detail": (
                "Eleven of the 15 chargers at this station have bottomed out at the 10.0 efficiency "
                "floor. Four are still above it - CHG04 at 23.6, this unit at 21.5, CHG15 at 20.4 "
                "and CHG13 at 11.5 - and all 15 carry the same conversion-efficiency loss, so this "
                "unit is on the same trajectory and simply earlier along it. Supply is 99.0 and "
                "power delivery 79.1, both still healthy."
            ),
            "recommended_action": "Use the four units still above the floor as the before/after measurement when the site fix lands - they have the most headroom left to protect.",
            "note": "\"Still above the floor\" is relative to a station where all 15 units are already AT_RISK or worse.",
        },
    ],
    "QIS017-CHG13": [
        {
            "category": "pattern_replication", "label": "Pattern repeats at another site",
            "severity": "MODERATE", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "A second station showing the QIS018 pattern - 14 of 15 units, same failure mode",
            "detail": (
                "QIS017 has 14 of its 15 chargers on conversion-efficiency loss (the fifteenth is a "
                "connectivity fault), the same near-uniform signature as QIS018. On this unit the "
                "efficiency dimension is at the 10.0 floor, charging efficiency fell from 95.8% to "
                "76.7%, output-current variability rose from 4.8A to 13.9A and fault events from 0 "
                "to 3. Two independent sites with the same dominant mode raises a shared vendor "
                "batch or regional supply condition rather than two local faults."
            ),
            "recommended_action": "Compare the QIS017 and QIS018 cabinet batches and incoming supply before treating them as separate investigations.",
            "note": "Two sites is a pattern worth testing, not evidence of a common cause.",
        },
    ],

    # --- vehicles: the 2.2.0 battery-thermal cohort across three cities,
    # plus two deliberate counter-examples ---
    "EV-2W-1000": [
        {
            "category": "release_regression", "label": "Post-release regression",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "Battery-thermal flags cluster on firmware 2.2.0 - 55% of that build against 2% of 2.1.0",
            "detail": (
                "Twenty-two of the 40 vehicles on firmware 2.2.0 carry a battery-thermal finding "
                "(55%), against 3 of the 155 on 2.1.0 (2%). This vehicle is on 2.2.0: battery "
                "dimension 35.0, pack temperature up from 33.9C to 37.9C and energy consumption up "
                "from 34.4 to 44.3 Wh/km across the window."
            ),
            "recommended_action": "Treat 2.2.0 as the first hypothesis and compare its thermal-management calibration against 2.1.0 before scheduling 22 separate inspections.",
            "note": "The platform's own confidence on this vehicle is 0.37 (LOW band) - the cohort signal is stronger here than the per-vehicle one.",
        },
    ],
    "EV-2W-1010": [
        {
            "category": "pattern_replication", "label": "Pattern repeats elsewhere",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "Same 2.2.0 thermal signature, 2,000 km away in Chandigarh",
            "detail": (
                "Battery dimension 37.0, pack temperature from 33.3C to 37.3C, energy consumption "
                "from 36.1 to 45.7 Wh/km - within a point or two of EV-2W-1000 in Bengaluru, on the "
                "same 2.2.0 build. Two vehicles in different climate zones drifting by the same "
                "magnitude argues against ambient temperature and for the firmware they share."
            ),
            "recommended_action": "Include both in the same 2.2.0 calibration review; do not write this up as a local climate case.",
            "note": "One of the 22 affected 2.2.0 vehicles - see EV-2W-1000 for the cohort rate.",
        },
    ],
    "EV-2W-1020": [
        {
            "category": "pattern_replication", "label": "Pattern repeats elsewhere",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "Third city, third 2.2.0 vehicle, same drift - the build is the common factor",
            "detail": (
                "In Nashik: battery dimension 38.3, pack temperature from 36.3C to 40.0C, energy "
                "consumption from 33.8 to 41.2 Wh/km. With Bengaluru (EV-2W-1000) and Chandigarh "
                "(EV-2W-1010), three of the 22 affected 2.2.0 vehicles sit in three different "
                "climate zones with the same signature."
            ),
            "recommended_action": "Stop treating these as regional and review the 2.2.0 thermal calibration once for all 22.",
            "note": "Three cities is enough to drop the climate explanation, not enough to confirm the mechanism.",
        },
    ],
    "EV-2W-1016": [
        {
            "category": "release_not_implicated", "label": "Firmware not implicated",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "Motor running 29C hotter - and firmware is not the explanation here",
            "detail": (
                "The motor dimension is at the 10.0 floor: motor temperature rose from 65.1C to "
                "94.2C, motor current from 18.4A to 29.8A, error events from 0 to 3, and measured "
                "performance fell from 31.4 to 19.2 km/h. It would be tempting to attach this to "
                "the 2.2.0 story, but this vehicle runs 2.1.0, where only 3 of 155 vehicles show a "
                "motor-thermal finding (2%) against 13 of 40 on 2.2.0 (32%). It sits in the 2.1.0 "
                "minority, which reads as a genuine unit-level mechanical fault."
            ),
            "recommended_action": "Inspect this motor and its cooling path directly - do not fold it into the firmware cohort.",
            "note": "Deliberately a counter-example: the same symptom class can be a fleet pattern on one build and an individual fault on another.",
        },
    ],
    "EV-2W-1011": [
        {
            "category": "early_intervention", "label": "Look past the obvious part",
            "severity": "LOW", "basis": "dimension_isolation", "contributes_uplift": False,
            "headline": "Range down 20% while the pack itself scores healthy - look past the battery",
            "detail": (
                "Range estimate fell from 97.4 km to 77.6 km and consumption rose from 34.0 to 44.3 "
                "Wh/km, but the battery dimension is 85.8 and the motor 93.2 - both healthy. The "
                "energy-efficiency dimension carries the entire loss at 26.7. A range complaint on "
                "this vehicle will be reported as a battery problem and is not one."
            ),
            "recommended_action": "Check tyre pressure, brake drag and load before any pack diagnostic.",
            "note": "Classified WATCH rather than AT_RISK - this is an efficiency trend, not a predicted failure.",
        },
    ],

    # --- software cohorts: the 4.11.0 baseline and three negative controls
    # that bound what 4.12.0 actually explains ---
    "APP-IOS-18-HIGH-AP": [
        {
            "category": "release_not_implicated", "label": "Clean baseline",
            "severity": "LOW", "basis": "release_comparison", "contributes_uplift": False,
            "headline": "The pre-4.12.0 baseline: 54 cohorts on 4.11.0, not one with ANR or OOM",
            "detail": (
                "This cohort runs 4.11.0 at health 98.5 across 46,766 sessions from 3,049 installs, "
                "at full exposure confidence. Fleet-wide, all 54 cohorts still on 4.11.0 are free of "
                "ANR and OOM findings, while 4.12.0 carries all seven of them. That contrast is what "
                "makes the release the suspect rather than a general drift in the device population."
            ),
            "recommended_action": "Keep this cohort as the comparison baseline for any 4.12.0 rollback decision.",
            "note": "A measured control, not a dormant problem - exposure confidence is 1.0, so the absence of findings means something.",
        },
    ],
    "APP-AND-14-MID-XI": [
        {
            "category": "release_not_implicated", "label": "On the release, unaffected",
            "severity": "LOW", "basis": "release_comparison", "contributes_uplift": False,
            "headline": "On the suspect 4.12.0 release and healthy - the release alone is not the trigger",
            "detail": (
                "4.12.0 carries all seven ANR/OOM cohorts in the fleet, but it has 66 cohorts in "
                "total, and this is one of the 59 with no finding at all - health 96.7 over 23,927 "
                "sessions. Among MID device classes on 4.12.0, 3 of 30 are affected. So in this "
                "dataset 4.12.0 is necessary for the regression but not sufficient: something about "
                "the specific cohort has to combine with it."
            ),
            "recommended_action": "Use this cohort to bound the blast radius before committing to a full rollback - most of 4.12.0 is unaffected.",
            "note": "Necessary-but-not-sufficient is the claim; naming the missing factor would need a controlled comparison this data cannot give.",
        },
    ],
    "APP-AND-14-LOWRAM-XI": [
        {
            "category": "device_class_correlation", "label": "Low RAM is not deterministic",
            "severity": "LOW", "basis": "device_class_comparison", "contributes_uplift": False,
            "headline": "Low-RAM and on 4.12.0, yet untouched - the pairing is not deterministic",
            "detail": (
                "Low-RAM cohorts carry every OOM finding in the fleet (3 of 3) and 4 of the 19 "
                "LOWRAM cohorts on 4.12.0 are affected. This cohort is both LOWRAM and on 4.12.0, "
                "and is healthy at 95.5 across 16,731 sessions - as is the other Xiaomi LOWRAM "
                "cohort on that release. Low RAM raises the odds; it does not decide the outcome."
            ),
            "recommended_action": "Treat low RAM as a risk multiplier rather than a predictor - 15 of the 19 low-RAM cohorts on this release are fine.",
            "note": "Nineteen cohorts is a small base; the split is suggestive, not conclusive.",
        },
    ],
    "APP-AND-13-MID-SA": [
        {
            "category": "manufacturer_not_implicated", "label": "Brand is not the signal",
            "severity": "LOW", "basis": "manufacturer_comparison", "contributes_uplift": False,
            "headline": "Samsung carries 4 of the 7 affected cohorts - and this Samsung cohort is healthy",
            "detail": (
                "By brand, ANR/OOM findings land 4 of 16 on Samsung, 2 of 15 on Motorola, 1 of 16 on "
                "vivo, and zero across Xiaomi, OPPO, realme, Apple and the OTHER bucket. That looks "
                "like a brand signal until the release is held constant: every affected cohort in "
                "the fleet is on 4.12.0, and none of the 54 cohorts on 4.11.0 is affected - "
                "including this Samsung MID cohort at health 97.6 over 14,172 sessions. Brand does "
                "not separate the affected from the unaffected. The release does."
            ),
            "recommended_action": "Do not route this as a Samsung-specific defect - segment by release first.",
            "note": "Brand bases are 11-17 cohorts each, far too small to read a 4-versus-0 split as a device-maker effect on its own.",
        },
    ],

    # --- batteries: the rest of the risk-ranked first page (2026-11-05) ---
    # The UI pages the RISK-SORTED list 15 rows at a time, not the id-ordered
    # list - so "page 1" is get_battery_risk_list()[:15], and the entries below
    # fill the nine of those fifteen that carried no card. Each one is a
    # different argument; see scripts/verify_page1_scenarios.py, which asserts
    # that every asset in the top 15 has a card and that no two share a
    # headline, rather than naming ids that the next regeneration would move.
    "BAT01720": [
        {
            "category": "single_dimension_risk", "label": "One dimension, high priority",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": True,
            "headline": "P1 on a pack that still scores 80.6 - the risk is one dimension, not general decline",
            "detail": (
                "Condition reads Watch and health is 80.6, the highest of the three P1 packs on this "
                "page, which looks like a contradiction until the dimensions are read separately: "
                "thermal 96.2, cell balance 96.0, capacity 82.9 and operational a full 100.0, with "
                "charging/electrical alone at 29.0. Charging efficiency fell from 96.4% to 77.4% and "
                "that single signal is the whole finding. The anomaly score is 100.0 and the "
                "prediction window 48 hours, which is what carries it to P1 - a composite health "
                "number averages this away, and the priority does not."
            ),
            "recommended_action": "Raise a warranty claim rather than a repair - the pack is in warranty for another 35 months and only the charging path is implicated.",
            "note": "Manufactured 2024-10-17 on a 60-month warranty, so ~24 months old. Swaps exclusively at QIS015 (22 of 22).",
        },
    ],
    "BAT02140": [
        {
            "category": "warranty_economics", "label": "Same fault, different commercial call",
            "severity": "MODERATE", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Near-identical to BAT01720, but out of warranty - same repair, different payer",
            "detail": (
                "The signature matches BAT01720 almost line for line: charging/electrical 25.2 against "
                "its 29.0, charging efficiency down 19.9 points against its 19.0, and every other "
                "dimension intact (thermal 100.0, cell balance 97.8, capacity 87.6, operational "
                "100.0). The difference is commercial, not technical. BAT01720 has 35 months of "
                "warranty left; this pack's 24-month cover expired, so the same intervention is "
                "billable here and free there. Eight of the fifteen packs on this page are still in "
                "warranty and six are not."
            ),
            "recommended_action": "Group this with BAT01720 for one diagnostic visit, but budget it as a paid repair and check the economics against replacement.",
            "note": "Swaps exclusively at QIS018 (23 of 23), the site whose 15 chargers all show conversion-efficiency loss - worth ruling the chargers out first.",
        },
    ],
    "BAT02118": [
        {
            "category": "multi_signal_escalation", "label": "Several signals moving together",
            "severity": "HIGH", "basis": "signal_breadth", "contributes_uplift": True,
            "headline": "Five signals moving at once, yet capacity is untouched at 100.0 - this is not an aged pack",
            "detail": (
                "The broadest signal set on this page: temperature up from 31.0C to 47.9C, charging "
                "efficiency down from 96.4% to 71.6%, current variability up from 3.8A to 7.2A, and "
                "both the temperature and current-instability trends rising. Thermal has fallen to "
                "14.3. What rules out ordinary ageing is the pair that did not move - capacity sits "
                "at a full 100.0 and cell balance at 99.4. A pack wearing out loses capacity first; "
                "this one has lost none."
            ),
            "recommended_action": "Inspect cooling and the thermal interface rather than scheduling a capacity test - the capacity dimension is already telling you it will pass.",
            "note": "Out of warranty (24-month cover, manufactured 2023-08-23). Swaps exclusively at QIS018 (30 of 30).",
        },
    ],
    "BAT01935": [
        {
            "category": "bms_fault_onset", "label": "BMS fault events have begun",
            "severity": "HIGH", "basis": "discrete_fault_events", "contributes_uplift": True,
            "headline": "BMS fault events went from 0 to 2 - discrete failures now, not drift",
            "detail": (
                "Everything else on this page is a trend line. This pack has logged actual BMS fault "
                "events, 0 to 2 across the window, alongside charging/electrical at 11.4 - close to "
                "the 10.0 floor that only 15 of the fleet's 3,124 packs reach. Temperature rose from "
                "31.5C to 44.0C, charging efficiency fell from 96.2% to 72.5%, and operational has "
                "started to follow at 75.8. Capacity is still 100.0, so the cells are sound and the "
                "management electronics are not."
            ),
            "recommended_action": "Pull the BMS event log before the pack is cycled again - discrete faults are diagnosable in a way that a trend is not.",
            "note": "In warranty (60-month cover). Swaps exclusively at QIS017 (22 of 22).",
        },
    ],
    "BAT01974": [
        {
            "category": "paired_onset", "label": "Second pack at this station with BMS faults",
            "severity": "HIGH", "basis": "site_correlation", "contributes_uplift": True,
            "headline": "One of only two packs on this page logging BMS faults - and both run at QIS017",
            "detail": (
                "This pack and BAT01935 are the only two of the fifteen on this page with BMS fault "
                "events, 0 to 3 here and 0 to 2 there, and both swap exclusively at QIS017 (25 of 25 "
                "and 22 of 22). Operational has fallen to 62.1, the lowest on the page, and current "
                "variability nearly quadrupled from 4.0A to 14.9A. QIS017 is already known for a "
                "charger problem - 14 of its 15 units show conversion-efficiency loss - so the open "
                "question is whether the site is inducing these faults or merely hosting them."
            ),
            "recommended_action": "Check whether both packs share specific QIS017 cabinets before treating either as a pack-level BMS defect.",
            "note": "Two packs is a pairing worth testing, not a site-level conclusion. In warranty (36-month cover).",
        },
    ],
    "BAT01582": [
        {
            "category": "early_drift", "label": "Caught before the cells go",
            "severity": "LOW", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Charging already near the floor at 13.0 while the cells have only just started to drift",
            "detail": (
                "Only two signals so far - charging efficiency 96.0% to 76.2% and current variability "
                "2.4A to 13.2A - and the pack still reads Watch at health 76.7 with thermal 89.8, "
                "capacity 100.0 and operational 100.0. The reason to act now is the order of the two "
                "numbers that have moved: charging/electrical is down to 13.0, while cell balance is "
                "at 83.4, well clear of the 25 packs in the fleet below 50. BAT02016 and BAT02122 on "
                "this same page show where that ends - cell balance 13.6 and 19.3."
            ),
            "recommended_action": "Service the charging path now, while the cells are still recoverable - this is the cheapest intervention on the page.",
            "note": "In warranty (60-month cover). Swaps exclusively at QIS014 (38 of 38), a site with no known charger fault.",
        },
    ],
    "BAT02076": [
        {
            "category": "service_impact", "label": "The rider feels this one",
            "severity": "HIGH", "basis": "service_outcome", "contributes_uplift": True,
            "headline": "Thermal at the absolute floor, and swap success has fallen from 97% to 67%",
            "detail": (
                "Thermal is at 10.0, the floor, which only 8 of the fleet's 3,124 packs reach, and "
                "temperature peaked at 49.7C - the highest on this page. Unlike the rest of the page, "
                "the consequence is already visible to riders: swap success dropped from 97% to 67%, "
                "so roughly one swap in three now fails. Capacity is still 100.0 and cell balance "
                "98.5, so the pack itself is sound; the heat is what is failing the swap handshake."
            ),
            "recommended_action": "Pull this pack from rotation ahead of the others on this page - it is the only one degrading the service rather than just itself.",
            "note": "One of two packs on this page showing swap-success decline; BAT02135 is the other. In warranty (60-month cover).",
        },
    ],
    "BAT02111": [
        {
            "category": "charger_side_suspected", "label": "Check the chargers before the pack",
            "severity": "MODERATE", "basis": "cross_asset_linkage", "contributes_uplift": False,
            "headline": "Efficiency nearly halved, 95.4% to 48.9%, with cells, capacity and operation all perfect",
            "detail": (
                "A 46.5-point efficiency collapse, second only to BAT02090's 48.0 on this page - and "
                "BAT02090's card attributes its loss to the chargers it uses, not to the pack. The "
                "same question applies here, and harder: cell balance 100.0, capacity 100.0 and "
                "operational 100.0 are all perfect, with only thermal at 50.5 and charging at 24.1. "
                "This pack swaps exclusively at QIS018 (31 of 31), where all 15 chargers show "
                "conversion-efficiency loss. A pack with three perfect dimensions losing half its "
                "charging efficiency at a site with a known supply fault is the charger's case to answer."
            ),
            "recommended_action": "Re-measure this pack on a charger outside QIS018 before authorising any work on it.",
            "note": "Out of warranty (24-month cover), so misattributing this one to the pack has a direct cost.",
        },
    ],
    "BAT02006": [
        {
            "category": "watch_not_act", "label": "On the list, not yet worth a van",
            "severity": "LOW", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "The oldest pack on the page and the mildest fault - monitor, do not dispatch",
            "detail": (
                "Manufactured 2023-01-07, the oldest of the fifteen, and still the least degraded: "
                "health 82.2, charging/electrical 39.3 - the highest of the nine packs added here - "
                "thermal 84.1, cell balance 97.0, capacity 100.0 and operational 92.5. Two signals, "
                "charging efficiency 96.4% to 76.2% and current variability 5.7A to 15.4A, both "
                "consistent with age on a pack approaching four years. It earns its place on the "
                "page at risk 52.0 and nothing more."
            ),
            "recommended_action": "Leave it in service and re-score next cycle; spend the visit on BAT02076 or BAT01935 instead.",
            "note": "Out of warranty (24-month cover). Swaps exclusively at QIS017 (27 of 27).",
        },
    ],

    # --- chargers: the rest of the risk-ranked first page (2026-11-05) ---
    # QIS026 is the useful one here: 13 of its 15 units are on 1.4.2 and none is
    # AT_RISK, while both of its 1.5.0 units are - same site, same supply, same
    # environment, so the build is the only variable. QIS022 is written up as
    # the counter-example, because there the mapping reverses.
    "QIS018-CHG06": [
        {
            "category": "fault_progression", "label": "The site fault, further along here",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Second-highest risk at QIS018, and the only unit where the fault has spread past efficiency",
            "detail": (
                "Every one of the 15 chargers at QIS018 carries the same conversion-efficiency loss, "
                "and this unit's efficiency dimension is at the 10.0 floor along with them. What "
                "separates it is what else has moved: reliability down to 46.8, thermal to 41.6, "
                "fault events from 0 to 4, and seven concurrent signals including rising temperature, "
                "declining output power and rising fault frequency. Risk 81.0 puts it second at the "
                "site behind QIS018-CHG14, and it is one of only three P1 chargers on this page."
            ),
            "recommended_action": "Service this unit ahead of the rest of the QIS018 batch - the site-wide supply fix will not address the reliability and thermal loss already on it.",
            "note": "On 1.4.2, the site's majority build, so firmware does not explain the extra degradation here.",
        },
    ],
    "QIS017-CHG11": [
        {
            "category": "site_exception", "label": "The one unit that breaks its site's pattern",
            "severity": "HIGH", "basis": "site_correlation", "contributes_uplift": False,
            "headline": "The only QIS017 unit not on efficiency loss - and the only one on firmware 1.5.0",
            "detail": (
                "QIS017 runs 14 of its 15 chargers on conversion-efficiency loss. This is the "
                "fifteenth, and its dominant mode is fault/connectivity instead: reliability at the "
                "10.0 floor, connectivity down from 98% to 57%, fault events 0 to 5, nine concurrent "
                "signals. It is also the site's single unit on firmware 1.5.0 against fourteen on "
                "1.4.2. The exception in the fault mode and the exception in the build are the same "
                "unit, which is worth more than either fact alone."
            ),
            "recommended_action": "Do not fold this into the QIS017 efficiency investigation - it is a different failure, and the build is the first thing to check.",
            "note": "Reliability at the floor is rare: 10 of the fleet's 384 scored chargers.",
        },
    ],
    "QIS026-CHG11": [
        {
            "category": "controlled_comparison", "label": "Same site, same supply, only the build differs",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "QIS026 runs 13 chargers on 1.4.2 with none at risk, and 2 on 1.5.0 with both at risk",
            "detail": (
                "This is the cleanest firmware comparison in the fleet because the site holds "
                "everything else constant. Thirteen of QIS026's fifteen chargers run 1.4.2 and not "
                "one of them is AT_RISK - ten are HEALTHY and three are WATCH. The two that run "
                "1.5.0 are this unit and QIS026-CHG15, and both are AT_RISK with the same "
                "fault/connectivity mode. Same cabinets, same incoming supply, same ambient "
                "conditions, same duty - the build is the only variable left."
            ),
            "recommended_action": "Roll QIS026's two 1.5.0 units back to 1.4.2 and re-score them; this site will give a cleaner answer on the build than any fleet-wide average.",
            "note": "Reliability 10.0, connectivity 98% to 64%, fault events 0 to 5. Thirteen-versus-two is a small base, which is why it is proposed as a test rather than a conclusion.",
        },
    ],
    "QIS026-CHG15": [
        {
            "category": "score_saturation", "label": "The floor hides how far it actually fell",
            "severity": "MODERATE", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Efficiency scores at the floor, but efficiency only fell 5.3 points - the real fault is connectivity",
            "detail": (
                "The efficiency dimension reads 10.0, the same floor as QIS018-CHG06 - yet the "
                "underlying measurement barely moved, 96.2% to 90.9%, against a 19.3-point fall on "
                "that unit. The dimension saturates, so two very different units land on the same "
                "number. Read the signals instead and the actual fault is elsewhere: reliability at "
                "10.0, connectivity down from 99% to 63%, fault events 0 to 5, output power "
                "declining. Ninety-five of the fleet's 384 scored chargers sit at the efficiency "
                "floor, so that score on its own does not rank anything."
            ),
            "recommended_action": "Triage this unit on its connectivity and fault history, not its efficiency score - an efficiency-led repair would target the dimension that moved least.",
            "note": "The second of QIS026's two 1.5.0 units; see QIS026-CHG11 for the site comparison.",
        },
    ],
    "QIS022-CHG03": [
        {
            "category": "counter_example", "label": "Where the firmware story breaks down",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "Most fault events on the page at 8 - but here 1.5.0 does not predict the fault mode",
            "detail": (
                "Fault events went from 0 to 8, the highest of the fifteen units on this page, with "
                "connectivity down from 99% to 61% and reliability at the 10.0 floor. The reason to "
                "read this one carefully is that QIS022 reverses the pattern QIS026 shows so "
                "cleanly. Its three connectivity units are this one on 1.5.0 plus CHG04 and CHG05 on "
                "1.4.2, while its other two 1.5.0 units, CHG10 and CHG15, carry efficiency loss "
                "instead. At this site the build does not sort the units by failure mode."
            ),
            "recommended_action": "Investigate QIS022 on its own terms - site conditions, not the build, are the better first hypothesis here.",
            "note": "Recorded deliberately as the exception to the 1.5.0 correlation; a pattern with no exceptions in a synthetic fleet would be the thing to distrust.",
        },
    ],
    "QIS014-CHG07": [
        {
            "category": "thermal_outlier", "label": "The only overheating unit at its site",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "One of just 2 chargers in the fleet with thermal at the floor, and the only one at QIS014",
            "detail": (
                "Thermal is at 10.0. Only 2 of the fleet's 384 scored chargers reach that floor, so "
                "this is close to a unique condition rather than a common degradation. Temperature "
                "rose from 41.6C to 47.8C and charging efficiency from 95.9% to 76.2%. Its site "
                "makes it stand out further: 14 of QIS014's 15 chargers carry conversion-efficiency "
                "loss and this is the one unit whose dominant mode is thermal - and, as at QIS017, "
                "it is also the site's single unit on firmware 1.5.0."
            ),
            "recommended_action": "Check airflow and the cooling path on this unit specifically; the site-wide efficiency work will not touch it.",
            "note": "CRITICAL at health 49.9. Two of the 43 chargers on 1.5.0 show a thermal dominant mode and this is one of them.",
        },
    ],

    # --- vehicles: the rest of the risk-ranked first page (2026-11-05) ---
    # The 2.2.3 cohort is all 5 of 5 at P1 and all five sit on page 1, which is
    # the strongest release signal in the fleet - and they fail in three
    # different modes, which is why EV-2W-1144 is written as a challenge to it
    # rather than more supporting evidence. Three counter-examples on 2.1.0
    # (1192, 1099, 1182) keep the build story from being the only one on offer.
    "EV-2W-1110": [
        {
            "category": "low_confidence_high_risk", "label": "Top of the list, bottom of the confidence range",
            "severity": "HIGH", "basis": "model_confidence", "contributes_uplift": True,
            "headline": "Highest risk on the page at 84.1, and the least confident finding at 0.31",
            "detail": (
                "Four dimensions are down at once - battery 45.7, motor 41.0, operational 44.2 and "
                "energy efficiency at the 10.0 floor - with consumption up from 37.3 to 66.8 Wh/km, "
                "a 79% rise and the largest on this page, and range down from 90.8 km to 58.4 km. "
                "Breadth is exactly why the confidence is 0.31, the lowest of the fifteen: nothing "
                "dominates, so the model cannot name a mechanism. High risk and low confidence "
                "together mean inspect, not diagnose."
            ),
            "recommended_action": "Send this one for a physical inspection rather than a targeted repair - the data says something is badly wrong and declines to say what.",
            "note": "On 2.2.0. A composite that falls on four axes at once is usually a vehicle-level fault rather than a component one.",
        },
    ],
    "EV-2W-1075": [
        {
            "category": "mode_not_build_specific", "label": "Same failure, different build",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "Connectivity down to 26% and offline 67% of the time - but this one is on 2.2.0",
            "detail": (
                "Connectivity fell from 98% to 26% and offline periods rose from 1% to 67%, which is "
                "the same magnitude as EV-2W-1112 on 2.2.3 (99% to 12%, 0% to 66%). This vehicle is "
                "on 2.2.0. Taken with EV-2W-1015, also on 2.2.0 and also at the connectivity floor, "
                "the picture is that severe telematics loss is not confined to the newest build. "
                "Battery 52.6 and motor 51.2 have both fallen here too, which EV-2W-1112's have not."
            ),
            "recommended_action": "Treat telematics loss as its own investigation spanning builds, rather than folding it into the 2.2.3 review.",
            "note": "Recorded as a counterweight to the 2.2.3 connectivity pair - the same symptom on an older build weakens the build-specific reading.",
        },
    ],
    "EV-2W-1100": [
        {
            "category": "label_vs_evidence", "label": "The label and the data disagree",
            "severity": "MODERATE", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Flagged as connectivity, but connectivity barely moved and the motor is at 30.2",
            "detail": (
                "The dominant-issue label reads telematics/connectivity degradation, yet connectivity "
                "only fell from 99% to 83% - sixteen points, the mildest connectivity movement on "
                "this page. The dimension that actually collapsed is the motor at 30.2, the worst on "
                "the page, with motor temperature up from 61.0C to 70.6C, alongside battery 45.6. "
                "The label is produced by a weighted argmax across dimensions, so a moderate score "
                "on a heavily-weighted axis can outrank a severe one elsewhere."
            ),
            "recommended_action": "Dispatch this as a motor inspection, not a telematics job - the label would send the wrong technician.",
            "note": "Confidence 0.38, the second-lowest on the page, which is consistent with a label the dimensions do not support.",
        },
    ],
    "EV-2W-1192": [
        {
            "category": "fleet_worst", "label": "Worst in the fleet on this measure",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "Range halved, 80.2 km to 35.2 km - the largest loss of any vehicle in the fleet",
            "detail": (
                "A 56.1% range loss, the worst of the 8 vehicles in the fleet of 200 showing a "
                "range-loss signal at all, with consumption up from 41.4 to 72.4 Wh/km. Battery 87.0 "
                "and motor 94.4 are both healthy and energy efficiency alone is at the 10.0 floor, so "
                "this is not a worn pack. It also runs 2.1.0, the oldest build - as do three of the "
                "six worst range losses. Whatever is draining these vehicles is not the new release."
            ),
            "recommended_action": "Strip this one down as the worst instance - a mechanism found here should explain the other seven.",
            "note": "Priority P1 at risk 81.0 while classification is only WATCH, because the loss is concentrated in a single dimension.",
        },
    ],
    "EV-2W-1099": [
        {
            "category": "sole_instance", "label": "The only one of its kind in the fleet",
            "severity": "HIGH", "basis": "fleet_correlation", "contributes_uplift": True,
            "headline": "The fleet's only vehicle with its battery dimension at the floor - 1 of 200",
            "detail": (
                "Battery sits at 10.0, and no other vehicle in the 200-vehicle fleet reaches that "
                "floor. Battery temperature rose from 35.2C to 50.7C, the highest reading on this "
                "page, variance from 1.7C to 5.1C, charging duration from 8,549s to 12,163s, with 4 "
                "error events. Motor 92.8, vehicle performance 100.0 and connectivity 100.0 are all "
                "intact, so the fault is confined to the pack. It runs 2.1.0, which puts the fleet's "
                "single worst battery outside the 2.2.3 cohort entirely."
            ),
            "recommended_action": "Remove the pack from this vehicle for teardown - a unique failure is worth more diagnostically than another cohort member.",
            "note": "P3 at risk 55.9 despite the floor score, because only one dimension is affected and the vehicle is still operable.",
        },
    ],
    "EV-2W-1182": [
        {
            "category": "age_related_range", "label": "Range loss is not a new-build problem",
            "severity": "MODERATE", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "Fourth-worst range loss in the fleet, and one of four among those on the oldest build",
            "detail": (
                "Range fell from 90.7 km to 58.1 km, a 35.9% loss, with consumption up from 36.7 to "
                "57.7 Wh/km and only two signals in total - battery 83.0, motor 96.2 and connectivity "
                "99.6 are all intact, with energy efficiency alone at the 10.0 floor. The pattern "
                "across the six worst range losses is the useful part: four run 2.1.0, one runs "
                "2.2.0 and one runs 2.2.3, roughly what the fleet's own build mix would predict. "
                "Range loss does not sort by release."
            ),
            "recommended_action": "Pool all eight range-loss vehicles into one efficiency investigation rather than splitting them across the build reviews.",
            "note": "The mildest signal set on this page - two signals, no thermal, no error escalation.",
        },
    ],
    "EV-2W-1180": [
        {
            "category": "broad_but_shallow", "label": "Six signals, none of them severe",
            "severity": "LOW", "basis": "signal_breadth", "contributes_uplift": False,
            "headline": "Degrading on six fronts at once, and still the most operable vehicle on the page",
            "detail": (
                "Six signals are moving - battery temperature 34.2C to 43.8C, variance 1.7C to 2.9C, "
                "charging duration 8,397s to 9,912s, consumption 34.1 to 43.0 Wh/km, motor "
                "temperature 60.4C to 69.0C and one error event - yet not one of them is extreme. "
                "Operational stands at 79.1, the highest of the at-risk vehicles here, with vehicle "
                "performance 97.8 and connectivity 96.1. Compare EV-2W-1038, where a single axis "
                "collapsed to 13.5: breadth and depth are different problems."
            ),
            "recommended_action": "Keep this one in service and re-score next cycle; it is the clearest candidate on the page for watching rather than acting.",
            "note": "On 2.2.0. P3 at risk 53.4 - it earns its place on the page on breadth alone.",
        },
    ],
    "EV-2W-1027": [
        {
            "category": "cohort_completeness", "label": "Every vehicle on this build is P1",
            "severity": "HIGH", "basis": "firmware_correlation", "contributes_uplift": True,
            "headline": "All 5 vehicles on firmware 2.2.3 are P1 - and all 5 are on this page",
            "detail": (
                "The fleet runs 155 vehicles on 2.1.0, 40 on 2.2.0 and 5 on 2.2.3. Every one of the "
                "five on 2.2.3 is P1, and all five appear in the top fifteen by risk: this vehicle, "
                "EV-2W-1038, EV-2W-1112, EV-2W-1144 and EV-2W-1158. No other build comes close to a "
                "100% rate. On this vehicle connectivity fell from 98% to 41% with offline periods "
                "from 0% to 39%, putting it at the connectivity floor alongside EV-2W-1112 - two of "
                "only three vehicles in the fleet to reach it."
            ),
            "recommended_action": "Freeze the 2.2.3 rollout now; five for five is enough to stop shipping it, even before the mechanism is known.",
            "note": "Five vehicles is a small base - decisive for halting a rollout, not for a root cause. See EV-2W-1144 for why the mechanism is still open.",
        },
    ],
    "EV-2W-1038": [
        {
            "category": "charging_duration", "label": "It still charges, but it takes half as long again",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": True,
            "headline": "Charging time up 51%, from 8,665s to 13,103s - the pack is costing depot hours",
            "detail": (
                "Battery temperature rose from 31.8C to 49.1C and variance from 1.7C to 5.3C, "
                "dropping the battery dimension to 13.5 while motor 96.6, energy efficiency 98.7 and "
                "vehicle performance 94.6 stay intact. The consequence that shows up in operations "
                "rather than in telemetry is the charge time: 8,665 to 13,103 seconds, an extra 74 "
                "minutes per full charge. Four error events have been logged over the window."
            ),
            "recommended_action": "Pull this pack on charge-time alone - the depot cost is already being paid whether or not the thermal fault progresses.",
            "note": "On 2.2.3. EV-2W-1158 shows the same signature to within a degree; see that card for the pairing.",
        },
    ],

    # --- software cohorts: the rest of the risk-ranked first page (2026-11-05) ---
    # Three groupings carry these: all 3 device_pressure cohorts are LOWRAM on
    # 4.11.0, all 3 api_degradation cohorts are on 4.11.0 across three different
    # platforms, and only 2 of the 39 HIGH-device cohorts carry any finding at
    # all - both Bluetooth. Each card below is one of those groups seen from a
    # different side.
    "APP-AND-11-LOWRAM": [
        {
            "category": "external_cause", "label": "The app is the victim, not the cause",
            "severity": "HIGH", "basis": "device_telemetry", "contributes_uplift": True,
            "headline": "Highest-risk cohort on the page - and it is on the clean release, 4.11.0",
            "detail": (
                "Risk 81.2 and P1, yet this cohort runs 4.11.0, the release with no ANR or OOM "
                "findings anywhere in the fleet. The cause is outside the app: device available "
                "memory fell from 426 MB to 149 MB, memory pressure rose from 6% to 38%, background "
                "terminations from 1.84% to 11.05% and thermal throttling from 2% to 9%. Our own "
                "performance dimension is 98.7 and resources 23.6 - the app is being squeezed, not "
                "failing. Operational has dropped to 10.6 and swap completion to 91.0% regardless."
            ),
            "recommended_action": "Do not open an app defect - reduce the memory footprint for low-RAM devices and raise the device requirements, because the fix here is tolerance, not a bug.",
            "note": "All 3 device_pressure cohorts in the fleet are LOWRAM, on 4.11.0, in the OTHER manufacturer bucket.",
        },
    ],
    "APP-AND-11-MID-SA": [
        {
            "category": "anr_mechanism", "label": "Two full seconds of blocked main thread",
            "severity": "HIGH", "basis": "performance_trace", "contributes_uplift": True,
            "headline": "Main thread blocking went from 410 ms to 2,015 ms - that is the ANR, in one number",
            "detail": (
                "The performance dimension is at 21.1 and the chain behind it is explicit: main "
                "thread blocking 410 ms to 2,015 ms, hang time 0.38 s to 1.93 s, frozen frames 0.46% "
                "to 3.43%, ANR rate 0.08% to 0.28% and force quits 2.06% to 4.83%. Android's ANR "
                "threshold is 5 s, so at 2 s the cohort is not yet reporting mass ANRs - it is "
                "reporting users who wait two seconds and give up. Stability is still 85.7 and "
                "resources 96.1, so nothing is leaking; something is blocking."
            ),
            "recommended_action": "Profile the main thread on 4.12.0 and move the blocking work off it - this is a threading defect, not a resource one.",
            "note": "On 4.12.0. Confidence 0.62 (HIGH band) over 3,351 sessions.",
        },
    ],
    "APP-AND-11-MID-MO": [
        {
            "category": "leading_indicator", "label": "Worse on the cause, better on the symptom",
            "severity": "MODERATE", "basis": "performance_trace", "contributes_uplift": False,
            "headline": "Blocks the main thread longer than the P1 cohort, 2,751 ms, yet only ranks P2",
            "detail": (
                "Main thread blocking is 397 ms to 2,751 ms here against 410 ms to 2,015 ms on "
                "APP-AND-11-MID-SA, and frozen frames 4.62% against 3.43% - worse on both. It still "
                "ranks P2 to that cohort's P1, because the downstream ANR rate has not moved enough "
                "to register and this cohort runs 1,505 sessions against 3,351. The blocking is the "
                "cause and the ANR rate is the symptom; ranking on the symptom puts the worse "
                "engineering problem lower on the page."
            ),
            "recommended_action": "Fix these two together - the same 4.12.0 main-thread regression is further along here, where it is cheaper to catch.",
            "note": "Small cohorts move the risk score less for the same defect; read the blocking figure alongside the rank.",
        },
    ],
    "APP-AND-12-LOWRAM": [
        {
            "category": "dose_response", "label": "Less pressure, proportionally less damage",
            "severity": "MODERATE", "basis": "device_telemetry", "contributes_uplift": False,
            "headline": "Half the memory pressure of APP-AND-11-LOWRAM, and almost exactly half the damage",
            "detail": (
                "The two cohorts differ by degree, not kind. Device memory pressure rose to 21% here "
                "against 38% there; available memory fell to 261 MB against 149 MB; background "
                "terminations reached 6.45% against 11.05%; thermal throttling 6% against 9%; risk "
                "68.7 against 81.2. The outcome tracks the input across every pair. A dose-response "
                "relationship like that is what separates an environmental cause from a coincidence, "
                "and it is the strongest argument that the device, not the release, is driving both."
            ),
            "recommended_action": "Set the low-memory degradation threshold from these two points rather than guessing - they bracket the range where the app stops coping.",
            "note": "Also on 4.11.0 and also in the OTHER manufacturer bucket. Operational is at the 10.0 floor on both.",
        },
    ],
    "APP-AND-12-LOWRAM-VI": [
        {
            "category": "client_clean", "label": "Nothing on the device moved",
            "severity": "MODERATE", "basis": "api_telemetry", "contributes_uplift": False,
            "headline": "Every client dimension intact - stability a perfect 100.0 - and the network at the floor",
            "detail": (
                "Stability 100.0, performance 95.9, resources 96.8, peripheral 96.2 and operational "
                "98.1. The only dimension that moved is network, which sits at the 10.0 floor: API "
                "error rate 1.27% to 6.96%, latency 650 ms to 1,429 ms, timeouts 0.41% to 2.78% and "
                "retries 2.10% to 7.70%. A client regression cannot leave five dimensions untouched. "
                "The platform's confidence here is 0.94, the highest of any cohort on this page, "
                "over 5,924 sessions."
            ),
            "recommended_action": "Route this to the backend team with the latency and error series attached - there is no client-side work to schedule.",
            "note": "All 3 api_degradation cohorts run 4.11.0 and span vivo/Android 12, Xiaomi/Android 11 and Apple/iOS 18 - three platforms, one backend.",
        },
    ],
    "APP-AND-11-LOWRAM-XI": [
        {
            "category": "retry_amplification", "label": "The retries are feeding the problem",
            "severity": "MODERATE", "basis": "api_telemetry", "contributes_uplift": False,
            "headline": "Retries rose five-fold to 11.18% - the client is now adding load to a failing backend",
            "detail": (
                "The worst API numbers of the three affected cohorts: error rate 1.37% to 10.71%, "
                "latency 656 ms to 1,987 ms, timeouts 0.43% to 4.43%. The figure that matters "
                "operationally is request retries, 2.18% to 11.18% - a five-fold rise. Each timeout "
                "produces retries, and the retries arrive at a backend that is already timing out. "
                "Whatever started this, the retry policy is now part of what sustains it, and that "
                "part is fixable in the client while the backend work proceeds."
            ),
            "recommended_action": "Put exponential backoff with a circuit breaker on this call path - it will not fix the backend, but it stops the client amplifying the outage.",
            "note": "Same backend finding as APP-AND-12-LOWRAM-VI and APP-IOS-18-MID-AP; this card is about the client's response to it, not the cause.",
        },
    ],
    "APP-AND-11-LOWRAM-SA": [
        {
            "category": "own_memory_growth", "label": "This time it is our memory",
            "severity": "HIGH", "basis": "app_telemetry", "contributes_uplift": True,
            "headline": "Our own footprint grew 156 MB, 297 to 453 - the opposite of the device-pressure cohorts",
            "detail": (
                "Three cohorts on this page are degrading because the device ran out of memory while "
                "the app's own footprint stayed flat. This is the reverse case: device memory "
                "pressure barely moved, 6% to 9%, while the application's own footprint rose from "
                "297 MB to 453 MB and out-of-memory terminations went from 0.17% to 1.35%. Cold "
                "start slowed from 3,251 ms to 4,093 ms and stability fell to 60.3. The distinction "
                "decides who owns the fix, and here it is us."
            ),
            "recommended_action": "Profile for a leak on 4.12.0 against a 4.11.0 baseline - a 156 MB increase between releases is a defect, not device variance.",
            "note": "All 3 OOM cohorts in the fleet are LOWRAM on 4.12.0; see APP-AND-15-LOWRAM for the flat-footprint contrast.",
        },
    ],
    "APP-AND-14-HIGH": [
        {
            "category": "immunity_has_limits", "label": "High-end devices are differently exposed, not immune",
            "severity": "MODERATE", "basis": "fleet_correlation", "contributes_uplift": False,
            "headline": "Only 2 of the 39 HIGH-device cohorts carry any finding - and both are Bluetooth",
            "detail": (
                "The fleet's HIGH-device cohorts are untouched by ANR, OOM and device pressure: zero "
                "of 39. Exactly two carry a finding of any kind, this cohort and APP-IOS-17-HIGH-AP, "
                "and both are Bluetooth. Hardware headroom protects against memory and scheduling "
                "problems and does nothing at all for a radio: Bluetooth connect success fell from "
                "96.4% to 84.8%, GATT errors rose 2.02% to 8.60%, connect latency 3,845 ms to 7,665 "
                "ms, and swap completion with it, 95.3% to 86.6%."
            ),
            "recommended_action": "Do not use device class to scope the Bluetooth investigation - it is the one failure mode a premium handset does not protect against.",
            "note": "Confidence 0.73 (HIGH band) over 4,399 sessions. The only HIGH-device cohort on this page.",
        },
    ],
    "APP-AND-13-LOWRAM-MO": [
        {
            "category": "rate_versus_volume", "label": "Lowest score on the page, most users affected",
            "severity": "MODERATE", "basis": "exposure_weighting", "contributes_uplift": False,
            "headline": "Ranks last at risk 45.3, yet produces more OOM terminations than the cohort above it",
            "detail": (
                "Its rate is the mildest of the three OOM cohorts - terminations 0.13% to 0.91% "
                "against APP-AND-11-LOWRAM-SA's 0.17% to 1.35%, footprint up 93 MB against 156 MB - "
                "and the risk score ranks it accordingly, 45.3 against 61.8. Session volume reverses "
                "it: 5,024 sessions against 2,518, so roughly 46 terminations here against 34 there. "
                "The ranking is answering 'which cohort is most broken', which is not the same "
                "question as 'where are most users being dropped'."
            ),
            "recommended_action": "Schedule this with the other two OOM cohorts rather than after them - by absolute user impact it is the largest of the three.",
            "note": "Stability 55.7, below the higher-ranked SA cohort's 60.3. Rate-based ranking is correct for triage and misleading for impact.",
        },
    ],

    # ------------------------------------------------------------------
    # Station cards for the six page-1 rows that had nothing but telemetry
    # (2026-11-06).
    #
    # Stations are the one asset type whose insights are all DERIVED - a
    # service date, a work-order log, a regional rollup, a climate norm. Six
    # of the top fifteen by risk happened to trigger none of those four, so
    # select_primary_insight() had only the telemetry card to return, and the
    # UI suppresses that card because its headline is Risk + Priority +
    # Likely Issue, all three already columns on the row. The Asset
    # Background cell rendered empty on four of the fleet's six worst
    # stations.
    #
    # Each card below therefore has to earn its place against those columns:
    # it says something the row cannot. The pattern that keeps recurring is
    # cross-asset - a station score is an aggregate, and the charger bank
    # underneath it often tells a different story than the aggregate does.
    #
    # All six are contributes_uplift=False. These are readings of existing
    # evidence, not new findings, so they must not move composite_* and
    # through it the P1 counts. Every number is re-derived in
    # scripts/verify_page1_scenarios.py rather than trusted.
    # ------------------------------------------------------------------

    "QIS012": [
        {
            "category": "environmental_outlier", "label": "Not a charger problem",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "The only station in the fleet with an environment score below 60 - and it reads 15.7",
            "detail": (
                "Every other station in the fleet scores at least 62.7 on environment; this one is at "
                "15.7, a gap of 47 points to the next worst. The supporting measurements are the "
                "fleet's extremes in both directions: temperature up 8.4C to 36.1C, where no other "
                "station rose more than 4.5C or passed 32.5C, and humidity up to 81.9%, the highest "
                "recorded. Kochi is coastal, so the humidity has somewhere to come from. What makes "
                "this worth separating from the other three CRITICAL stations is the alert volume: "
                "error events here went 9 to 20, against 17 to 156 at QIS018 and 17 to 157 at "
                "QIS017. This station is not drowning in faults. It is overheating."
            ),
            "recommended_action": "Treat the HVAC as the single root cause - the swap-success fall to 72% and the 20 charger faults are downstream of it, and fixing them individually will not hold while the cabinet runs at 36C.",
            "note": "Reliability is also the fleet's lowest at 28.8, which is consistent with a thermal cause rather than a second independent fault.",
        },
    ],

    "QIS014": [
        {
            "category": "dimension_floor", "label": "Charging has bottomed out",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "The only station whose charging dimension has hit the 10.0 floor - the next worst is 43.9",
            "detail": (
                "Charging reads 10.0 here. No other station is below 43.9, so this is not the tail of "
                "a distribution, it is a different state. The measurement behind it is charging "
                "duration: 2,307s to 3,695s, 60% longer per charge, which is why only 6 of the 120 "
                "batteries on site are ready. The charger bank agrees without exception - all 15 "
                "units are AT_RISK or CRITICAL. That is not unique in itself (five stations are in "
                "that state) but combined with a floored charging dimension and a 60% duration rise "
                "it rules out the per-unit reading: fifteen independent charger faults do not arrive "
                "in the same week."
            ),
            "recommended_action": "Investigate the incoming supply and the site's power distribution before raising work orders on individual chargers - the duration rise is station-wide.",
            "note": "Humidity reached 81.2%, second only to QIS012. QIS014-CHG07 carries the one unit-level exception, a thermal fault on the site's single 1.5.0 build.",
        },
    ],

    "QIS018": [
        {
            "category": "cross_asset_gap", "label": "The row and the bank disagree",
            "severity": "HIGH", "basis": "cross_asset_correlation", "contributes_uplift": False,
            "headline": "Scored on swap throughput, but all 15 chargers are at risk and 4 are CRITICAL - the most at any station",
            "detail": (
                "The station's likely issue reads throughput, and throughput did fall, 39 swaps to "
                "26. Underneath it the charger bank is in a worse state than anywhere else in the "
                "fleet: 15 of 15 at risk, 4 of them CRITICAL, where no other station has more than "
                "one CRITICAL unit. The station's own weakest dimension is not throughput either - "
                "it is reliability at 35, against throughput's 52. Error events went 17 to 156 and "
                "critical alerts 8 to 109. A throughput number is what a reader sees first, and on "
                "this station it is the symptom of a charger bank that cannot keep packs ready."
            ),
            "recommended_action": "Run this as one site investigation into the charger bank, not as a swap-queue bottleneck - the queue is long because only 6 of 120 packs are ready.",
            "note": "QIS018-CHG14 carries the site-cluster finding for the bank itself; this card is the station-level reading of the same evidence.",
        },
    ],

    "QIS026": [
        {
            "category": "source_mismatch", "label": "The alerts are not coming from the chargers",
            "severity": "HIGH", "basis": "cross_asset_correlation", "contributes_uplift": False,
            "headline": "Flagged CRITICAL on alert frequency while 13 of its 15 chargers are HEALTHY or WATCH",
            "detail": (
                "Critical alerts rose 7 to 89, nearly thirteen-fold, and reliability sits at 30.9, "
                "the second lowest in the fleet. The obvious next step is the charger bank, and the "
                "charger bank does not support it: 8 of the 15 units are HEALTHY and 5 are WATCH. "
                "Charger fault events rose only 3 to 13 over the same period - the alerts are "
                "outrunning the faults by roughly seven to one. Whatever is generating them is at "
                "station level: dock doors, peripheral sensors or the site's own connectivity, none "
                "of which are scored per charger."
            ),
            "recommended_action": "Pull the raw alert log and group it by source before dispatching to the charger bank - the two at-risk units do not account for 89 critical alerts.",
            "note": "The two exceptions, CHG11 and CHG15, are the site's only 1.5.0 units and carry their own finding - a separate problem from the alert volume, not an explanation of it.",
        },
    ],

    "QIS025": [
        {
            "category": "paired_comparison", "label": "Same score as QIS026, different cause",
            "severity": "MODERATE", "basis": "cross_asset_correlation", "contributes_uplift": False,
            "headline": "Within 0.1 of QIS026 on risk with the same likely issue, but only 1 at-risk charger against its 2",
            "detail": (
                "Risk 82.3 against QIS026's 82.4, the same reliability-driven likely issue, both in "
                "Karnataka - close enough that they will usually be dispatched together. The "
                "composition is not the same. Critical alerts here rose 7 to 92, slightly MORE than "
                "QIS026's 89, while charger fault events rose only 3 to 6, the smallest rise of any "
                "station on page 1. That is roughly fifteen critical alerts per charger fault, the "
                "widest ratio among the stations reporting both, and it makes this the clearest "
                "evidence in the fleet that the alert volume at these two sites is not charger-"
                "sourced. Charging is also healthy here at 82.4, where QIS026 reads 59.7."
            ),
            "recommended_action": "Use this station as the control when investigating QIS026 - near-identical score, near-identical alert count, a materially healthier charger bank.",
            "note": "5 of 120 batteries ready, among the lowest in the fleet, which is a consequence of throughput falling 39 to 27 rather than a separate fault.",
        },
    ],

    # ------------------------------------------------------------------
    # Standalone chargers (2026-11-16) - units that belong to no swap
    # station and no dock. See scripts/generate_standalone_chargers.py.
    #
    # Both of these reached the charger page 1 on their own risk score,
    # which is why they need cards: the page-1 rule is that every visible
    # row carries one. They are also the two most useful cards in the
    # charger set, because each says something a station-bound unit
    # structurally cannot.
    # ------------------------------------------------------------------

    "CHG-BHI-02": [
        {
            "category": "shared_supply", "label": "A site fault with no station to report it",
            "severity": "HIGH", "basis": "site_correlation", "contributes_uplift": False,
            "headline": "All 8 chargers on this customer's feed sit at the supply floor - the only 8 in a fleet of 423",
            "detail": (
                "Every one of the eight units at Bhiwandi reads 10.0 on the supply dimension, and "
                "they are the only eight chargers in the fleet that do. Supply is scored from "
                "input-voltage variability, which here went from 2.30V to 10.03V - the feed is "
                "swinging, not merely sagging. Eight units failing the same way on the same "
                "incoming supply is one fault, not eight. The reason it matters that this is a "
                "customer site rather than a swap station: there is no station score, no station "
                "likely-issue and no station row anywhere above these units. On a QIS site the "
                "station engine would have raised a site-wide finding; here the only thing that "
                "can see the pattern is the charger engine reading its own 8 units."
            ),
            "recommended_action": "Raise this with the site operator as one incoming-supply investigation - a per-charger work order would send eight engineers to fix a substation.",
            "note": "Rated 11kW per unit, commissioned 2023-11-02. The supply dimension is weighted lowest of the five precisely because an unstable feed is usually a site problem rather than a charger fault - which is the correct reading here.",
        },
        {
            "category": "stacked_causes", "label": "Two independent faults on one unit",
            "severity": "MODERATE", "basis": "firmware_correlation", "contributes_uplift": False,
            "headline": "The site's worst unit by 14 points - and its only one on firmware 1.5.0",
            "detail": (
                "Risk 80.6 against the next-worst Bhiwandi unit at 66.6, and health 48.4 makes it "
                "the only CRITICAL charger at the site. The supply fault does not explain the gap: "
                "all eight units share it equally, at the same 10.0 floor. What is different here "
                "is the second fault stacked on top - efficiency is also at the floor, 95.9% to "
                "87.5%, and this is the only Bhiwandi unit running 1.5.0 while the other seven run "
                "1.4.2. Across the standalone fleet all 3 units on 1.5.0 are at risk against 13 of "
                "36 on 1.4.2, which matches what the station-bound bank shows."
            ),
            "recommended_action": "Roll this unit back to 1.4.2 as a separate action from the site supply work - neither fix addresses the other.",
            "note": "A single unit is not evidence about a build; it is consistent with the 43-of-43 rate the station-bound 1.5.0 cohort already shows, which is why it is reported as corroboration rather than as a finding.",
        },
    ],

    "CHG-CHN-06": [
        {
            "category": "no_cabinet_hvac", "label": "No station HVAC to sit behind",
            "severity": "HIGH", "basis": "dimension_profile", "contributes_uplift": False,
            "headline": "Thermal at the 10.0 floor - 1 of only 3 chargers in a fleet of 423, and the only standalone one",
            "detail": (
                "Charger temperature went from 42.3C to 54.8C, taking the thermal dimension to the "
                "10.0 floor. Three of the fleet's 423 chargers are there and this is the only one "
                "outside a swap station. That is the point rather than a coincidence: a station "
                "cabinet has HVAC, and QIS012's own station card is about exactly that HVAC "
                "failing. An open yard at a port has none - no compressor to inspect, no thermostat "
                "to replace, nothing for the station environmental engine to score even if one "
                "existed here. All six Chennai units show the same thermal lead, this one worst."
            ),
            "recommended_action": "Treat as a siting problem first - shade, enclosure or forced airflow for the yard - before replacing any charger-side cooling component.",
            "note": "Commissioned 2023-06-09, rated 11kW, coastal. The other five units at the site range 15.3 to 34.5 on thermal, so the site reads as a condition rather than one failing unit.",
        },
    ],

    "QIS001": [
        {
            "category": "aggregate_blind_spot", "label": "Clean at station level, not at unit level",
            "severity": "MODERATE", "basis": "cross_asset_correlation", "contributes_uplift": False,
            "headline": "Reads 'no significant risk' at P4, yet both of its firmware 1.5.0 chargers are at risk",
            "detail": (
                "Health 86.3, risk 28.8, P4 - by every station-level measure this site is fine, and "
                "it will sit on page 1 only because the fleet is small. Two of its 15 chargers are "
                "AT_RISK, and they are exactly the two running firmware 1.5.0: CHG10 and CHG13. All "
                "13 units on 1.4.2 are clear. A station score is an average over 15 docks, so a "
                "two-unit problem moves it by almost nothing - charger fault events did rise 3 to "
                "11 here, which is the only trace of it in the station row. This is the case the "
                "fleet-wide 1.5.0 correlation is built from, visible at a station nobody would "
                "open."
            ),
            "recommended_action": "Roll CHG10 and CHG13 back to 1.4.2 on the next routine visit - there is no urgency at station level and no reason to wait for one either.",
            "note": "QIS002 reproduces the same two-of-fifteen split independently. Deliberately does not raise this station's priority: nothing at station scope has gone wrong.",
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
