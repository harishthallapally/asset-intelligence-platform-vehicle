"""
POC-02 / §6 / §14 — the four failure-scenario signal definitions, reused
directly from what was already validated in ai/testing/fixtures.py against
synthetic assets (see scripts/validate_degradation_scenario.py). This module
applies the same signal groupings to a REAL asset's own baseline instead of
fixed absolute values, so injection works regardless of which real asset is
picked or what its normal operating range happens to be.
"""

from __future__ import annotations

# direction: high_bad (push the metric up), low_bad (push it down), either
# (push away from baseline in whichever direction the metric already moves).
# Same three scenario-signal groupings validated in ai/testing/fixtures.py's
# SCENARIO_DRIFT and cross-checked against ai/engines/anomaly.py's
# ANOMALY_CHECKS / ai/engines/risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY, so the
# same "unambiguous signal per category" attribution logic applies here too.
SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    "cooling": [
        ("charger_temperature_mean", "high_bad"),  # unambiguous cooling signal
        ("charging_duration_mean", "high_bad"),
        ("output_current_std", "either"),
    ],
    "charging": [
        ("efficiency_mean", "low_bad"),  # unambiguous charging signal
        ("charging_duration_mean", "high_bad"),
        ("output_current_std", "either"),
        ("fault_count", "high_bad"),
    ],
    "connectivity": [
        ("offline_rate", "high_bad"),  # unambiguous connectivity signal
        ("alert_count", "high_bad"),
    ],
    "station_performance": [
        ("swap_success_rate", "low_bad"),  # unambiguous station-performance signal
        ("charging_duration_mean", "high_bad"),
        ("alert_count", "high_bad"),
        ("critical_alert_count", "high_bad"),
    ],
}

# Used only at severity="CRITICAL" (see SEVERITY_SIGMA below), in place of
# SCENARIO_METRICS. Investigated in-session: the health score is a weighted
# average across 5 dimensions (ai/engines/health.py), and each
# SCENARIO_METRICS list above touches only one metric per dimension - the
# OTHER metric sharing that dimension (e.g. battery_temperature_mean, the
# "cooling" scenario's untouched sibling in the temperature dimension) stays
# at baseline and dilutes the dimension average, which in turn structurally
# caps the overall health score well above the CRITICAL(<50) line no matter
# how high LOW/LOW/MEDIUM/HIGH's sigma goes - confirmed empirically, not
# just in theory. These lists add each touched dimension's sibling metric so
# CRITICAL can actually cross the line, rather than just being "HIGH but
# bigger". Left as a separate dict (not a change to SCENARIO_METRICS itself)
# so LOW/MEDIUM/HIGH's already-validated behavior (scenario_pack.csv,
# scripts/validate_degradation_scenario.py) is untouched.
CRITICAL_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    "cooling": SCENARIO_METRICS["cooling"]
    + [
        ("battery_temperature_mean", "high_bad"),  # temperature dim sibling
        ("efficiency_mean", "low_bad"),  # charging dim sibling
        ("cell_voltage_delta_mean", "high_bad"),  # electrical dim sibling
    ],
    "charging": SCENARIO_METRICS["charging"]
    + [
        ("cell_voltage_delta_mean", "high_bad"),  # electrical dim sibling
        ("charger_temperature_mean", "high_bad"),  # a charging-subsystem failure plausibly also runs hot
    ],
    "connectivity": SCENARIO_METRICS["connectivity"]
    + [
        # connectivity's own dimension has only one metric already and the
        # SMALLEST weight of any dimension (10%, vs 25% for temperature/
        # charging - ai/engines/health.py) - it structurally cannot reach
        # CRITICAL alone, even combined with operational (its next-lowest-
        # weight neighbor, 20%). Leans on charging too (a station that can't
        # communicate also can't coordinate/complete charging sessions
        # reliably) - both of charging's metrics, so that whole dimension
        # (not just half of it) contributes.
        ("swap_success_rate", "low_bad"),
        ("fault_count", "high_bad"),
        ("charging_duration_mean", "high_bad"),
        ("efficiency_mean", "low_bad"),
    ],
    "station_performance": SCENARIO_METRICS["station_performance"]
    + [
        ("output_current_std", "either"),  # electrical dim
        ("cell_voltage_delta_mean", "high_bad"),  # electrical dim sibling
        ("fault_count", "high_bad"),
        # NOT offline_rate or efficiency_mean: risk.py's
        # UNAMBIGUOUS_SIGNAL_CATEGORY maps their anomaly signals straight to
        # the connectivity/charging categories respectively, which would
        # silently relabel this scenario's likely_issue away from "Station
        # performance degradation" - confirmed empirically for both.
    ],
}

