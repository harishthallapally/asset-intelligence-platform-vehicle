#!/usr/bin/env python3
"""
Standalone chargers - charger units that belong to no swap station and no dock.

WHY THIS EXISTS
---------------
Every charger in the base dataset is born from a dock row: generate() in
scripts/generate_multi_station_dataset.py emits 15 docks per station and one
charger per dock, and _build_charger_status() in backend/repository.py
enumerates the charger fleet FROM station_dock_master. A charger with no dock
row therefore did not exist at all - not as a degraded asset, not as an empty
one, it simply was not in the registry.

That made "charger" a child of "station" rather than an asset type in its own
right, which is wrong for this network: packs are also charged at fleet
depots, at customer premises, in logistics yards and at roadside kiosks, none
of which are swap stations and none of which have docks. This script generates
that population - 40 units across 6 sites - as first-class charger assets with
station_id, dock_id and battery_id all null.

WHAT STAYS UNTOUCHED, AND WHY IT IS SAFE
----------------------------------------
The rows land in charger_data alongside the station-bound ones, so the charger
scoring engines pick them up with no change (they key on asset_id, never on a
station). Every OTHER pipeline that reads charger_data already excludes them,
which was verified before this script was written rather than assumed:

  dock features    ai/features/engineering.py:_add_asset_id() joins on
                   (station_id, dock_id) against asset_master and then
                   dropna(subset=["asset_id"]) - a null station matches
                   nothing and is dropped.
  battery features ai/features/battery_engineering.py filters
                   df[df["battery_id"].notna()] - these rows carry no battery.
  station features ai/features/station_engineering.py groups by station_id,
                   and a null key is dropped. That one was implicit, so an
                   explicit filter and a comment were added there.

The acceptance test for this script is therefore not "do standalone chargers
appear" but "does anything else move": station, battery, vehicle and app
scores must be bit-identical before and after. scripts/verify_standalone.py
asserts exactly that.

THE SITES
---------
Six, chosen so the population is not one undifferentiated blob and so each
carries a failure mode the station-bound fleet structurally cannot show:

  WFD  Whitefield Depot, Bengaluru     fleet_depot     8   healthy baseline
  BHI  Bhiwandi Logistics Park         customer_site   8   site-wide supply sag
  GGN  Gurugram Transit Hub            fleet_depot     6   mixed, one on 1.5.0
  HSR  HSR Layout Kiosk, Bengaluru     roadside_kiosk  5   connectivity
  CHN  Chennai Port Yard               logistics_yard  6   thermal, coastal
  PNQ  Ranjangaon Plant, Pune          plant           7   healthy + one dark

BHI is the point of the whole exercise. Eight units on one customer's incoming
supply, all sagging together - a site-level cause with no station telemetry
anywhere near it. The station engine cannot see this site, because the site is
not a station; only the charger engine can.

PNQ-07 is deliberately generated with ZERO telemetry rows. It is in the
registry and nowhere in the data, which is how a commissioned-but-never-
connected unit actually looks, and it exercises the registry path that
_build_charger_status() is built around (a charger with no readings is
offline, not absent).

Determinism: seeded from STANDALONE_SEED, and every per-unit decision is a
hashlib digest of the unit id, so a regeneration reproduces the same fleet.
Same construction rule as the base generator - see its DEGRADE_WINDOW_DAYS
note - degradation ramps 0->1 over only the final days so the baseline window
stays clean and the deviation actually registers.

Usage:
    python3 scripts/generate_standalone_chargers.py                 # default dataset
    python3 scripts/generate_standalone_chargers.py --dataset multi_station_cloud
    python3 scripts/generate_standalone_chargers.py --dry-run       # print, write nothing
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import settings  # noqa: E402

# Must match scripts/generate_multi_station_dataset.py - the rows are
# concatenated into one table, so a different window would make the standalone
# units look offline (no recent readings) rather than healthy.
DATE_START = pd.Timestamp("2026-08-04 19:00:00")
N_DAYS = 91
DEGRADE_WINDOW_DAYS = 10
FIRMWARE_VERSION = "1.4.2"
FIRMWARE_BAD = "1.5.0"
DEFAULT_STATUS_PROBS = {"CHARGING": 0.6525, "IDLE": 0.2706, "COMPLETED": 0.0409, "FAULT": 0.024, "OFFLINE": 0.0122}
STANDALONE_SEED = 20261116

# Site code -> (site name, site type, city, state, unit count, profile).
# The profile names are local to this script; they do not map to the station
# profiles, because a site is not a station and does not get a station score.
SITES: dict[str, dict] = {
    "WFD": {"name": "Whitefield Depot", "type": "fleet_depot", "city": "Bengaluru",
            "state": "Karnataka", "units": 8, "profile": "healthy"},
    "BHI": {"name": "Bhiwandi Logistics Park", "type": "customer_site", "city": "Bhiwandi",
            "state": "Maharashtra", "units": 8, "profile": "supply_sag"},
    "GGN": {"name": "Gurugram Transit Hub", "type": "fleet_depot", "city": "Gurugram",
            "state": "Haryana", "units": 6, "profile": "mixed"},
    "HSR": {"name": "HSR Layout Kiosk", "type": "roadside_kiosk", "city": "Bengaluru",
            "state": "Karnataka", "units": 5, "profile": "connectivity"},
    "CHN": {"name": "Chennai Port Yard", "type": "logistics_yard", "city": "Chennai",
            "state": "Tamil Nadu", "units": 6, "profile": "thermal"},
    "PNQ": {"name": "Ranjangaon Plant", "type": "plant", "city": "Pune",
            "state": "Maharashtra", "units": 7, "profile": "healthy"},
}

# Commissioned well before DATE_START so the units have a plausible age and a
# real warranty position; one per site, spread over two years.
SITE_COMMISSIONED = {
    "WFD": "2024-03-18", "BHI": "2023-11-02", "GGN": "2024-09-27",
    "HSR": "2025-02-14", "CHN": "2023-06-09", "PNQ": "2025-07-21",
}
SITE_RATED_KW = {"WFD": 7.4, "BHI": 11.0, "GGN": 7.4, "HSR": 3.3, "CHN": 11.0, "PNQ": 7.4}

# The one unit that is in the registry and never reports - see the module
# docstring. Kept as a named constant because two places assert on it.
DARK_UNIT = "CHG-PNQ-07"

CHARGER_COLUMNS = [
    "timestamp", "station_id", "dock_id", "charger_id", "battery_id", "charger_status",
    "input_voltage_v", "input_current_a", "input_power_kw", "output_voltage_v",
    "output_current_a", "output_power_kw", "efficiency_percent", "charger_temperature_c",
    "ambient_temperature_c", "charging_soc_percent", "charging_target_soc_percent",
    "charging_session_id", "energy_delivered_kwh", "charging_duration_sec",
    "fault_code", "communication_status", "firmware_version",
]


def _digest(key: str) -> int:
    """Deterministic per-key integer. hashlib, not the salted built-in hash(),
    for the same reason the base generator uses it: these choices are baked
    into a table that must match between runs."""
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16)


def unit_ids() -> list[str]:
    return [f"CHG-{code}-{i + 1:02d}" for code, s in SITES.items() for i in range(s["units"])]


def site_of(uid: str) -> str:
    return uid.split("-")[1]


def on_bad_firmware(uid: str) -> bool:
    """Roughly one unit in eight, deterministic. Deliberately spread across
    sites rather than concentrated: the point of putting 1.5.0 out here is to
    show the regression is a property of the build, not of swap stations."""
    return (_digest(f"SA-FW-{uid}") % 1000) < 125


def clip(arr, low, high):
    return np.clip(arr, low, high)


def ramp_fraction(timestamps: pd.DatetimeIndex, window_end: pd.Timestamp) -> np.ndarray:
    """0 outside the final DEGRADE_WINDOW_DAYS, 0->1 across it. Same shape as
    the base generator's: a flat offset over the whole history would be
    absorbed by the asset's own baseline and score as no deviation at all."""
    start = window_end - pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    frac = (timestamps - start) / pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    return np.clip(frac.to_numpy(dtype=float), 0.0, 1.0)


