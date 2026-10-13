#!/usr/bin/env python3
"""
Generates a brand-new raw dataset, "multi_station", with the same 5-CSV
schema as data/raw_datasets/normal_operations (which has no generator script
of its own - it was a one-off hand-authored export) but scaled to a real
multi-station network: 26 stations x 15 docks/chargers = 390 docks/chargers,
and a 3,124-battery fleet (120 per station, plus a remainder on the last),
over the same 91-day window (2026-05-12 -> 2026-08-10) the scoring
pipeline's baseline math (60-day baseline + 7-day exclude + 7-day window)
is already tuned against.

Column ranges/distributions below are calibrated against
normal_operations's actual values (see the exploration in-session before
this script was written) - not a byte-for-byte replica of whatever produced
that CSV, just statistically similar synthetic data on the same schema.

Unlike normal_operations (uniformly healthy) or degraded_fleet (one flat
injected pattern), most of the 26 stations here are "normal" but a handful
carry a *baked-in* profile - fully OFFLINE (stopped communicating
entirely, not just degraded - see build_profiles()'s "station_offline"
note for why that needs its own mechanism), dark/offline docks, elevated
charger temperature, declining battery SOH with real bms_fault_code events
(absent from normal_operations entirely), swap failures, or HVAC/alert-heavy
"station performance" issues - so a fresh /demo/reset {"dataset":
"multi_station"} already shows believable variety across every asset type
(station/dock/charger/battery) without needing a manual /demo/inject pass
first.

Usage:
    python3 scripts/generate_multi_station_dataset.py               # full-size, local dev
    python3 scripts/generate_multi_station_dataset.py --cloud        # lighter, for deployment

Two sizes ship from this one script rather than two separate ones:
  - "multi_station" (default): the full 26 x 15 x ~120 / 40-minute-interval
    dataset used throughout local development - see the rest of this
    docstring.
  - "multi_station_cloud" (--cloud): same 26 stations/15 docks/~120
    batteries and same 91-day range (shrinking that would thin out the
    baseline math below 60+7 days - see DEGRADE_WINDOW_DAYS's note), but a
    180-minute telemetry interval instead of 40 - a fraction of the raw
    row count (and therefore memory) at read time, with everything else
    unchanged. Exists because a Railway deployment OOM-killed on the
    full-size dataset at a 1GB memory limit - even after halving in-memory
    footprint via explicit dtypes (ai/ingestion/schemas.py's CSV_DTYPES),
    the raw CSV size plus the transient parsing spike plus the running
    app's own baseline still didn't fit; even the first, milder size
    reduction (90-minute interval) left too little headroom for a second
    reset back-to-back. `data/raw_datasets/multi_station` is excluded from
    the Docker build (.dockerignore) so only the cloud size ever ships in
    a deployed image; local dev keeps the full one.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings  # noqa: E402

STATION_COUNT = 26
DOCKS_PER_STATION = 15
BATTERIES_PER_STATION = 120  # base count - see battery_count_for_station()


def battery_count_for_station(index: int) -> int:
    """120 per station except the last, which absorbs the remainder to hit
    exactly 3,124 total (26 x 120 = 3,120, 4 short) -
    simplest way to land on a specific total that isn't evenly divisible
    by the station count, without an uneven distribution across every
    station."""
    if index == STATION_COUNT - 1:
        return 3124 - BATTERIES_PER_STATION * (STATION_COUNT - 1)
    return BATTERIES_PER_STATION

# Rolling 91-day window: the generator always produces exactly 91 days from
# this anchor (see generate()'s n_steps), so moving DATE_START forward shifts
# the whole window rather than growing it - the latest +15 days dropped
# 2026-05-28..06-11 and added 2026-08-27..09-10, keeping the range at 91 dates
# and the row counts unchanged. Nothing in this script depends on hour-of-day
# or weekday, so a whole-day shift moves timestamps only; the seed (42) and
# every station profile are untouched, and the DEGRADE_WINDOW_DAYS ramp moves
# with the window (now 2026-09-15..09-24).
#
# Keep this anchor at (demo date - 90 days) so the newest row reads as "today"
# in a live demo - every engine derives its `as_of` from the data's own max
# date, never the wall clock, so a stale anchor silently ages the whole story.
DATE_START = pd.Timestamp("2026-07-14 19:00:00")  # window ends 2026-10-13 16:00

# A profile's offsets are only meaningful if they show up as a DEVIATION
# from that asset's own baseline - and compute_baselines() (ai/features/
# baselines.py) excludes only the most recent 7 days by default. Applying a
# profile's offset as a flat constant across the ENTIRE 91-day history (the
# first version of this script did) means the baseline absorbs the offset
# too, so current-vs-baseline lands at ~0 deviation and nothing actually
# registers in health/anomaly/risk scores, no matter how large the offset
# is - confirmed empirically in-session (375/375 docks came back HEALTHY
# even with 4 non-trivial profiles assigned). Every profile-driven
# perturbation below instead ramps 0->1 across only the final
# DEGRADE_WINDOW_DAYS, so the baseline period stays clean/normal and the
# scoring window (compute_latest_window()'s last 7 days) shows the full
# effect - same principle as scripts/generate_degraded_dataset.py's
# ramp_fraction().
DEGRADE_WINDOW_DAYS = 10

FIRMWARE_VERSION = "1.4.2"          # stable charger firmware, most of the fleet
FIRMWARE_BAD = "1.5.0"              # newer OTA rollout with a thermal/efficiency regression
BATTERY_FIRMWARE_VERSION = "2.1.0"
# Fraction of chargers (cross-station, ~12%) that received the bad OTA update,
# and how much it degrades them at full ramp. A charger on FIRMWARE_BAD runs
# hotter and slightly less efficient - enough to register on the charger
# engine's thermal/efficiency dimensions, milder than a "critical" station
# profile. This is deliberately independent of the per-station profiles: even
# a normal station can have a charger or two on the bad firmware, which is what
# makes the version-risk rollup the thing that reveals the common cause.
BAD_FIRMWARE_FRACTION = 0.12
FW_TEMP_BOOST_C = 5.0
FW_EFFICIENCY_PENALTY = 30.0


def _charger_fw_mode(station_id: str, dock_id: str) -> str:
    """Which way a bad-firmware charger fails - thermal / efficiency / fault.
    Spreads the (highest-risk) firmware cohort across all three charger issue
    types so the charger list's first page is varied, not 10/10 thermal.
    Deterministic, so the same charger keeps its mode across regenerations."""
    import hashlib

    h = int(hashlib.md5(f"FWMODE-{station_id}-{dock_id}".encode()).hexdigest()[:8], 16)
    return ("thermal", "efficiency", "fault")[h % 3]


def _charger_on_bad_firmware(station_id: str, dock_id: str) -> bool:
    """Deterministic ~BAD_FIRMWARE_FRACTION of chargers, spread across all
    stations. Stable across regenerations (hashlib, not the salted built-in
    hash()) so the same chargers carry the bad firmware every build."""
    import hashlib

    h = int(hashlib.md5(f"FW-{station_id}-{dock_id}".encode()).hexdigest()[:8], 16)
    return (h % 1000) < int(BAD_FIRMWARE_FRACTION * 1000)
OPERATOR_ID = "OP001"

DEFAULT_STATUS_PROBS = {"CHARGING": 0.6525, "IDLE": 0.2706, "COMPLETED": 0.0409, "FAULT": 0.024, "OFFLINE": 0.0122}

ALERT_EVENT_CODES = {
    "BMS_CELL_IMBALANCE": ("Battery cell voltage imbalance", "E892"),
    "CHG_TEMP_HIGH": ("Charger temperature high", "E872"),
    "BMS_OVERTEMP": ("Battery temperature exceeded threshold", "E205"),
    "COMM_TIMEOUT": ("Charger communication timeout", "E104"),
    "SWAP_MECH_FAULT": ("Swap mechanism fault", "E338"),
}

BMS_FAULT_CODES = ["BMS_CELL_IMBALANCE", "BMS_OVERTEMP", "BMS_COMM_ERROR"]

FAILURE_REASONS = ["COMMUNICATION_ERROR", "DOCK_ERROR", "BATTERY_LOCK_ERROR", "RFID_ERROR"]


# ---------------------------------------------------------------------------
# Per-station profiles - deterministic assignment over the 26 stations so a
# regenerate is reproducible. 12 normal / 1 HVAC-critical / 1 charging-
# critical / 2 fully OFFLINE / 2 CRITICAL / 2 mild degradation /
# 2 connectivity issues / 2 battery issues / 2 station-performance
# issues = 26.
#
# Each station's rng is seeded from rng_master in station-INDEX order,
# independent of its profile (see generate()), and battery ids are handed out
# by index too - so changing which profile an index gets leaves every other
# station's generated rows bit-identical. That is what makes it safe to add a
# profile to an existing dataset without disturbing an established demo
# narrative (e.g. QIS018's throughput story, or BAT02153's).
#
# "hvac_critical" and "charging_critical" exist so the fleet shows three
# DIFFERENT critical root causes rather than three of the same one -
# QIS018 already covers throughput/swap degradation, and station_risk.py's
# four failure categories are throughput / charging / environment /
# reliability. Both follow the same construction rule the injection path uses
# (ai/demo/scenarios.py's STATION_CRITICAL_SCENARIO_METRICS): drive the
# TARGET dimension to ~0, then spill just enough into the other three to
# cross the health<50 line - but spill only through signals that are NOT in
# station_risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY, so the +25 category boost
# stays unique to the intended root cause and `likely_issue` cannot drift.
#
# The "critical" profile deliberately pushes temp/efficiency/connectivity/
# battery signals hard AND simultaneously (not just one lever) - see the
# session's investigation: the health score is a weighted average across
# several dimensions, and even a maxed-out single-lever push leaves other
# dimensions pinned at 100, which structurally caps the overall score well
# above the CRITICAL(<50) line no matter how hard that one lever is pushed.
#
# "station_offline" is a different axis from all the others: those degrade
# how WELL a station is doing while still reporting; this one makes it stop
# reporting at all. get_stations_overview()/get_charger_status() (backend/
# repository.py) both derive "online" from a charger's single LATEST
# reading, not its health score - so status_probs pinned to 100% OFFLINE
# for every charger at the station guarantees that latest reading (and,
# thanks to the same ramp used everywhere else in this file, an increasing
# share of the recent window before it) is OFFLINE, which is what actually
# flips the station's dashboard status - a bad health/risk score alone
# never would.
# ---------------------------------------------------------------------------
def build_profiles(station_ids: list[str]) -> dict[str, dict]:
    profiles: dict[str, dict] = {}
    for i, station_id in enumerate(station_ids):
        if i == 11:
            # Target dimension: environment (.20) - HVAC has lost the room.
            # hvac_temp_offset drives the loud "Station temperature
            # increasing" signal that pins likely_issue to "environment";
            # humidity is its quiet sibling, moved so the whole dimension
            # drops rather than half of it.
            profiles[station_id] = {
                "kind": "hvac_critical",
                "hvac_temp_offset": 14.0,
                "hvac_humidity_offset": 37.0,
                # Spill, all via quiet signals: FAULT rows lift
                # charger_fault_count (charging dim) without touching
                # charging_duration; swap failures lift swap_success_rate
                # (throughput dim). A hot cabinet plausibly causes both.
                "status_probs": {**DEFAULT_STATUS_PROBS, "FAULT": 0.10, "CHARGING": 0.58},
                "swap_failure_rate": 0.45,
                "throughput_multiplier": 0.80,
                # Kept low ON PURPOSE. At 2.0 the reliability dimension fell to
                # ~19 and "reliability" (a 1.0-weight category that also gets a
                # +25 boost from the alert signal) overtook "environment" as
                # likely_issue - measured, not hypothetical. The spill has to be
                # big enough to help cross health<50 and small enough to stay
                # behind the intended root cause.
                "alert_rate_multiplier": 1.15,
                "temp_offset": 3.0,  # ambient heat soaks the chargers too
            }
        elif i == 13:
            # Target dimension: charging (.20) - the charge path itself is
            # failing. charging_duration_multiplier drives the loud "Charging
            # duration increasing" signal that pins likely_issue to
            # "charging_degradation"; FAULT rows move charger_fault_count,
            # the dimension's other half.
            profiles[station_id] = {
                "kind": "charging_critical",
                "charging_duration_multiplier": 1.9,
                "status_probs": {**DEFAULT_STATUS_PROBS, "FAULT": 0.22, "CHARGING": 0.52},
                "temp_offset": 4.0,
                "efficiency_offset": -30.0,
                # Spill. hvac_HUMIDITY only, deliberately not hvac_temperature
                # - temperature is the loud environment signal and would hand
                # "environment" a competing +25.
                "hvac_humidity_offset": 32.0,
                "swap_failure_rate": 0.32,
                "throughput_multiplier": 0.80,
                "alert_rate_multiplier": 1.3,  # see the hvac_critical note above
            }
        elif i in (14, 15):
            profiles[station_id] = {
                "kind": "station_offline",
                "status_probs": {"OFFLINE": 1.0},
                "swap_failure_rate": 0.5,
                "throughput_multiplier": 0.3,
            }
        elif i == 16:
            # Same critical station, but its chargers fail on CONVERSION
            # EFFICIENCY, not heat - low temp_offset, deep efficiency_offset -
            # so the charger list's first page shows "Conversion efficiency
            # loss" alongside the thermal stations. temp_offset only drives
            # charger_temperature (not any station dimension), so the station's
            # own likely_issue is unaffected.
            profiles[station_id] = {
                "kind": "critical_efficiency",
                "temp_offset": 3.0,
                "efficiency_offset": -46.0,
                "status_probs": {
                    "CHARGING": 0.42, "IDLE": 0.20, "COMPLETED": 0.08, "FAULT": 0.27, "OFFLINE": 0.03,
                },
                "degraded_battery_fraction": 0.30,
                "battery_efficiency_penalty": 30.0,
                "bms_fault_rate": 0.12,
                "swap_failure_rate": 0.10,
                "hvac_temp_offset": 8.0,
                "hvac_humidity_offset": 14.0,
                "alert_rate_multiplier": 3.0,
                "throughput_multiplier": 0.45,
            }
        elif i == 17:
            profiles[station_id] = {
                "kind": "critical",
                "temp_offset": 4.0,
                "efficiency_offset": -26.0,
                "status_probs": {
                    "CHARGING": 0.42, "IDLE": 0.20, "COMPLETED": 0.08, "FAULT": 0.27, "OFFLINE": 0.03,
                },
                "degraded_battery_fraction": 0.30,
                "battery_efficiency_penalty": 30.0,
                "bms_fault_rate": 0.12,
                "swap_failure_rate": 0.10,
                "hvac_temp_offset": 8.0,
                "hvac_humidity_offset": 14.0,
                "alert_rate_multiplier": 3.0,
                "throughput_multiplier": 0.45,
            }
        elif i in (18, 19):
            profiles[station_id] = {
                "kind": "mild_degradation",
                "temp_offset": 4.0,
                "efficiency_offset": -14.0,
                "status_probs": {**DEFAULT_STATUS_PROBS, "FAULT": 0.07, "CHARGING": 0.60},
            }
        elif i in (20, 21):
            profiles[station_id] = {
                "kind": "connectivity_issues",
                "dark_dock_fraction": 0.2,
                "status_probs": {**DEFAULT_STATUS_PROBS, "OFFLINE": 0.10, "FAULT": 0.05, "CHARGING": 0.55},
                "swap_failure_rate": 0.06,
            }
        elif i in (22, 23):
            profiles[station_id] = {
                "kind": "battery_issues",
                "degraded_battery_fraction": 0.25,
                "bms_fault_rate": 0.03,
            }
        elif i in (24, 25):
            profiles[station_id] = {
                "kind": "station_performance",
                "hvac_temp_offset": 6.0,
                "hvac_humidity_offset": 12.0,
                "alert_rate_multiplier": 2.5,
                "swap_failure_rate": 0.04,
                "throughput_multiplier": 0.6,
            }
        else:
            profiles[station_id] = {"kind": "normal"}
    return profiles


def clip(arr, low, high):
    return np.clip(arr, low, high)


def ramp_fraction(timestamps, window_end: pd.Timestamp, window_days: int = DEGRADE_WINDOW_DAYS) -> np.ndarray:
    """0 before the final `window_days` (measured back from the dataset's
    true end, `window_end` - always pass the global end, not
    `timestamps.max()` of whatever subset is on hand, or a sparse subset
    like swap events could compute a slightly-earlier apparent "end" and
    silently shrink the window), linear 0->1 across them - see
    DEGRADE_WINDOW_DAYS's module-level note for why this matters."""
    ts = pd.DatetimeIndex(pd.to_datetime(timestamps))
    window_start = window_end - pd.Timedelta(days=window_days)
    elapsed = (ts - window_start).total_seconds()
    span = pd.Timedelta(days=window_days).total_seconds()
    return np.clip(elapsed / span, 0.0, 1.0)