SCENARIO_LABELS = {
    "cooling": "Cooling degradation",
    "charging": "Charging subsystem degradation",
    "connectivity": "Connectivity degradation",
    "station_performance": "Station performance degradation",
}

# ---------------------------------------------------------------------------
# Battery-granularity equivalents (battery_id, e.g. BAT00994 - see
# ai/features/battery_engineering.py / ai/engines/battery_health.py).
#
# A battery doesn't carry every dock-level metric (no charger_temperature,
# no offline_rate - those are the charger/dock's own telemetry, not the
# battery's), so this is a separate metric table rather than a reuse of
# SCENARIO_METRICS above. The same 4 requirement-doc scenario CODES are kept
# (so the API/`scenario` field doesn't fork per asset type), but each is
# remapped to the closest-fitting BATTERY_HEALTH_CHECKS dimension
# (ai/engines/battery_health.py) rather than reusing the dock's own
# temperature/charging/connectivity/operational dimensions:
#   cooling              -> thermal (battery_temperature_mean)
#   charging             -> charging_electrical (the same "Charging
#                           Subsystem Degradation" story as the dock version)
#   connectivity         -> operational, via the battery's own BMS/swap
#                           reliability - a battery has no network link of
#                           its own to lose; BMS fault reporting and swap
#                           success are the closest thing it has to
#                           "can't communicate reliably"
#   station_performance  -> capacity (soh_mean) - reusing this code for a
#                           battery's own capacity/SOH fade, since that's a
#                           real battery failure mode with no dock/station
#                           equivalent and every other code is already taken
BATTERY_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    "cooling": [
        ("battery_temperature_mean", "high_bad"),  # unambiguous - battery_risk.py's "thermal" category
        ("output_current_std", "either"),
    ],
    "charging": [
        ("efficiency_mean", "low_bad"),  # unambiguous - "charging_anomaly" category
        ("charging_duration_mean", "high_bad"),
        ("output_current_std", "either"),
        ("charger_fault_count", "high_bad"),
    ],
    "connectivity": [
        ("bms_fault_count", "high_bad"),  # unambiguous - "operational" category
        ("swap_success_rate", "low_bad"),
    ],
    "station_performance": [
        ("soh_mean", "low_bad"),  # unambiguous - "capacity_degradation" category
        ("cell_voltage_delta_mean", "high_bad"),
    ],
}

