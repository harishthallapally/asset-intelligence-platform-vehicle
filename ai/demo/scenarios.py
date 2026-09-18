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

# ---------------------------------------------------------------------------
# Station-granularity equivalents (station_id, e.g. QIS014 - see
# ai/features/station_engineering.py / ai/engines/station_health.py).
#
# A station carries none of the dock's power-electronics telemetry and none
# of the battery's cell telemetry - it has swap throughput, aggregate
# charging behaviour, HVAC, and its own alert stream. So this is a third
# metric table, and the same 4 requirement-doc scenario CODES are remapped
# onto station_health.py's four dimensions, which line up 1:1 with
# station_risk.py's four failure categories:
#   cooling              -> environment  (HVAC/temperature)  -> "environment"
#   charging             -> charging     (charge duration/faults)
#                                            -> "charging_degradation"
#   connectivity         -> reliability  (alert/fault frequency; a station's
#                           closest equivalent to "can't be relied on to
#                           report/respond") -> "reliability"
#   station_performance  -> throughput   (swap count/success)
#                                            -> "throughput_degradation"
#
# Each list pairs the dimension's UNAMBIGUOUS metric (the one whose anomaly
# label station_risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY maps straight to the
# intended category) with its quiet sibling, so the whole dimension moves
# rather than half of it.
STATION_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    "cooling": [
        ("hvac_temperature_mean", "high_bad"),  # unambiguous - "environment"
        ("hvac_humidity_mean", "high_bad"),
    ],
    "charging": [
        ("charging_duration_mean", "high_bad"),  # unambiguous - "charging_degradation"
        ("charger_fault_count", "high_bad"),
    ],
    "connectivity": [
        ("alert_count", "high_bad"),  # unambiguous - "reliability"
        ("critical_alert_count", "high_bad"),
    ],
    "station_performance": [
        ("swap_count", "low_bad"),  # unambiguous - "throughput_degradation"
        ("swap_success_rate", "low_bad"),
    ],
}

# Same dimension-dilution problem as CRITICAL_SCENARIO_METRICS above: no
# single station dimension carries enough weight to drag the overall score
# under 50 on its own (throughput .35, reliability .25, charging .20,
# environment .20 - ai/engines/station_health.py), so reaching CRITICAL means
# spilling into the other three.
#
# The station engine avoids the battery table's known label-drift limitation
# by construction, using a rule the other two tables don't have available:
# every station dimension has exactly one LOUD metric (its anomaly label maps
# to a category in station_risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY) and one
# QUIET one that maps nowhere. The spill below only ever touches the QUIET
# metric of each non-target dimension. That halves those dimensions - enough
# weight to cross the line - while leaving the +25 unambiguous-signal boost
# uniquely on the target category, so `likely_issue` cannot drift.
#
# The one unavoidable exception is throughput, whose BOTH metrics are loud.
# Where a scenario spills into throughput it uses swap_success_rate alone and
# eats the +25 on throughput_degradation; the arithmetic still leaves the
# target category comfortably ahead (target ~104-125 vs throughput ~75),
# verified empirically - see scripts/validate_station_degradation_scenario.py.
#
# swap_success_rate rather than swap_count for that spill, deliberately: a
# COUNT clamps at 0 (METRIC_CLAMP), and since the ramp only reaches full
# severity on the final day while the scoring window averages all 7, a
# clamped-at-zero count lands around -3.5sigma window-averaged - well short
# of the ~6-7sigma where the health curve saturates. A rate has headroom
# inside its own clamp and reaches ~-7sigma, which is the difference between
# the spilled dimension landing at ~73 (not enough to cross the line) and at
# ~50 (enough). Measured, not assumed.
STATION_CRITICAL_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    # environment(.20) + half of throughput(.35), charging(.20), reliability(.25)
    "cooling": STATION_SCENARIO_METRICS["cooling"]
    + [
        ("swap_success_rate", "low_bad"),  # throughput dim - a station running hot completes fewer swaps
        ("charger_fault_count", "high_bad"),  # charging dim, quiet half
        ("critical_alert_count", "high_bad"),  # reliability dim, quiet half
    ],
    # charging(.20) + half of throughput, environment, reliability
    "charging": STATION_SCENARIO_METRICS["charging"]
    + [
        ("swap_success_rate", "low_bad"),  # throughput dim - slow charging throttles swaps
        # hvac_temperature_mean, not the quiet hvac_humidity_mean sibling: a
        # struggling charging subsystem physically dumps heat, and humidity
        # clamps at 100% so it saturates poorly (same clamp problem as
        # swap_count above). This does hand `environment` its +25, but that
        # only takes it to ~85 against charging_degradation's ~115.
        ("hvac_temperature_mean", "high_bad"),
        ("critical_alert_count", "high_bad"),  # reliability dim, quiet half
    ],
    # reliability(.25) + half of throughput, charging, environment
    "connectivity": STATION_SCENARIO_METRICS["connectivity"]
    + [
        ("swap_success_rate", "low_bad"),  # throughput dim
        ("charger_fault_count", "high_bad"),  # charging dim, quiet half
        ("hvac_temperature_mean", "high_bad"),  # environment dim
    ],
    # throughput(.35) + half of charging, environment, reliability. Needs no
    # loud spill at all - its own dimension is the heaviest one.
    "station_performance": STATION_SCENARIO_METRICS["station_performance"]
    + [
        ("charger_fault_count", "high_bad"),  # charging dim, quiet half
        ("hvac_humidity_mean", "high_bad"),  # environment dim, quiet half
        ("critical_alert_count", "high_bad"),  # reliability dim, quiet half
    ],
}