def generate_unit(uid: str, timestamps: pd.DatetimeIndex, rng: np.random.Generator,
                  window_end: pd.Timestamp) -> pd.DataFrame:
    """One standalone charger's telemetry. Mirrors the base generator's
    power-electronics model so the two populations are scored on the same
    physics - what differs is the absence of a dock, a station and a pack."""
    n = len(timestamps)
    code = site_of(uid)
    profile = SITES[code]["profile"]
    ramp = ramp_fraction(timestamps, window_end)
    bad_fw = on_bad_firmware(uid)

    statuses = np.array(list(DEFAULT_STATUS_PROBS.keys()))
    probs = np.array(list(DEFAULT_STATUS_PROBS.values()))
    probs = probs / probs.sum()

    # Connectivity profile degrades the STATUS mix itself over the ramp - a
    # kiosk on a mobile link drops out, it does not merely charge badly.
    if profile == "connectivity":
        bad = np.array(["CHARGING", "IDLE", "OFFLINE", "FAULT"])
        bad_p = np.array([0.30, 0.14, 0.42, 0.14])
        use_bad = rng.random(n) < ramp
        status = np.where(use_bad, rng.choice(bad, size=n, p=bad_p), rng.choice(statuses, size=n, p=probs))
    else:
        status = rng.choice(statuses, size=n, p=probs)

    is_active = np.isin(status, ["CHARGING", "COMPLETED"])
    is_fault = status == "FAULT"
    is_offline = status == "OFFLINE"

    # --- input side. The supply_sag profile is the site-level story: every
    # unit at BHI sags together, because they share one incoming feed.
    input_voltage = clip(rng.normal(230.0, 2.5, n), 220, 245)
    if profile == "supply_sag":
        # The supply dimension checks input_voltage_STD, not the level
        # (ai/engines/charger_health.py's CHARGER_HEALTH_CHECKS), and the
        # "Input supply voltage unstable" signal is what earns the
        # supply_quality category its +25 attribution boost. So the jitter is
        # the signal and the sag is only the accompanying story: an early
        # version moved the mean 26V and barely registered, while a -17pt
        # efficiency penalty floored that dimension and relabelled all eight
        # units "Conversion efficiency loss" - the right site, the wrong
        # diagnosis, and no way for a reader to tell it was one shared feed.
        sag = 18.0 * ramp
        jitter = rng.normal(0.0, 17.0, n) * ramp
        input_voltage = clip(input_voltage - sag + jitter, 180, 255)
    input_current = np.where(is_active, clip(rng.normal(13.0, 2.5, n), 6, 20), 0.0)
    input_current = np.where(is_fault, clip(rng.normal(9.0, 2.0, n), 4, 15), input_current)
    input_power = input_voltage * input_current / 1000.0

    # --- output side
    output_voltage = np.where(is_active | is_fault, clip(rng.normal(54.0, 3.0, n), 45, 59), 0.0)
    output_current = np.where(is_active, clip(rng.normal(54.0, 5.0, n), 35, 68), 0.0)
    output_current = np.where(is_fault, clip(rng.normal(40.0, 5.0, n), 20, 55), output_current)
    if profile == "supply_sag":
        # A sagging feed shows up downstream as unstable delivered current,
        # which is the signal that separates this from a module fault.
        output_current = np.where(
            is_active, clip(output_current + rng.normal(0.0, 14.0, n) * ramp, 15, 80), output_current
        )
    output_power = output_voltage * output_current / 1000.0

    # --- efficiency
    efficiency = np.where(is_active, clip(rng.normal(96.0, 1.6, n), 86, 99.5), 0.0)
    # Deliberately mild for the two profiles whose story is NOT efficiency:
    # a bad feed and an overheating cabinet both cost some conversion
    # efficiency, but if that dimension floors it captures the likely_issue
    # and the site's actual fault disappears behind it.
    if profile == "supply_sag":
        efficiency = np.where(is_active, clip(efficiency - 4.0 * ramp, 55, 99.5), efficiency)
    if profile == "thermal":
        efficiency = np.where(is_active, clip(efficiency - 2.0 * ramp, 60, 99.5), efficiency)
    if bad_fw:
        # Firmware is the one case where efficiency IS the story - it is the
        # same 1.5.0 signature the station-bound fleet shows.
        efficiency = np.where(is_active, clip(efficiency - 8.0 * ramp, 55, 99.5), efficiency)

    # --- thermal. Coastal yard runs hot and has no building HVAC around it,
    # unlike a station cabinet - that is the point of the CHN profile.
    ambient = clip(rng.normal(29.0, 3.2, n), 19, 42)
    if profile == "thermal":
        ambient = clip(ambient + 4.5 * ramp, 19, 48)
    charger_temp = clip(ambient + np.where(is_active, rng.normal(13.0, 2.4, n), rng.normal(3.0, 1.2, n)), 20, 85)
    if profile == "thermal":
        charger_temp = clip(charger_temp + 9.0 * ramp, 20, 85)
    if bad_fw:
        charger_temp = clip(charger_temp + 5.0 * ramp, 20, 85)

    # --- faults / comms
    fault_rate = 0.02 + (0.10 * ramp if profile in {"connectivity", "supply_sag"} else 0.0)
    has_fault = is_fault | (rng.random(n) < fault_rate * 0.25)
    fault_code = np.where(has_fault, "E872", None)
    comms = np.where(is_offline, "OFFLINE", "ONLINE")

    energy = np.where(is_active, clip(rng.normal(2.4, 0.7, n), 0.2, 6.0), 0.0)
    duration = np.where(is_active, clip(rng.normal(2300.0, 420.0, n), 600, 7200), 0.0)
    if profile == "supply_sag":
        # Less power in means longer to deliver the same charge.
        duration = np.where(is_active, clip(duration + 1500.0 * ramp, 600, 9000), duration)

    session = np.where(is_active, [f"SASN-{uid}-{i:06d}" for i in range(n)], None)

    return pd.DataFrame({
        "timestamp": timestamps,
        # The three columns that make this asset type independent. Empty, not
        # a sentinel: a standalone charger is not at a station called "NONE".
        "station_id": "",
        "dock_id": "",
        "charger_id": uid,
        "battery_id": "",
        "charger_status": status,
        "input_voltage_v": np.round(input_voltage, 2),
        "input_current_a": np.round(input_current, 2),
        "input_power_kw": np.round(input_power, 3),
        "output_voltage_v": np.round(output_voltage, 2),
        "output_current_a": np.round(output_current, 2),
        "output_power_kw": np.round(output_power, 3),
        "efficiency_percent": np.round(efficiency, 2),
        "charger_temperature_c": np.round(charger_temp, 2),
        "ambient_temperature_c": np.round(ambient, 2),
        "charging_soc_percent": np.where(is_active, np.round(clip(rng.normal(58.0, 18.0, n), 5, 98), 1), np.nan),
        "charging_target_soc_percent": np.where(is_active, 95.0, np.nan),
        "charging_session_id": session,
        "energy_delivered_kwh": np.round(energy, 3),
        "charging_duration_sec": np.round(duration, 0),
        "fault_code": fault_code,
        "communication_status": comms,
        "firmware_version": FIRMWARE_BAD if bad_fw else FIRMWARE_VERSION,
    })[CHARGER_COLUMNS]