# Same dimension-dilution problem as CRITICAL_SCENARIO_METRICS below, but
# battery_health.py's weights (thermal .25, cell_balance .20, capacity .20,
# charging_electrical .20, operational .15) mean crossing the CRITICAL(<50)
# line needs MULTIPLE whole dimensions zeroed, not just the primary one -
# even a fully-zeroed primary dimension still leaves the other four
# dimensions averaging well above 50 on their own. Each list below is
# calibrated (see scripts/validate_battery_degradation_scenario.py) to zero
# out enough combined dimension weight to actually cross the line:
#   cooling             -> thermal(.25) + charging_electrical(.20) +
#                          cell_balance(.20) = .65 zeroed, .35 left at ~100
#   charging            -> charging_electrical(.20) + capacity(.20) +
#                          cell_balance(.20) = .60 zeroed, .40 left at ~100
#   connectivity        -> operational(.15) + cell_balance(.20) +
#                          capacity(.20) = .55 zeroed, .45 left at ~100
#   station_performance -> capacity(.20) + operational(.15) +
#                          cell_balance(.20) = .55 zeroed, .45 left at ~100
#
# KNOWN LIMITATION, confirmed empirically (see
# scripts/validate_battery_degradation_scenario.py): at CRITICAL severity
# only, `likely_issue` for the "charging" and "connectivity" scenarios can
# come back as "State of health / capacity degradation" instead of the
# intended category. Root cause is in ai/engines/battery_risk.py's
# compute_likely_issue(), not here: a sibling dimension pushed hard enough to
# help the OVERALL health average cross <50 also, unavoidably, crosses the
# anomaly engine's much lower 1.5sigma firing bar for that dimension's OWN
# unambiguous signal (there is no push strong enough to matter for the
# health average but too weak to fire the signal - the health formula only
# saturates around 6-7sigma while anomaly fires at 1.5sigma). That hands the
# sibling's own category a fully-boosted score, which ties the target
# category's score under battery's single-check dimensions (unlike the dock
# engine's CRITICAL widening above, which leans on dock's multi-check
# dimensions to dilute a cross-touched sibling instead of fully saturating
# it) - and compute_likely_issue()'s max() breaks that tie in favor of
# whichever category is defined earlier in CATEGORY_DIMENSION_WEIGHTS, which
# is never "charging_anomaly" or "operational" (defined last). health_score,
# anomaly_score, and risk_score are all still correct at every severity;
# only the CRITICAL-tier `likely_issue` label for these two scenarios is
# affected. HIGH severity (the default) doesn't hit this - confirmed correct
# for all four scenarios regardless of which battery is targeted - so demos
# should use HIGH, not CRITICAL.
BATTERY_CRITICAL_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    "cooling": BATTERY_SCENARIO_METRICS["cooling"]
    + [
        ("efficiency_mean", "low_bad"),  # charging_electrical dim sibling
        ("cell_voltage_delta_mean", "high_bad"),  # cell_balance dim
    ],
    "charging": BATTERY_SCENARIO_METRICS["charging"]
    + [
        ("soh_mean", "low_bad"),  # capacity dim - a stressed charging path plausibly accelerates capacity fade
        ("cell_voltage_delta_mean", "high_bad"),  # cell_balance dim
    ],
    "connectivity": BATTERY_SCENARIO_METRICS["connectivity"]
    + [
        ("cell_voltage_delta_mean", "high_bad"),  # cell_balance dim
        ("soh_mean", "low_bad"),  # capacity dim
    ],
    "station_performance": BATTERY_SCENARIO_METRICS["station_performance"]
    + [
        ("bms_fault_count", "high_bad"),  # completes the operational dim (swap_success_rate is the other half)
        ("swap_success_rate", "low_bad"),
    ],
}

BATTERY_SCENARIO_LABELS = {
    "cooling": "Battery thermal degradation",
    "charging": "Charging subsystem degradation",
    "connectivity": "Battery communication / BMS reliability degradation",
    "station_performance": "Battery capacity / performance degradation",
}

# Requirements §6.5 gives Severity as a named control (High/Medium/Low). Each
# level is a sigma multiplier applied to the asset's own baseline std - large
# enough that the health/anomaly engines' ~1.5-2sigma detection thresholds
# reliably trigger regardless of how noisy that specific asset's history is.
#
# The injection ramps linearly and compute_latest_window() averages over the
# whole scoring window, so only the final day hits full severity - the
# window-average lands at roughly half these values, not the sigma itself.
# Calibrated empirically (see scripts/demo_apply_pack.py) so each tier's
# window-averaged effect reliably lands in its intended risk band even after
# that dilution: LOW still crosses the ~1.5sigma anomaly-signal threshold
# (visible but the mildest tier), MEDIUM clears it comfortably, HIGH is
# unambiguous.
SEVERITY_SIGMA = {
    "LOW": 5.0,
    "MEDIUM": 6.5,
    "HIGH": 10.0,
    # Not just "HIGH but bigger" - see CRITICAL_SCENARIO_METRICS above.
    # inject_scenario() (ai/demo/orchestration.py) uses that broader metric
    # set specifically when severity="CRITICAL", which is what actually
    # gets this tier below the health<50 / risk>=81 lines - this sigma
    # alone, against SCENARIO_METRICS' narrower set, would land no better
    # than HIGH does (confirmed empirically, same dimension-dilution ceiling
    # applies).
    "CRITICAL": 14.0,
}