STATION_SCENARIO_LABELS = {
    "cooling": "Station HVAC / thermal degradation",
    "charging": "Station-wide charging degradation",
    "connectivity": "Station reliability / alert-storm degradation",
    "station_performance": "Station performance degradation",
}


# Requirements §6.5 gives Severity as a named control (High/Medium/Low). Each
# level is a sigma multiplier applied to the asset's own baseline std - large
# enough that the health/anomaly engines' ~1.5-2sigma detection thresholds
# reliably trigger regardless of how noisy that specific asset's history is.
#
# The injection ramps linearly and compute_latest_window() averages over the
# whole scoring window, so only the final day hits full severity - the

# ---------------------------------------------------------------------------
# 2W EV scenarios - Phase 1 addendum §7-§10's four named failure patterns,
# EV-01..EV-04. Each list is that section's OWN "Pattern" bullet list mapped
# onto the daily-feature metric that carries it (ai/features/
# vehicle_engineering.py), with the unambiguous signal first - the one
# ai/engines/vehicle_risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY maps back to this
# scenario, so an injected scenario is attributed to the scenario it came
# from rather than to whichever dimension happened to move most.
# ---------------------------------------------------------------------------
VEHICLE_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = {
    # §7: Battery temperature up, temperature variance up, charging duration up
    "battery_thermal": [
        ("battery_temperature_mean", "high_bad"),  # unambiguous EV-01 signal
        ("battery_temperature_std", "high_bad"),
        ("battery_temperature_max", "high_bad"),
        ("charging_duration_mean", "high_bad"),
    ],
    # §8: Energy consumption up, range estimate down, SOC drop rate up,
    # charging frequency up. "SOC drop rate up" shows in the daily features as
    # a LOWER mean state of charge - the pack spends more of the day depleted.
    "battery_performance": [
        ("range_full_estimate", "low_bad"),  # unambiguous EV-02 signal
        ("energy_per_km", "high_bad"),
        ("charge_session_count", "high_bad"),
        ("battery_soc_mean", "low_bad"),
    ],
    # §9: Motor temperature up, motor current up, power consumption up,
    # performance down
    "motor_thermal": [
        ("motor_temperature_mean", "high_bad"),  # unambiguous EV-03 signal
        ("motor_current_mean", "high_bad"),
        ("motor_temperature_max", "high_bad"),
        ("energy_per_km", "high_bad"),
        ("vehicle_speed_mean", "low_bad"),
    ],
    # §10: Connectivity interruptions up, last-seen gaps up, communication
    # errors up, GPS data gaps up
    "connectivity": [
        ("connectivity_uptime", "low_bad"),  # unambiguous EV-04 signal
        ("offline_rate", "high_bad"),
        ("comm_error_count", "high_bad"),
        ("max_gap_minutes", "high_bad"),
        # §10's "last-seen gaps up" - the vehicle reports less often. This is
        # what the baked-in EV-04 cohort's strongest signal is (a declining
        # reading_count trend), and injecting it is what lets a connectivity
        # injection register: the connectivity health dimension is only weight
        # 0.10 (§11), so health barely moves and the risk has to come from the
        # anomaly side - the reading_count trend signal is the one that carries
        # it. Ramping the reading_count mean down drives that slope negative.
        ("reading_count", "low_bad"),
    ],
}