def build_registry() -> pd.DataFrame:
    rows = []
    for uid in unit_ids():
        code = site_of(uid)
        s = SITES[code]
        rows.append({
            "charger_id": uid,
            "site_code": code,
            "site_name": s["name"],
            "site_type": s["type"],
            "city": s["city"],
            "state": s["state"],
            "location": f"{s['name']}, {s['city']}, {s['state']}",
            "commissioned_date": SITE_COMMISSIONED[code],
            "rated_power_kw": SITE_RATED_KW[code],
            "firmware_version": FIRMWARE_BAD if on_bad_firmware(uid) else FIRMWARE_VERSION,
        })
    return pd.DataFrame(rows)


def generate(dataset_name: str, step_minutes: int, dry_run: bool = False) -> None:
    n_steps = int(round(N_DAYS * 24 * 60 / step_minutes))
    timestamps = DATE_START + pd.to_timedelta(np.arange(n_steps) * step_minutes, unit="m")
    window_end = timestamps.max()
    rng_master = np.random.default_rng(STANDALONE_SEED)

    chunks = []
    for uid in unit_ids():
        if uid == DARK_UNIT:
            print(f"  {uid}: registry only, no telemetry (never commissioned)")
            continue
        rng = np.random.default_rng(rng_master.integers(0, 2**32 - 1))
        df = generate_unit(uid, timestamps, rng, window_end)
        chunks.append(df)
        fw = "1.5.0" if on_bad_firmware(uid) else "1.4.2"
        print(f"  {uid}: site={site_of(uid)} profile={SITES[site_of(uid)]['profile']:12} "
              f"fw={fw} rows={len(df)}")

    standalone = pd.concat(chunks, ignore_index=True)
    registry = build_registry()

    out_dir = settings.datasets_dir / dataset_name
    if dry_run:
        print(f"\n[dry-run] would write {len(standalone):,} telemetry rows "
              f"and {len(registry)} registry rows to {out_dir}")
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    registry.to_csv(out_dir / "standalone_charger_master.csv.gz", index=False)

    charger_path = out_dir / "charger_data.csv.gz"
    if not charger_path.exists():
        raise SystemExit(f"{charger_path} not found - run generate_multi_station_dataset.py first")

    base = pd.read_csv(charger_path)
    # Idempotent: re-running must not stack duplicate standalone rows on top
    # of the ones already there. The station-bound rows are left exactly as
    # they are, which is what keeps every other asset type bit-identical.
    before = len(base)
    base = base[~base["charger_id"].astype(str).str.startswith("CHG-")]
    if len(base) != before:
        print(f"  replaced {before - len(base):,} existing standalone rows")

    combined = pd.concat([base, standalone], ignore_index=True)
    combined.to_csv(charger_path, index=False)

    print(f"\nWrote {len(standalone):,} standalone rows into {charger_path.name} "
          f"({before:,} -> {len(combined):,} total)")
    print(f"Wrote standalone_charger_master.csv.gz ({len(registry)} units, "
          f"{len(SITES)} sites, {sum(1 for u in unit_ids() if on_bad_firmware(u))} on {FIRMWARE_BAD})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", default="multi_station_cloud")
    # 180 matches the base generator's --cloud mode (728 steps over the 91-day
    # window). The two populations are concatenated into one table, so the
    # step has to match or the standalone units would carry a different
    # sampling density than everything they are scored against.
    ap.add_argument("--step-minutes", type=int, default=180)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    generate(args.dataset, args.step_minutes, args.dry_run)


if __name__ == "__main__":
    main()