# Minimum effective std per metric, so a real asset whose history happens to
# be unusually flat (std ~= 0) still gets a meaningful, visible shift instead
# of sigma * ~0.
METRIC_STD_FLOOR = {
    "charger_temperature_mean": 0.5,
    "charging_duration_mean": 30.0,
    "output_current_std": 0.1,
    "efficiency_mean": 1.0,
    "offline_rate": 0.02,
    "fault_count": 0.5,
    "alert_count": 0.5,
    "critical_alert_count": 0.3,
    "swap_success_rate": 0.02,
    "battery_temperature_mean": 0.5,
    "cell_voltage_delta_mean": 0.01,
    # Battery-only metrics (BATTERY_SCENARIO_METRICS above) - same values
    # orchestration.py's campaign-drift feature already uses for these, kept
    # in sync deliberately rather than each maintaining its own copy.
    "soh_mean": 0.5,
    "bms_fault_count": 0.3,
    "charger_fault_count": 0.5,
}

# Clamp ranges so an injected value never leaves its metric's physically
# valid range (e.g. a rate can't exceed 1.0, a count can't go negative).
METRIC_CLAMP = {
    "offline_rate": (0.0, 1.0),
    "swap_success_rate": (0.0, 1.0),
    "efficiency_mean": (0.0, 100.0),
    "output_current_std": (0.0, None),
    "charger_temperature_mean": (0.0, None),
    "charging_duration_mean": (0.0, None),
    "fault_count": (0.0, None),
    "alert_count": (0.0, None),
    "critical_alert_count": (0.0, None),
    "battery_temperature_mean": (0.0, None),
    "cell_voltage_delta_mean": (0.0, 0.6),
    "soh_mean": (0.0, 100.0),
    "bms_fault_count": (0.0, None),
    "charger_fault_count": (0.0, None),
}

# Requirements §14 example: "Duration: 5 days". Kept <= the 7-day exclusion
# window compute_baselines() uses by default so injected days are excluded
# from the recomputed baseline (stays representative of normal behavior)
# while compute_latest_window()/compute_trends()'s 7-day scoring window
# picks the injection up - see ai/features/baselines.py.
MAX_DURATION_DAYS = 7
MIN_DURATION_DAYS = 1

# ---------------------------------------------------------------------------
# Per-kind lookup - ai/demo/orchestration.py's inject_scenario() indexes into
# these with its `kind` argument ("dock" | "battery") instead of branching on
# kind itself, so adding a future kind (e.g. "station") only means adding one
# more entry to each of these three dicts, not touching inject_scenario().
# ---------------------------------------------------------------------------
SCENARIO_METRICS_BY_KIND: dict[str, dict[str, list[tuple[str, str]]]] = {
    "dock": SCENARIO_METRICS,
    "battery": BATTERY_SCENARIO_METRICS,
}
CRITICAL_SCENARIO_METRICS_BY_KIND: dict[str, dict[str, list[tuple[str, str]]]] = {
    "dock": CRITICAL_SCENARIO_METRICS,
    "battery": BATTERY_CRITICAL_SCENARIO_METRICS,
}
SCENARIO_LABELS_BY_KIND: dict[str, dict[str, str]] = {
    "dock": SCENARIO_LABELS,
    "battery": BATTERY_SCENARIO_LABELS,
}