# 2W EV CRITICAL variant = the scenario's OWN metrics, NOT the all-dimensions
# broad set the dock and battery engines use. This is a deliberate, measured
# departure.
#
# The dock/battery CRITICAL sets add each affected dimension's sibling metric
# so the weighted health average can cross the CRITICAL(<50) line. That works
# there because their category->dimension attribution survives the extra
# metrics. For vehicles it does NOT: the connectivity category maps to a
# single dimension at weight 1.0 and carries three unambiguous anomaly signals
# (uptime, offline, comm errors), so once a broad set floods every dimension,
# connectivity's category score outweighs the scenario's own every time -
# measured, a battery-thermal injection with the broad set attributed to
# EV-04. Since §7-§10 and §14 require the injected scenario to be attributed
# to the scenario it came from, correct attribution wins over a bigger number.
#
# The honest consequence, which follows directly from §11's own weights: a
# pure single-subsystem vehicle failure caps health at 100 - dimension_weight
# x 100 (e.g. ~70 for a battery-only fault at weight 0.30), so a focused
# injection reaches MODERATE-HIGH risk rather than CRITICAL. A genuinely
# CRITICAL vehicle - multiple systems failing at once - is represented by the
# baked-in severity-tiered cohorts in scripts/generate_vehicle_dataset.py, and
# by injecting more than one scenario into the same vehicle.
VEHICLE_CRITICAL_SCENARIO_METRICS: dict[str, list[tuple[str, str]]] = dict(VEHICLE_SCENARIO_METRICS)


VEHICLE_SCENARIO_LABELS = {
    "battery_thermal": "EV-01 Battery thermal risk",
    "battery_performance": "EV-02 Battery performance degradation",
    "motor_thermal": "EV-03 Motor / powertrain thermal risk",
    "connectivity": "EV-04 Telematics / connectivity risk",
}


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
    # 2W EV metrics (VEHICLE_SCENARIO_METRICS above). Sized from this
    # dataset's own observed baseline dispersion (data/processed/
    # vehicle_baselines.parquet) - e.g. energy_per_km's fleet baseline std is
    # ~3.2 Wh/km, so a 1.0 floor only bites for a vehicle whose own history is
    # unusually flat.
    "battery_temperature_std": 0.2,
    "battery_temperature_max": 0.5,
    "battery_soc_mean": 1.0,
    "charge_session_count": 0.3,
    "energy_per_km": 1.0,
    "range_full_estimate": 0.5,
    "motor_temperature_mean": 0.5,
    "motor_temperature_max": 0.5,
    "motor_current_mean": 0.3,
    "vehicle_speed_mean": 0.5,
    "utilisation_index": 0.05,
    "connectivity_uptime": 0.01,
    "comm_error_count": 0.2,
    "max_gap_minutes": 5.0,
    "reading_count": 0.5,
    "error_count": 0.2,
    "deep_discharge_count": 0.2,
    # Station-only metrics (STATION_SCENARIO_METRICS above).
    "swap_count": 1.0,
    "hvac_temperature_mean": 0.5,
    "hvac_humidity_mean": 1.0,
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
    # 2W EV metrics. Rates and shares are bounded 0-1, SOC 0-100, everything
    # else is non-negative - an injected value must never leave the range the
    # metric can physically take, or the scoring engines are being asked to
    # reason about a vehicle that could not exist.
    "battery_temperature_std": (0.0, None),
    "battery_temperature_max": (0.0, None),
    "battery_soc_mean": (0.0, 100.0),
    "charge_session_count": (0.0, None),
    "energy_per_km": (0.0, None),
    "range_full_estimate": (0.0, None),
    "motor_temperature_mean": (0.0, None),
    "motor_temperature_max": (0.0, None),
    "motor_current_mean": (0.0, None),
    "vehicle_speed_mean": (0.0, None),
    "utilisation_index": (0.0, None),
    "connectivity_uptime": (0.0, 1.0),
    "comm_error_count": (0.0, None),
    "max_gap_minutes": (0.0, None),
    "reading_count": (0.0, None),
    "error_count": (0.0, None),
    "deep_discharge_count": (0.0, None),
    "swap_count": (0.0, None),
    "hvac_temperature_mean": (0.0, None),
    "hvac_humidity_mean": (0.0, 100.0),  # relative humidity, percent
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
    "vehicle": VEHICLE_SCENARIO_METRICS,
    "station": STATION_SCENARIO_METRICS,
}
CRITICAL_SCENARIO_METRICS_BY_KIND: dict[str, dict[str, list[tuple[str, str]]]] = {
    "dock": CRITICAL_SCENARIO_METRICS,
    "battery": BATTERY_CRITICAL_SCENARIO_METRICS,
    "vehicle": VEHICLE_CRITICAL_SCENARIO_METRICS,
    "station": STATION_CRITICAL_SCENARIO_METRICS,
}
SCENARIO_LABELS_BY_KIND: dict[str, dict[str, str]] = {
    "dock": SCENARIO_LABELS,
    "battery": BATTERY_SCENARIO_LABELS,
    "vehicle": VEHICLE_SCENARIO_LABELS,
    "station": STATION_SCENARIO_LABELS,
}