def generate_station_dock_master(station_id: str, dock_ids: list[str], charger_ids: list[str]) -> pd.DataFrame:
    rows = []
    for i, (dock_id, charger_id) in enumerate(zip(dock_ids, charger_ids)):
        rows.append(
            {
                "station_id": station_id,
                "dock_id": dock_id,
                "row_number": (i // 5) + 1,
                "dock_position": (i % 5) + 1,
                "charger_id": charger_id,
                "dock_status": "ACTIVE",
            }
        )
    return pd.DataFrame(rows)


def generate_charger_and_battery(
    station_id: str,
    dock_ids: list[str],
    charger_ids: list[str],
    battery_ids: np.ndarray,
    timestamps: pd.DatetimeIndex,
    profile: dict,
    rng: np.random.Generator,
    window_end: pd.Timestamp,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    n_steps = len(timestamps)
    n_docks = len(dock_ids)
    ramp = ramp_fraction(timestamps, window_end)  # 0 outside the recent window, 0->1 within it

    dark_dock_fraction = profile.get("dark_dock_fraction", 0.0)
    n_dark = int(round(dark_dock_fraction * n_docks))
    dark_indices = set(rng.choice(n_docks, size=n_dark, replace=False)) if n_dark else set()

    default_statuses = np.array(list(DEFAULT_STATUS_PROBS.keys()))
    default_probs = np.array(list(DEFAULT_STATUS_PROBS.values()))
    default_probs = default_probs / default_probs.sum()
    profile_status_probs = profile.get("status_probs")
    if profile_status_probs is not None:
        degraded_statuses = np.array(list(profile_status_probs.keys()))
        degraded_probs = np.array(list(profile_status_probs.values()))
        degraded_probs = degraded_probs / degraded_probs.sum()

    temp_offset = profile.get("temp_offset", 0.0)
    efficiency_offset = profile.get("efficiency_offset", 0.0)

    degraded_fraction = profile.get("degraded_battery_fraction", 0.0)
    n_degraded = int(round(degraded_fraction * len(battery_ids)))
    degraded_batteries = set(rng.choice(battery_ids, size=n_degraded, replace=False)) if n_degraded else set()
    # Give each degraded battery a PRIMARY failure mode, so the fleet's
    # likely-issue mix is varied instead of every degraded pack reading as the
    # same issue (the top of the battery list was 10/10 "Cell voltage
    # imbalance"). The mode's own dimension gets the full penalty below; the
    # others get a mild bump, so the pack is realistically degraded but one
    # issue clearly leads. Modes map 1:1 to ai/engines/battery_risk.py's
    # categories: thermal / cell_imbalance / capacity / charging / operational.
    _BATTERY_MODES = ("thermal", "cell_imbalance", "capacity", "charging", "operational")
    battery_mode = {b: _BATTERY_MODES[i % len(_BATTERY_MODES)] for i, b in enumerate(sorted(degraded_batteries))}
    bms_fault_rate = profile.get("bms_fault_rate", 0.0)
    # Additional efficiency hit on top of the station-wide efficiency_offset,
    # applied only to a degraded battery's OWN charging sessions (wherever
    # they happen) - crashes the battery health engine's charging_electrical
    # dimension (efficiency_mean, sourced from charger_data filtered by
    # battery_id - see ai/features/battery_engineering.py) specifically for
    # that battery, rather than diluting it station-wide.
    battery_efficiency_penalty = profile.get("battery_efficiency_penalty", 0.0)

    charger_chunks: list[pd.DataFrame] = []
    battery_chunks: list[pd.DataFrame] = []

    for d_idx, (dock_id, charger_id) in enumerate(zip(dock_ids, charger_ids)):
        if d_idx in dark_indices:
            continue

        if profile_status_probs is not None:
            # Blend default and degraded status mixes by `ramp`, per row -
            # early in the window a row is very unlikely to draw from the
            # degraded mix, by the window's end it almost always does. Two
            # separate categorical draws + a select, rather than
            # interpolating the probability vector itself (simpler, and
            # produces the same "gradually more likely to be broken" story).
            use_degraded = rng.random(n_steps) < ramp
            status = np.where(
                use_degraded,
                rng.choice(degraded_statuses, size=n_steps, p=degraded_probs),
                rng.choice(default_statuses, size=n_steps, p=default_probs),
            )
        else:
            status = rng.choice(default_statuses, size=n_steps, p=default_probs)
        is_active = np.isin(status, ["CHARGING", "COMPLETED"])
        is_fault = status == "FAULT"
        is_offline = status == "OFFLINE"

        battery_id = rng.choice(battery_ids, size=n_steps)
        is_degraded_batt = np.array([b in degraded_batteries for b in battery_id])
        _bmode = np.array([battery_mode.get(b, "") for b in battery_id])
        m_thermal, m_cell, m_capacity = _bmode == "thermal", _bmode == "cell_imbalance", _bmode == "capacity"
        m_charging, m_operational = _bmode == "charging", _bmode == "operational"

        # --- charger_data ---
        input_voltage = clip(rng.normal(230.0, 2.5, n_steps), 220, 245)
        input_current = np.where(is_active, clip(rng.normal(13.0, 2.5, n_steps), 6, 20), 0.0)
        input_current = np.where(is_fault, clip(rng.normal(9.0, 2.0, n_steps), 4, 15), input_current)
        input_power = input_voltage * input_current / 1000.0

        output_voltage = np.where(is_active | is_fault, clip(rng.normal(54.0, 3.0, n_steps), 45, 59), 0.0)
        output_current = np.where(is_active, clip(rng.normal(54.0, 5.0, n_steps), 35, 68), 0.0)
        output_current = np.where(is_fault, clip(rng.normal(40.0, 5.0, n_steps), 20, 55), output_current)
        # Charging-mode battery: inject output-current instability so the
        # battery charging_electrical dimension (output_current_std) reacts,
        # lifting "Charging / current anomaly" batteries into the top of the
        # list rather than lagging behind the other modes.
        output_current = np.where(
            m_charging & is_active,
            clip(output_current + rng.normal(0.0, 18.0, n_steps) * ramp, 15, 80),
            output_current,
        )
        output_power = output_voltage * output_current / 1000.0

        row_efficiency_offset = efficiency_offset * ramp
        efficiency = np.where(
            is_active,
            clip(rng.normal(96.2 + row_efficiency_offset, 1.1, n_steps), 80, 99),
            0.0,
        )
        efficiency = np.where(
            is_fault, clip(rng.normal(87.4 + row_efficiency_offset, 3.6, n_steps), 65, 94), efficiency
        )
        _eff_pen = np.where(m_charging, battery_efficiency_penalty * 4.6, battery_efficiency_penalty * 0.2)
        efficiency = np.where(
            is_degraded_batt & is_active,
            clip(efficiency - _eff_pen * ramp, 40.0, 99.0),
            efficiency,
        )

        row_temp_offset = temp_offset * ramp
        charger_temp = np.where(
            is_active,
            clip(rng.normal(41.4 + row_temp_offset, 2.0, n_steps), 25, 65),
            clip(rng.normal(28.0 + row_temp_offset * 0.3, 1.5, n_steps), 20, 40),
        )
        charger_temp = np.where(
            is_fault, clip(rng.normal(51.2 + row_temp_offset, 3.5, n_steps), 40, 75), charger_temp
        )

        ambient_temp = clip(rng.normal(27.0, 3.0, n_steps), 18, 38)
        soc = clip(rng.uniform(10, 100, n_steps), 5, 100)
        duration = rng.integers(200, 4400, n_steps).astype(float)
        # "Charging duration increasing" (requirements §6.4) is the ONE station
        # signal this generator previously had no lever for - duration was
        # drawn as flat uniform noise for every station, so every station's
        # charging_duration_mean sat at the same ~2300s with a tiny std and
        # ai/engines/station_anomaly.py's charging-duration check could never
        # fire from generated data. Ramped like every other degradation here
        # (see DEGRADE_WINDOW_DAYS) so it reads as a recent deviation rather
        # than a permanently slower station that the baseline would absorb.
        duration_mult = profile.get("charging_duration_multiplier", 1.0)
        if duration_mult > 1.0:
            duration = duration * (1.0 + (duration_mult - 1.0) * ramp)
        energy = output_power * duration / 3600.0

        # Bad-firmware regression (cross-station cohort). Ramped over the same
        # recent window as everything else, since the OTA rollout is recent and
        # symptoms begin after it - so it shows against the charger's own clean
        # baseline instead of being absorbed into it.
        charger_firmware = FIRMWARE_VERSION
        fw_comm_fault = np.zeros(n_steps, dtype=bool)
        if _charger_on_bad_firmware(station_id, dock_id):
            charger_firmware = FIRMWARE_BAD
            fw_mode = _charger_fw_mode(station_id, dock_id)
            # The mode's own dimension gets the full regression; the others a
            # quarter, so the charger is realistically degraded but one issue
            # leads its likely-issue attribution.
            temp_boost = FW_TEMP_BOOST_C if fw_mode == "thermal" else FW_TEMP_BOOST_C * 0.25
            eff_pen = FW_EFFICIENCY_PENALTY if fw_mode == "efficiency" else FW_EFFICIENCY_PENALTY * 0.25
            charger_temp = np.where(
                is_active | is_fault, clip(charger_temp + temp_boost * ramp, 25, 78), charger_temp
            )
            efficiency = np.where(
                is_active | is_fault, clip(efficiency - eff_pen * ramp, 40.0, 99.0), efficiency
            )
            if fw_mode == "fault":
                # A comms/availability regression: the unit drops offline and
                # throws communication faults - the charger availability
                # dimension (offline_rate + fault_count), i.e. "Charger fault /
                # connectivity risk".
                fw_comm_fault = rng.random(n_steps) < 0.55 * ramp
                is_offline = is_offline | fw_comm_fault

        comm_status = np.where(is_offline, "OFFLINE", "ONLINE")
        fault_code = np.where(
            is_fault, "CHG_TEMP_HIGH", np.where(fw_comm_fault, "COMM_TIMEOUT", "")
        )
        session_id = [f"CS{int(ts.timestamp())}{dock_id}" for ts in timestamps]

        charger_chunks.append(
            pd.DataFrame(
                {
                    "timestamp": timestamps,
                    "station_id": station_id,
                    "dock_id": dock_id,
                    "charger_id": charger_id,
                    "battery_id": battery_id,
                    "charger_status": status,
                    "input_voltage_v": input_voltage.round(2),
                    "input_current_a": input_current.round(2),
                    "input_power_kw": input_power.round(3),
                    "output_voltage_v": output_voltage.round(2),
                    "output_current_a": output_current.round(2),
                    "output_power_kw": output_power.round(3),
                    "efficiency_percent": efficiency.round(2),
                    "charger_temperature_c": charger_temp.round(1),
                    "ambient_temperature_c": ambient_temp.round(1),
                    "charging_soc_percent": soc.round(1),
                    "charging_target_soc_percent": 100.0,
                    "charging_session_id": session_id,
                    "energy_delivered_kwh": energy.round(3),
                    "charging_duration_sec": duration.astype(int),
                    "fault_code": fault_code,
                    "communication_status": comm_status,
                    "firmware_version": charger_firmware,
                }
            )
        )

        # --- battery_data (companion row, same timestamp/dock/battery) ---
        battery_status = np.where(is_active, "CHARGING", "AVAILABLE")
        current_a = np.where(is_active, clip(rng.normal(53.3, 6.0, n_steps), 30, 70), clip(rng.normal(-15.0, 4.0, n_steps), -30, -2))

        # All degraded-battery perturbations below scale with `ramp`, not a
        # flat per-row draw - see DEGRADE_WINDOW_DAYS's module-level note:
        # a battery's own baseline is computed from ITS OWN earlier history,
        # so a constant offset applied from day 1 would just get absorbed
        # into that baseline and never show up as a deviation.
        soh_drop = ramp * np.where(m_capacity, rng.uniform(14.0, 22.0, n_steps), 0.0)
        soh = clip(rng.normal(95.4, 2.6, n_steps) - soh_drop, 60.0, 99.3)

        batt_temp_base = np.where(is_active, 32.8, 27.0) + ramp * np.where(
            m_thermal, rng.uniform(25.0, 34.0, n_steps),
            np.where(
                m_charging | m_operational, rng.uniform(15.0, 21.0, n_steps),
                np.where(is_degraded_batt, rng.uniform(7.0, 11.0, n_steps), 0.0),
            ),
        )
        batt_temp_avg = clip(rng.normal(batt_temp_base, 1.5), 20, 65)
        batt_temp_min = clip(batt_temp_avg - rng.uniform(1.5, 3.5, n_steps), 15, 60)
        batt_temp_max = clip(batt_temp_avg + rng.uniform(1.5, 3.5, n_steps), 22, 70)

        cell_delta = clip(
            rng.normal(0.05, 0.024, n_steps) + ramp * np.where(
m_cell, rng.uniform(0.16, 0.26, n_steps), 0.0),
            0.01,
            0.5,
        )
        cell_min = clip(rng.normal(3.62, 0.02, n_steps), 3.4, 3.75)
        cell_max = cell_min + cell_delta

        row_order = np.arange(n_steps)
        cycle_count = (88 + row_order * 0.11).astype(int)
        charge_count = (cycle_count * 1.2).astype(int)
        discharge_count = (cycle_count * 1.1).astype(int)
        total_charged = (row_order * 0.05 + rng.uniform(0, 0.3, n_steps)).round(2)
        total_discharged = (row_order * 0.045 + rng.uniform(0, 0.3, n_steps)).round(2)

        _bms_rate = np.where(m_operational, bms_fault_rate * 22.0, bms_fault_rate * 0.2)
        has_bms_fault = is_degraded_batt & (rng.random(n_steps) < _bms_rate * ramp)
        bms_status = np.where(has_bms_fault, "FAULT", "NORMAL")
        bms_fault_code = np.where(has_bms_fault, rng.choice(BMS_FAULT_CODES, size=n_steps), "")

        last_swap = timestamps - pd.to_timedelta(rng.integers(1, 72, n_steps), unit="h")

        battery_chunks.append(
            pd.DataFrame(
                {
                    "timestamp": timestamps,
                    "station_id": station_id,
                    "battery_id": battery_id,
                    "dock_id": dock_id,
                    "battery_status": battery_status,
                    "soc_percent": soc.round(1),
                    "soh_percent": soh.round(2),
                    "voltage_v": output_voltage.round(2),
                    "current_a": current_a.round(2),
                    "temperature_min_c": batt_temp_min.round(1),
                    "temperature_max_c": batt_temp_max.round(1),
                    "temperature_avg_c": batt_temp_avg.round(1),
                    "cell_voltage_min_v": cell_min.round(3),
                    "cell_voltage_max_v": cell_max.round(3),
                    "cell_voltage_delta_v": cell_delta.round(3),
                    "cycle_count": cycle_count,
                    "charge_count": charge_count,
                    "discharge_count": discharge_count,
                    "total_energy_charged_kwh": total_charged,
                    "total_energy_discharged_kwh": total_discharged,
                    "charging_duration_sec": duration.astype(int),
                    "last_charge_timestamp": pd.NaT,
                    "last_swap_timestamp": last_swap,
                    "bms_status": bms_status,
                    "bms_fault_code": bms_fault_code,
                    "battery_firmware_version": BATTERY_FIRMWARE_VERSION,
                }
            )
        )

    charger_df = pd.concat(charger_chunks, ignore_index=True) if charger_chunks else pd.DataFrame()
    battery_df = pd.concat(battery_chunks, ignore_index=True) if battery_chunks else pd.DataFrame()

    for df in (charger_df, battery_df):
        if not df.empty:
            df.replace("", np.nan, inplace=True)

    return charger_df, battery_df


def generate_swap_records(
    station_id: str,
    dock_ids: list[str],
    charger_ids: list[str],
    battery_ids: np.ndarray,
    profile: dict,
    rng: np.random.Generator,
    window_end: pd.Timestamp,
) -> pd.DataFrame:
    # Throughput itself (swap COUNT) is a station-level feature
    # (ai/features/station_engineering.py's swap_count) baselined the same
    # way - a flat reduced swaps_per_day for the whole 91 days would again
    # get absorbed into the baseline. Generate the FULL normal volume, then
    # thin out only the swaps that fall inside the recent degrade window,
    # so the drop is a real recent deviation, not a permanent lower rate.
    throughput_mult = profile.get("throughput_multiplier", 1.0)
    n_swaps = int(round(39.3 * 91))

    start = DATE_START + pd.to_timedelta(rng.uniform(0, 91 * 24 * 60, n_swaps), unit="m")
    ramp = ramp_fraction(start, window_end)

    if throughput_mult < 1.0:
        # Drop rate scales with `ramp` (0 outside the window, up to
        # (1-throughput_mult) at the very end) rather than a flat
        # per-swap coin-flip across the whole history.
        drop_prob = (1.0 - throughput_mult) * ramp
        keep = rng.random(n_swaps) >= drop_prob
        start = start[keep]
        ramp = ramp[keep]
        n_swaps = len(start)

    start = start.sort_values()
    ramp = ramp_fraction(start, window_end)  # recompute in the now-sorted order
    duration = rng.integers(120, 336, n_swaps)
    end = start + pd.to_timedelta(duration, unit="s")

    incoming_battery = rng.choice(battery_ids, size=n_swaps)
    released_battery = rng.choice(battery_ids, size=n_swaps)
    dock_pairs = rng.integers(0, len(dock_ids), size=(n_swaps, 2))

    base_failure_rate, base_cancel_rate = 0.0086, 0.0111
    extra_failure_rate = profile.get("swap_failure_rate", 0.0)
    failure_rate = base_failure_rate + extra_failure_rate * ramp
    roll = rng.random(n_swaps)
    swap_status = np.where(
        roll < base_cancel_rate, "CANCELLED", np.where(roll < base_cancel_rate + failure_rate, "FAILED", "SUCCESS")
    )
    failure_reason = np.where(swap_status == "FAILED", rng.choice(FAILURE_REASONS, size=n_swaps), "")

    incoming_soc = clip(rng.normal(20.1, 7.0, n_swaps), 5, 45)
    incoming_voltage = clip(rng.normal(48.8, 1.0, n_swaps), 45, 51)
    incoming_temp = clip(rng.normal(30.0, 4.0, n_swaps), 20, 45)
    released_soc = clip(rng.normal(97.0, 1.5, n_swaps), 92, 100)
    released_voltage = clip(rng.normal(57.5, 0.7, n_swaps), 55, 59)
    released_temp = clip(rng.normal(29.0, 3.0, n_swaps), 20, 40)

    vehicle_n = rng.integers(1, 121, size=n_swaps)
    df = pd.DataFrame(
        {
            "swap_id": [f"SWP-{station_id}-{i:06d}" for i in range(1, n_swaps + 1)],
            "timestamp_start": start,
            "timestamp_end": end,
            "station_id": station_id,
            "vehicle_id": [f"VEH-{station_id}-{n:03d}" for n in vehicle_n],
            "rfid_id": [f"RFID-{station_id}-{n:03d}" for n in vehicle_n],
            "incoming_battery_id": incoming_battery,
            "incoming_battery_soc": incoming_soc.round(1),
            "incoming_battery_voltage": incoming_voltage.round(2),
            "incoming_battery_temperature": incoming_temp.round(1),
            "accepted_dock_id": [dock_ids[i] for i in dock_pairs[:, 0]],
            "accepted_charger_id": [charger_ids[i] for i in dock_pairs[:, 0]],
            "released_battery_id": released_battery,
            "released_battery_soc": released_soc.round(1),
            "released_battery_voltage": released_voltage.round(2),
            "released_battery_temperature": released_temp.round(1),
            "released_dock_id": [dock_ids[i] for i in dock_pairs[:, 1]],
            "released_charger_id": [charger_ids[i] for i in dock_pairs[:, 1]],
            "swap_duration_sec": duration,
            "swap_status": swap_status,
            "failure_reason": failure_reason,
            "operator_id": OPERATOR_ID,
        }
    )
    df.replace("", np.nan, inplace=True)
    return df.sort_values("timestamp_start").reset_index(drop=True)


def generate_peripheral_data(
    station_id: str,
    dock_ids: list[str],
    profile: dict,
    rng: np.random.Generator,
    window_end: pd.Timestamp,
) -> pd.DataFrame:
    alert_mult = profile.get("alert_rate_multiplier", 1.0)
    hvac_temp_offset = profile.get("hvac_temp_offset", 0.0)
    hvac_humidity_offset = profile.get("hvac_humidity_offset", 0.0)

    n_hvac = int(round(1921 * (0.5 if profile.get("kind") == "connectivity_issues" else 1.0)))
    n_door = int(round(1302 * (0.5 if profile.get("kind") == "connectivity_issues" else 1.0)))
    n_alert = 777  # baseline rate - unaffected by alert_mult, see extra_alert below

    minutes_range = 91 * 24 * 60
    rows = []

    hvac_params = rng.choice(["fan_speed", "compressor_status", "humidity", "temperature"], size=n_hvac, p=[0.257, 0.252, 0.246, 0.245])
    hvac_ts = DATE_START + pd.to_timedelta(rng.uniform(0, minutes_range, n_hvac), unit="m")
    # HVAC offsets ramp with how recent the reading is - see
    # DEGRADE_WINDOW_DAYS's module-level note.
    hvac_ramp = ramp_fraction(hvac_ts, window_end)
    for param, ts, r in zip(hvac_params, hvac_ts, hvac_ramp):
        if param == "fan_speed":
            value, unit = round(float(clip(rng.normal(64.5, 14.4), 20, 100)), 0), None
        elif param == "compressor_status":
            value, unit = rng.choice(["ON", "OFF"]), None
        elif param == "humidity":
            value, unit = round(float(clip(rng.normal(58.0 + hvac_humidity_offset * r, 9.8), 20, 95)), 1), "%"
        else:
            value, unit = round(float(clip(rng.normal(27.8 + hvac_temp_offset * r, 3.0), 18, 42)), 1), "C"
        rows.append(
            {
                "timestamp": ts, "station_id": station_id, "peripheral_type": "HVAC", "peripheral_id": "HVAC001",
                "dock_id": np.nan, "parameter": param, "value": value, "unit": unit,
                "status": "ON", "severity": "INFO", "event_code": np.nan, "description": "Station " + param.replace("_", " "),
            }
        )

    door_ts = DATE_START + pd.to_timedelta(rng.uniform(0, minutes_range, n_door), unit="m")
    door_dock = rng.choice(dock_ids, size=n_door)
    door_state = rng.choice(["OPEN", "CLOSED"], size=n_door)
    for ts, dock_id, state in zip(door_ts, door_dock, door_state):
        rows.append(
            {
                "timestamp": ts, "station_id": station_id, "peripheral_type": "DOOR", "peripheral_id": f"DOOR{dock_id[1:]}",
                "dock_id": dock_id, "parameter": "door_status", "value": state, "unit": np.nan,
                "status": state, "severity": "INFO", "event_code": np.nan, "description": f"{dock_id} door state",
            }
        )

    # Baseline-rate alerts spread across the whole 91 days (same as always -
    # this is the "normal background noise" every station has, healthy or
    # not). alert_mult adds EXTRA alerts concentrated only inside the recent
    # degrade window - a flat multiplier applied to alerts spread evenly
    # across all 91 days would (like everything else in this file) mostly
    # get absorbed into the baseline instead of showing up as a deviation.
    n_extra = max(0, int(round(777 * (alert_mult - 1.0)))) if alert_mult > 1.0 else 0
    extra_ts = window_end - pd.to_timedelta(rng.uniform(0, DEGRADE_WINDOW_DAYS * 24 * 60, n_extra), unit="m")
    alert_ts = DATE_START + pd.to_timedelta(rng.uniform(0, minutes_range, n_alert), unit="m")
    all_alert_ts = np.concatenate([alert_ts.to_numpy(), extra_ts.to_numpy()]) if n_extra else alert_ts.to_numpy()
    n_total_alert = len(all_alert_ts)

    alert_dock = rng.choice(dock_ids, size=n_total_alert)
    alert_codes = list(ALERT_EVENT_CODES.keys())
    alert_choice = rng.choice(alert_codes, size=n_total_alert)
    # Extra (recent-window) alerts skew more CRITICAL than baseline noise.
    severity = np.concatenate(
        [
            rng.choice(["WARNING", "CRITICAL"], size=len(alert_ts), p=[0.654, 0.346]),
            rng.choice(["WARNING", "CRITICAL"], size=n_extra, p=[0.35, 0.65]) if n_extra else np.array([]),
        ]
    )
    status = rng.choice(["ACTIVE", "CLEARED"], size=n_total_alert, p=[0.505, 0.495])
    for i, (ts, dock_id, code, sev, st) in enumerate(zip(all_alert_ts, alert_dock, alert_choice, severity, status), start=1):
        description, event_code = ALERT_EVENT_CODES[code]
        rows.append(
            {
                "timestamp": ts, "station_id": station_id, "peripheral_type": "ALERT", "peripheral_id": f"ALERT{i:04d}",
                "dock_id": dock_id, "parameter": "fault_code", "value": code, "unit": np.nan,
                "status": st, "severity": sev, "event_code": event_code, "description": description,
            }
        )

    df = pd.DataFrame(rows)
    return df.sort_values("timestamp").reset_index(drop=True)


def add_field_heartbeats(battery_data: pd.DataFrame, timestamps: pd.DatetimeIndex) -> pd.DataFrame:
    """One daily reading per battery on the days it was never in a dock.

    battery_data is DOCK-shaped: generate_charger_and_battery() emits a row per
    dock per timestep carrying whichever pack is sitting in it. With 3,124 packs
    across 390 docks a battery is docked roughly 12% of the time, so 38% of all
    battery-days had no reading at all and any per-battery trend chart came back
    full of holes.

    That is not wrong as a model of a CHARGER feed - a dock genuinely cannot see
    a pack that is out on a vehicle. It is wrong as a model of a SMART battery,
    which is what this platform is built around: the pack has its own BMS and
    reports over the vehicle's telematics link exactly as the 2W EV asset does.
    So the gap is filled with a once-a-day field heartbeat rather than by
    interpolating the charts downstream, which would invent readings the data
    never contained.

    Each synthetic row is derived from that battery's OWN nearest docked
    reading, carried forward then backward within the battery. That matters:
    a thermally-degraded pack has to keep reading hot while it is away, and a
    pack losing capacity has to keep its depressed SOH. Deriving from the fleet
    instead would quietly launder every injected fault out of the gaps.

    Values are set to a discharging state - negative current, SOC drawn down,
    no dock - because that is what the pack is doing while it is out.
    """
    dates = pd.DatetimeIndex(sorted(pd.DatetimeIndex(timestamps).normalize().unique()))
    battery_ids = np.sort(battery_data["battery_id"].unique())

    df = battery_data.copy()
    df["_date"] = df["timestamp"].dt.normalize()
    # One representative docked reading per battery-day: the last of that day,
    # so a pack that arrived mid-day carries its settled state rather than the
    # moment it was plugged in.
    rep = (
        df.sort_values("timestamp")
        .groupby(["battery_id", "_date"], as_index=False)
        .last()
        .set_index(["battery_id", "_date"])
    )

    full = pd.MultiIndex.from_product([battery_ids, dates], names=["battery_id", "_date"])
    missing = full.difference(rep.index)
    if missing.empty:
        return battery_data

    # Carry each battery's own state across its gaps, forward first then
    # backward so a pack whose first days are a gap still gets its own values.
    filled = rep.reindex(full).groupby(level="battery_id").ffill().groupby(level="battery_id").bfill()
    synth = filled.loc[missing].reset_index()

    rng = np.random.default_rng(4242)
    n = len(synth)

    # Midday stamp: unambiguous as a daily heartbeat rather than a dock reading.
    synth["timestamp"] = synth["_date"] + pd.Timedelta(hours=12)
    synth["dock_id"] = pd.NA  # not in a dock - that is the whole point
    synth["battery_status"] = "IN_USE"
    synth["charging_duration_sec"] = 0

    # Out on a vehicle: drawing down, not charging.
    soc = synth["soc_percent"].astype(float).to_numpy()
    synth["soc_percent"] = np.clip(soc - rng.uniform(8.0, 34.0, n), 6.0, 97.0).round(1)
    synth["current_a"] = np.clip(rng.normal(-18.0, 5.0, n), -34.0, -3.0).round(2)
    synth["voltage_v"] = (48.0 + synth["soc_percent"].to_numpy() / 100.0 * 10.5 + rng.normal(0, 0.25, n)).round(2)

    # In use runs warmer than sitting on a dock but cooler than charging. The
    # battery's own offset is preserved, so a thermal fault stays a thermal fault.
    bump = rng.uniform(1.0, 3.2, n)
    for col in ("temperature_avg_c", "temperature_min_c", "temperature_max_c"):
        synth[col] = (synth[col].astype(float).to_numpy() + bump).round(1)

    synth = synth.drop(columns=["_date"])[battery_data.columns]
    out = pd.concat([battery_data, synth], ignore_index=True)
    return out.sort_values(["timestamp", "station_id", "battery_id"]).reset_index(drop=True)


def generate(dataset_name: str, step_minutes: int) -> None:
    n_steps = int(round(91 * 24 * 60 / step_minutes))  # 91-day range, fixed - see module docstring
    rng_master = np.random.default_rng(42)
    station_ids = [f"QIS{str(i + 1).zfill(3)}" for i in range(STATION_COUNT)]
    profiles = build_profiles(station_ids)
    timestamps = DATE_START + pd.to_timedelta(np.arange(n_steps) * step_minutes, unit="m")
    window_end = timestamps.max()

    all_dock_master, all_charger, all_battery, all_swap, all_peripheral = [], [], [], [], []
    global_battery_counter = 1

    for station_index, station_id in enumerate(station_ids):
        profile = profiles[station_id]
        rng = np.random.default_rng(rng_master.integers(0, 2**32 - 1))
        battery_count = battery_count_for_station(station_index)

        dock_ids = [f"D{str(i + 1).zfill(2)}" for i in range(DOCKS_PER_STATION)]
        charger_ids = [f"CHG{str(i + 1).zfill(2)}" for i in range(DOCKS_PER_STATION)]
        battery_ids = np.array(
            [f"BAT{str(n).zfill(5)}" for n in range(global_battery_counter, global_battery_counter + battery_count)]
        )
        global_battery_counter += battery_count

        all_dock_master.append(generate_station_dock_master(station_id, dock_ids, charger_ids))

        charger_df, battery_df = generate_charger_and_battery(
            station_id, dock_ids, charger_ids, battery_ids, timestamps, profile, rng, window_end
        )
        all_charger.append(charger_df)
        all_battery.append(battery_df)

        all_swap.append(
            generate_swap_records(station_id, dock_ids, charger_ids, battery_ids, profile, rng, window_end)
        )
        all_peripheral.append(generate_peripheral_data(station_id, dock_ids, profile, rng, window_end))

        print(f"  {station_id}: profile={profile['kind']}, charger_rows={len(charger_df)}, swaps={len(all_swap[-1])}")

    station_dock_master = pd.concat(all_dock_master, ignore_index=True)
    charger_data = pd.concat(all_charger, ignore_index=True)
    battery_data = pd.concat(all_battery, ignore_index=True)
    # Fill the days a pack spent away from any dock - see add_field_heartbeats().
    before = len(battery_data)
    battery_data = add_field_heartbeats(battery_data, timestamps)
    print(f"  battery field heartbeats: +{len(battery_data) - before:,} rows "
          f"({before:,} docked -> {len(battery_data):,} total)")
    swap_records = pd.concat(all_swap, ignore_index=True)
    peripheral_data = pd.concat(all_peripheral, ignore_index=True)

    out_dir = settings.datasets_dir / dataset_name
    out_dir.mkdir(parents=True, exist_ok=True)

    station_dock_master.to_csv(out_dir / "station_dock_master.csv.gz", index=False)
    charger_data.to_csv(out_dir / "charger_data.csv.gz", index=False)
    battery_data.to_csv(out_dir / "battery_data.csv.gz", index=False)
    swap_records.to_csv(out_dir / "swap_records.csv.gz", index=False)
    peripheral_data.to_csv(out_dir / "peripheral_data.csv.gz", index=False)

    summary = pd.DataFrame(
        [
            {"file": "station_dock_master.csv", "rows": len(station_dock_master), "purpose": "Physical station/dock/charger master data"},
            {"file": "swap_records.csv", "rows": len(swap_records), "purpose": "One row per battery swap"},
            {"file": "charger_data.csv", "rows": len(charger_data), "purpose": "Charger time-series telemetry"},
            {"file": "battery_data.csv", "rows": len(battery_data), "purpose": "Battery/BMS time-series telemetry"},
            {"file": "peripheral_data.csv", "rows": len(peripheral_data), "purpose": "HVAC, door and alert events/telemetry"},
        ]
    )
    summary.to_csv(out_dir / "dataset_summary.csv", index=False)

    total_mb = sum((out_dir / f).stat().st_size for f in ["station_dock_master.csv.gz", "charger_data.csv.gz", "battery_data.csv.gz", "swap_records.csv.gz", "peripheral_data.csv.gz"]) / 1024**2

    print(f"\nWrote dataset '{dataset_name}' to {out_dir} ({total_mb:.0f} MB raw CSV)")
    print(summary.to_string(index=False))
    print(f"\nStations: {STATION_COUNT}, docks/chargers: {STATION_COUNT * DOCKS_PER_STATION}, "
          f"batteries: {global_battery_counter - 1}, telemetry interval: {step_minutes}min")
    print(f"\nSelect it via: POST /demo/reset {{\"dataset\": \"{dataset_name}\"}}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--cloud",
        action="store_true",
        help="Generate the lighter 'multi_station_cloud' variant (90-minute interval) instead of the full-size local 'multi_station' dataset.",
    )
    args = parser.parse_args()

    if args.cloud:
        # 90-minute interval measured at ~823MB peak RSS on a 1GB Railway
        # container (80%) - reliable for exactly one reset, but left no
        # margin for a second one back-to-back (glibc doesn't release freed
        # arenas between requests - see ai/demo/orchestration.py's
        # _release_memory_to_os()) or for the container's own restart/
        # warmup overhead. 180 minutes instead targets well under half the
        # limit, with real headroom.
        generate("multi_station_cloud", step_minutes=180)
    else:
        generate("multi_station", step_minutes=40)


if __name__ == "__main__":
    main()
