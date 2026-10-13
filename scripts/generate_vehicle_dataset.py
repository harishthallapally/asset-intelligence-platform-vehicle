#!/usr/bin/env python3
"""
Generates the 2W EV half of a dataset - vehicle_master.csv and
vehicle_telemetry.csv (ai/ingestion/schemas.py's OPTIONAL_CSV_FILES) - and
writes them INTO an existing dataset directory alongside the five QIS CSVs.

Separate from scripts/generate_multi_station_dataset.py on purpose, and it
matches the addendum's own §22 picture of a QIS generator and a 2W EV
generator side by side. Practically: the QIS half of multi_station_cloud is
~120MB that takes minutes to regenerate and is already tuned (station
profiles, baked-in degradation, the 91-day baseline window). Adding vehicles
should not mean rewriting any of it, and a vehicle regenerate should not risk
perturbing a working QIS demo.

Everything here is aligned to the QIS generator so the two halves score
against the same baseline math:
  - same DATE_START and 91-day window (60-day baseline + 7-day exclude +
    7-day scoring window, per ai/features/baselines.py)
  - same default 180-minute telemetry interval as multi_station_cloud
  - same "ramp the degradation over only the final DEGRADE_WINDOW_DAYS"
    principle - a profile applied flat across all 91 days gets absorbed into
    the asset's own baseline and scores as perfectly healthy

200 vehicles x 728 steps is ~146k rows, roughly half of charger_data's
280k - no memory concern at this size.

Vehicle physics are derived FROM config/asset_models.json rather than
hardcoded here (pack capacity = nominal range x nominal Wh/km, etc.), so
editing the 2W profile moves the generated data with it instead of silently
disagreeing with what the scoring engines expect.

Usage:
    python3 scripts/generate_vehicle_dataset.py
    python3 scripts/generate_vehicle_dataset.py --dataset multi_station --step-minutes 40
    python3 scripts/generate_vehicle_dataset.py --vehicles 50 --dataset degraded_fleet
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.asset_config import get_asset_model  # noqa: E402
from ai.reference import coordinates_for_station  # noqa: E402
from ai.ingestion.schemas import resolve_dataset_file  # noqa: E402
from backend.config import settings  # noqa: E402

# Kept identical to scripts/generate_multi_station_dataset.py - see that
# script's notes on why the window length and the ramp both matter.
DATE_START = pd.Timestamp("2026-07-14 19:00:00")  # aligned to the QIS window (ends 2026-10-13 16:00)
WINDOW_DAYS = 91
DEGRADE_WINDOW_DAYS = 10

VEHICLE_COUNT = 200  # §3's recommended Phase 1 vehicle count
SEED = 42

# Clearly synthetic, in the style of §4's own example ("Model: EV Model A").
# Deliberately not real OEM names: this is generated data and should not read
# as though it describes any manufacturer's actual fleet performance.
MANUFACTURERS = ["OEM-A", "OEM-B", "OEM-C"]
MODELS = ["EV Model A", "EV Model B", "EV Model C"]

# Vehicle controller/app software versions. "2.1.0" is the stable release the
# fleet runs; "2.2.0" is a newer OTA rollout with a regression - vehicles on
# it draw more energy and run their motor hotter. Assigned INDEPENDENTLY of
# the EV-01..04 degradation profiles below, and biased toward otherwise-normal
# vehicles, so the firmware cohort is a distinct story: individually these
# look like scattered battery/motor issues, but they share one software
# version - which the version-risk rollup surfaces as the common cause.
FIRMWARE_STABLE = "2.1.0"
FIRMWARE_BAD = "2.2.0"
# Whole-vehicle equipment warranty term in months (distinct from the battery
# warranty). Cycled across the fleet.
EQUIPMENT_WARRANTY_MONTHS = [24, 36, 48]

# Battery warranty terms - Phase 1 addendum did not specify these, but battery
# warranty is the single most consequential registry fact for an EV operator,
# so it is added here. Each term is (months, distance_km), the standard EV
# "N years OR X km, whichever comes first" structure. Cycled across the fleet,
# and combined with the spread of commissioning dates below it produces a mix
# of IN_WARRANTY / EXPIRING_SOON / EXPIRED vehicles for the dashboard to show.
# The shortest term deliberately expires for older / high-mileage vehicles.
WARRANTY_TERMS = [
    (60, 50000),  # premium: 5 years / 50,000 km
    (36, 30000),  # standard: 3 years / 30,000 km
    (36, 30000),
    (24, 20000),  # basic: 2 years / 20,000 km - the one that actually lapses
]

# RTO state codes for the states ai/reference.py's INDIAN_CITIES covers, so a
# registration number looks like a real Indian plate for the city the vehicle
# is actually based in.
STATE_CODES = {
    "Karnataka": "KA", "Maharashtra": "MH", "Delhi": "DL", "Tamil Nadu": "TN",
    "Telangana": "TS", "West Bengal": "WB", "Gujarat": "GJ", "Rajasthan": "RJ",
    "Uttar Pradesh": "UP", "Chandigarh": "CH", "Kerala": "KL",
    "Madhya Pradesh": "MP", "Andhra Pradesh": "AP", "Bihar": "BR",
    "Assam": "AS", "Odisha": "OD",
}

ERROR_CODES = {
    "battery_thermal": "EV_BATT_TEMP_HIGH",
    "battery_performance": "EV_BMS_CAPACITY_LOW",
    "motor_thermal": "EV_MOTOR_TEMP_HIGH",
    "connectivity": "EV_TELEMATICS_LOSS",
}

# How many vehicles carry each baked-in profile. Mirrors what the QIS
# generator does per station: most of the fleet normal, a minority already
# drifting, so a fresh /demo/reset shows believable variety before anyone
# calls /demo/inject. The four degrading profiles are deliberately the four
# §7-§10 scenarios (EV-01..EV-04) - Phase 6 adds the injectable scenario
# ENGINE; this is just data that already looks like them.
# Per-vehicle severity multiplier on the degradation ramp, cycled across each
# cohort. A single uniform severity is what the first version did, and it left
# every degrading vehicle in a narrow band just under the risk engine's LOW
# threshold: 100% of the ones that WERE flagged were attributed correctly, but
# only 47% crossed the line at all and none reached HIGH, so the fleet had no
# P1 and the Command Center had nothing to rank. A spread means each scenario
# has vehicles at every stage of getting worse, which is both more realistic
# and what §16/§17's dashboards need to show. Mirrors the QIS generator's own
# mix of mild and CRITICAL station profiles.
SEVERITY_TIERS = [0.5, 1.0, 1.8, 2.8]

PROFILE_MIX = {
    "normal": 170,
    "battery_thermal": 8,       # EV-01
    "battery_performance": 8,   # EV-02
    "motor_thermal": 7,         # EV-03
    "connectivity": 7,          # EV-04
}


def build_vehicle_registry(
    vehicle_count: int, station_ids: list[str], rng: np.random.Generator
) -> pd.DataFrame:
    """One row per vehicle, spread evenly across the network's stations."""
    profiles: list[str] = []
    for name, count in PROFILE_MIX.items():
        profiles.extend([name] * count)
    # Scale the mix if --vehicles differs from the 200 PROFILE_MIX describes,
    # keeping the same proportions and never losing the degrading ones.
    if len(profiles) != vehicle_count:
        scaled: list[str] = []
        for name, count in PROFILE_MIX.items():
            n = max(1, round(count * vehicle_count / sum(PROFILE_MIX.values()))) if name != "normal" else 0
            scaled.extend([name] * n)
        scaled = scaled[:vehicle_count]
        scaled.extend(["normal"] * (vehicle_count - len(scaled)))
        profiles = scaled
    rng.shuffle(profiles)

    rows = []
    severity_cursor = 0
    for i in range(vehicle_count):
        home_station = station_ids[i % len(station_ids)]
        _lat, _lon = coordinates_for_station(home_station)
        state = _state_for_station(home_station)
        commissioned = DATE_START - pd.Timedelta(days=int(rng.integers(120, 900)))
        rows.append(
            {
                "asset_id": f"EV-2W-{1000 + i}",
                "asset_sub_type": "2W",
                "manufacturer": MANUFACTURERS[i % len(MANUFACTURERS)],
                "model": MODELS[(i // len(MANUFACTURERS)) % len(MODELS)],
                "registration_number": (
                    f"{STATE_CODES.get(state, 'KA')}{(i % 60) + 1:02d}"
                    f"{chr(65 + i % 26)}{chr(65 + (i // 26) % 26)}{(i % 9000) + 1000}"
                ),
                "home_station_id": home_station,
                # Controller/app software. Every 5th vehicle (~20%) is on the
                # bad OTA release; the rest on the stable one.
                "firmware_version": FIRMWARE_BAD if i % 5 == 0 else FIRMWARE_STABLE,
                # manufacture (built) < installation (fitted) < commissioning
                # (in service) - the three distinct §4 lifecycle dates.
                "manufacture_date": (commissioned - pd.Timedelta(days=int(rng.integers(40, 90)))).date(),
                # Installed a little before it was commissioned into service -
                # the two dates are distinct in §4 and should not be identical.
                "installation_date": (commissioned - pd.Timedelta(days=int(rng.integers(2, 21)))).date(),
                "commissioning_date": commissioned.date(),
                "warranty_months": EQUIPMENT_WARRANTY_MONTHS[i % len(EQUIPMENT_WARRANTY_MONTHS)],
                # Battery warranty runs from commissioning. months/distance are
                # the two limits; whichever is reached first ends the warranty.
                "battery_warranty_start": commissioned.date(),
                "battery_warranty_months": WARRANTY_TERMS[i % len(WARRANTY_TERMS)][0],
                "battery_warranty_distance_km": WARRANTY_TERMS[i % len(WARRANTY_TERMS)][1],
                "status": "ACTIVE",
                "_profile": profiles[i],
                "_severity": 0.0 if profiles[i] == "normal" else SEVERITY_TIERS[severity_cursor % len(SEVERITY_TIERS)],
                "_firmware_bad": i % 5 == 0,
            }
        )
        if profiles[i] != "normal":
            severity_cursor += 1
    return pd.DataFrame(rows)


def _state_for_station(station_id: str) -> str:
    from ai.reference import location_for_station

    return location_for_station(station_id).split(", ")[-1]


def ramp_fraction(timestamps: pd.DatetimeIndex, window_end: pd.Timestamp) -> np.ndarray:
    """0 before the degrade window, ramping 0->1 across its final days. See
    the QIS generator's ramp_fraction() for why a flat offset does not work."""
    start = window_end - pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    frac = (timestamps - start) / pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    return np.clip(np.asarray(frac, dtype=float), 0.0, 1.0)


def generate_telemetry(
    registry: pd.DataFrame, timestamps: pd.DatetimeIndex, step_minutes: int, rng: np.random.Generator
) -> pd.DataFrame:
    """Simulate every vehicle's telemetry, stepping through time with all
    vehicles advanced together.

    Stateful rather than sampled independently per row: state of charge and
    odometer only make sense as running quantities (SOC has to fall while
    driving and rise while charging; odometer must never go backwards), and a
    per-row random draw would produce telemetry that no plausible physical
    vehicle could have produced. The loop is over ~728 timesteps with all 200
    vehicles advanced as one vector each step, so the Python-level cost is the
    step count, not the row count.
    """
    model = get_asset_model("2W_EV")
    if model is None or model.vehicle is None:
        raise SystemExit("config/asset_models.json has no 2W_EV vehicle profile - cannot generate.")
    nominal = model.vehicle.nominal

    wh_per_km = nominal["energy_wh_per_km"]
    range_km = nominal["range_km"]
    # Derived, not hardcoded, so the pack always agrees with the config's own
    # range/consumption figures instead of quietly contradicting them.
    pack_kwh = range_km * wh_per_km / 1000.0
    base_batt_temp = nominal["battery_temperature_c"]
    base_motor_temp = nominal["motor_temperature_c"]
    daily_km = nominal["daily_distance_km"]

    n_v = len(registry)
    hours_per_step = step_minutes / 60.0
    steps_per_day = 24.0 / hours_per_step
    # Probability a given step is a driving step, set so the fleet averages
    # the config's nominal daily distance.
    # Probability that a step which is NOT a charging step is a driving step.
    # Calibrated (with the charge curve below) so the fleet's realised daily
    # distance lands on the config's nominal - main() prints realised-vs-
    # nominal so that this cannot silently drift out of calibration if either
    # the charge model or the nominal figures change. It has to be above the
    # naive daily_km/(steps_per_day) share because charging steps consume part
    # of the day and are unavailable for driving.
    P_RUNNING = 0.45
    km_per_running_step = daily_km / (steps_per_day * 0.35)
    p_running = P_RUNNING

    profile = registry["_profile"].to_numpy()
    severity = registry["_severity"].to_numpy(dtype=float)
    is_thermal = profile == "battery_thermal"
    is_perf = profile == "battery_performance"
    is_motor = profile == "motor_thermal"
    is_conn = profile == "connectivity"
    is_bad_fw = registry["_firmware_bad"].to_numpy(dtype=bool)

    home_coords = np.array([coordinates_for_station(s) for s in registry["home_station_id"]])
    # Per-vehicle constant offsets so two vehicles are never identical.
    veh_km_scale = rng.normal(1.0, 0.18, n_v).clip(0.5, 1.7)
    veh_temp_offset = rng.normal(0.0, 1.2, n_v)
    veh_motor_offset = rng.normal(0.0, 2.0, n_v)
    veh_eff = rng.normal(1.0, 0.06, n_v).clip(0.85, 1.2)

    soc = rng.uniform(35.0, 95.0, n_v)
    odometer = rng.uniform(500.0, 14000.0, n_v)
    charging = np.zeros(n_v, dtype=bool)
    ramp_all = ramp_fraction(timestamps, timestamps.max())

    chunks = []
    for step_idx, ts in enumerate(timestamps):
        # Per-vehicle, not per-step: the ramp's SHAPE over time is shared, its
        # magnitude is this vehicle's own severity tier.
        ramp = ramp_all[step_idx] * severity
        # Firmware regression uses the RAW window ramp, NOT the profile-scaled
        # one above: a bad-firmware vehicle degrades because of its software,
        # independently of whether it also carries an EV-01..04 profile. Using
        # `ramp` here would zero the effect for every normal-profile vehicle
        # (severity 0), which is exactly the pure-firmware cohort that should
        # show it.
        fw_ramp = ramp_all[step_idx]

        # --- degradation multipliers, zero until the degrade window --------
        thermal_boost = is_thermal * ramp * 9.0            # §7: battery temp up
        thermal_var = is_thermal * ramp * 2.5              # §7: variance up
        perf_energy = 1.0 + is_perf * ramp * 0.38          # §8: consumption up
        perf_range = 1.0 - is_perf * ramp * 0.30           # §8: range down
        # Bad-firmware regression: worse power management after the OTA update.
        # Ramped over the same recent window as the profiles (the rollout is
        # recent), so it shows against the vehicle's own clean baseline rather
        # than being absorbed into it. Multiplies onto energy and adds to motor
        # temperature - a plausible software-side power-management fault.
        fw_energy = 1.0 + is_bad_fw * fw_ramp * 0.42
        fw_motor_boost = is_bad_fw * fw_ramp * 12.0
        # A power-management firmware bug heats the pack too (more current
        # churn), which touches the battery dimension - §11's heaviest at 0.30.
        # This is what lets a pure-firmware vehicle actually reach AT_RISK
        # rather than being capped at LOW by the lighter energy/motor dims. The
        # side effect is that individually these look like battery-thermal
        # cases - which is precisely the point of the version-risk rollup:
        # it reveals the shared cause the per-vehicle score cannot.
        fw_batt_boost = is_bad_fw * fw_ramp * 5.5
        motor_boost = is_motor * ramp * 16.0               # §9: motor temp up
        motor_current_boost = 1.0 + is_motor * ramp * 0.35 # §9: motor current up
        conn_loss = is_conn * ramp                         # §10: link degrades

        # --- what is each vehicle doing this step? -------------------------
        want_charge = (soc < 25.0) | (charging & (soc < 90.0))
        charging = want_charge
        running = (~charging) & (rng.random(n_v) < p_running)
        idle = (~charging) & (~running)

        # --- distance / energy / SOC ---------------------------------------
        step_km = np.where(
            running,
            np.clip(rng.normal(km_per_running_step, km_per_running_step * 0.3, n_v) * veh_km_scale, 1.0, None),
            0.0,
        )
        # Per-trip consumption noise: traffic, gradient, rider load and
        # ambient all move real Wh/km around from trip to trip. Without it,
        # energy_per_km is a deterministic function of distance and every
        # vehicle's baseline standard deviation collapses to ~0.09 Wh/km -
        # at which point §8's real +24% consumption shift scores z=95, the
        # metric saturates the penalty for every degrading vehicle equally,
        # and any trivial real-world variation would look like a failure.
        # sigma here lands daily energy_per_km at a ~7% coefficient of
        # variation, so a genuine shift reads as a few sigma rather than
        # ninety. Applied to energy only - distance is distance - and left
        # coupled to the SOC drain below, since using more energy really
        # does discharge the pack faster.
        trip_conditions = np.clip(rng.normal(1.0, 0.14, n_v), 0.55, 1.7)
        effective_wh_per_km = wh_per_km * perf_energy * fw_energy * trip_conditions / veh_eff
        energy_kwh = step_km * effective_wh_per_km / 1000.0
        odometer = odometer + step_km

        soc = soc - (energy_kwh / pack_kwh) * 100.0
        # Tapers toward full the way a real CC/CV charge does, but fast enough
        # to finish in ~2 steps. An earlier, gentler curve took five 3-hour
        # steps to get from 25% to 90%, which quietly turned a third of the
        # fleet's entire timeline into charging and pulled realised daily
        # distance 34% below the configured nominal.
        charge_gain = np.where(charging, np.clip((100.0 - soc) * 0.65, 0.0, 50.0 * hours_per_step / 3.0), 0.0)
        soc = np.clip(soc + charge_gain, 3.0, 100.0)

        # --- derived readings ----------------------------------------------
        speed = np.where(running, np.clip(rng.normal(32.0, 7.0, n_v), 8.0, 65.0), 0.0)
        speed = np.where(running & is_motor, speed * (1.0 - ramp * 0.18), speed)  # §9: performance down
        rpm = (speed * 11.0).round().astype(int)

        load = np.where(running, np.clip(rng.normal(1.0, 0.15, n_v), 0.4, 1.8), 0.0)
        motor_current = np.where(running, 18.0 * load * motor_current_boost + rng.normal(0, 1.2, n_v), 0.0)
        motor_temp = np.where(
            running,
            base_motor_temp + veh_motor_offset + load * 6.0 + rng.normal(0, 2.0, n_v) + motor_boost + fw_motor_boost,
            np.clip(base_motor_temp - 20.0 + veh_motor_offset + rng.normal(0, 1.5, n_v), 20.0, None),
        )

        batt_temp = (
            base_batt_temp
            + veh_temp_offset
            + np.where(running, load * 3.0, 0.0)
            + np.where(charging, 2.5, 0.0)
            + rng.normal(0, 1.0 + thermal_var, n_v)
            + thermal_boost
            + fw_batt_boost
        )
        voltage = 54.0 + (soc / 100.0) * 9.0 + rng.normal(0, 0.25, n_v)
        current = np.where(charging, rng.normal(12.0, 1.5, n_v), -motor_current)
        # §8's "range estimate down" is both the SOC that is actually left and
        # the pack's degraded ability to convert it into distance.
        range_estimate = (soc / 100.0) * range_km * perf_range * veh_eff + rng.normal(0, 1.5, n_v)

        charge_seconds = np.where(charging, (step_minutes * 60 * rng.uniform(0.55, 1.0, n_v)), 0.0)
        # §7's "charging duration up" - a thermally-stressed pack charges slower.
        charge_seconds = charge_seconds * (1.0 + is_thermal * ramp * 0.30)

        status = np.where(charging, "CHARGING", np.where(running, "RUNNING", "IDLE"))
        charging_status = np.where(charging, "CHARGING", np.where(soc > 94.0, "COMPLETED", "NOT_CHARGING"))

        # --- connectivity (§10 / §6 "Connectivity") -------------------------
        offline_p = 0.008 + conn_loss * 0.45
        offline = rng.random(n_v) < offline_p
        intermittent = (~offline) & (rng.random(n_v) < (0.01 + conn_loss * 0.30))
        connectivity = np.where(offline, "OFFLINE", np.where(intermittent, "INTERMITTENT", "ONLINE"))
        status = np.where(offline, "OFFLINE", status)

        # --- GPS -------------------------------------------------------------
        wander = np.where(running, 0.045, 0.012)
        gps_lat = home_coords[:, 0] + rng.normal(0, 1, n_v) * wander
        gps_lon = home_coords[:, 1] + rng.normal(0, 1, n_v) * wander
        # §10's "GPS data gaps" - no fix while the link is down.
        gps_lat = np.where(offline, np.nan, gps_lat)
        gps_lon = np.where(offline, np.nan, gps_lon)

        # --- error codes ------------------------------------------------------
        error = np.full(n_v, None, dtype=object)
        for mask, code, rate in [
            (is_thermal, ERROR_CODES["battery_thermal"], 0.30),
            (is_perf, ERROR_CODES["battery_performance"], 0.22),
            (is_motor, ERROR_CODES["motor_thermal"], 0.28),
            (is_conn, ERROR_CODES["connectivity"], 0.40),
        ]:
            fires = mask & (rng.random(n_v) < rate * ramp)
            error[fires] = code
        # A low background rate across the whole fleet, so "has any error code"
        # is not by itself a perfect classifier for the degrading vehicles.
        bg = (error == None) & (rng.random(n_v) < 0.002)  # noqa: E711 - object-array compare
        error[bg] = "EV_GPS_FIX_LOST"

        chunk = pd.DataFrame(
            {
                "timestamp": ts,
                "asset_id": registry["asset_id"].to_numpy(),
                "battery_soc": soc.round(1),
                "battery_voltage": voltage.round(2),
                "battery_current": current.round(2),
                "battery_temperature": batt_temp.round(1),
                "motor_temperature": motor_temp.round(1),
                "motor_current": motor_current.round(2),
                "motor_rpm": rpm,
                "vehicle_speed": speed.round(1),
                "vehicle_odometer": odometer.round(1),
                "charging_status": charging_status,
                "charging_duration": charge_seconds.round().astype(int),
                "energy_consumption": energy_kwh.round(3),
                "range_estimate": range_estimate.clip(0).round(1),
                "gps_latitude": gps_lat.round(5),
                "gps_longitude": gps_lon.round(5),
                "connectivity_status": connectivity,
                "error_code": error,
                "vehicle_status": status,
            }
        )
        # §10's "last-seen gaps": a vehicle whose telematics unit is failing
        # stops REPORTING, it does not report that it is offline. Dropping the
        # rows is what creates a real gap for last_seen and for the row-count
        # side of the connectivity dimension to detect - an OFFLINE row still
        # proves the unit was alive enough to send one.
        drop = offline & is_conn & (rng.random(n_v) < 0.75)
        chunks.append(chunk[~drop])

    return pd.concat(chunks, ignore_index=True).sort_values(["asset_id", "timestamp"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", default="multi_station_cloud", help="Dataset directory to add vehicles to.")
    parser.add_argument("--vehicles", type=int, default=VEHICLE_COUNT)
    parser.add_argument(
        "--step-minutes", type=int, default=180,
        help="Telemetry interval. Match the dataset's QIS half (180 for multi_station_cloud, 40 for multi_station).",
    )
    args = parser.parse_args()

    out_dir = settings.datasets_dir / args.dataset
    if not out_dir.is_dir():
        raise SystemExit(f"No such dataset directory: {out_dir}")
    # Gzipped or plain - the QIS half may be either (see resolve_dataset_file).
    dock_master_path = resolve_dataset_file(out_dir, "station_dock_master.csv")
    if dock_master_path is None:
        raise SystemExit(f"{out_dir} has no station_dock_master.csv - not a dataset directory.")

    station_ids = sorted(pd.read_csv(dock_master_path)["station_id"].unique().tolist())
    rng = np.random.default_rng(SEED)

    n_steps = int(round(WINDOW_DAYS * 24 * 60 / args.step_minutes))
    timestamps = pd.DatetimeIndex(
        DATE_START + pd.to_timedelta(np.arange(n_steps) * args.step_minutes, unit="m")
    )

    registry = build_vehicle_registry(args.vehicles, station_ids, rng)
    telemetry = generate_telemetry(registry, timestamps, args.step_minutes, rng)

    registry.drop(columns=["_profile", "_severity", "_firmware_bad"]).to_csv(out_dir / "vehicle_master.csv.gz", index=False)
    # Ground truth for validation only. Deliberately NOT in
    # ai/ingestion/schemas.py's CSV_FILES or OPTIONAL_CSV_FILES, so the
    # platform never ingests it and cannot score against the answer key.
    registry[["asset_id", "_profile", "_severity"]].rename(
        columns={"_profile": "profile", "_severity": "severity"}
    ).to_csv(out_dir / "vehicle_profiles_truth.csv", index=False)
    telemetry.to_csv(out_dir / "vehicle_telemetry.csv.gz", index=False)

    size_mb = sum((out_dir / f).stat().st_size for f in ["vehicle_master.csv.gz", "vehicle_telemetry.csv.gz"]) / 1024**2
    print(f"Wrote 2W EV data into {out_dir} ({size_mb:.1f} MB)")
    print(f"  vehicle_master.csv:    {len(registry):>7} rows")
    print(f"  vehicle_telemetry.csv: {len(telemetry):>7} rows "
          f"({n_steps} steps x {args.vehicles} vehicles, minus connectivity gaps)")
    print(f"  window: {timestamps.min()} -> {timestamps.max()} ({WINDOW_DAYS}d @ {args.step_minutes}min)")
    days = (timestamps.max() - timestamps.min()).days
    per_vehicle_daily = (
        telemetry.groupby("asset_id")["vehicle_odometer"].agg(lambda s: s.iloc[-1] - s.iloc[0]) / days
    ).mean()
    nominal_daily = get_asset_model("2W_EV").vehicle.nominal["daily_distance_km"]
    drift = abs(per_vehicle_daily - nominal_daily) / nominal_daily
    print(f"\n  realised daily distance: {per_vehicle_daily:.1f} km/vehicle/day "
          f"(config nominal {nominal_daily:.0f}, {drift:.0%} off)"
          + ("   <-- RECALIBRATE P_RUNNING" if drift > 0.15 else ""))
    fw = registry["firmware_version"].value_counts().to_dict()
    print(f"\n  firmware split: {fw}  (bad-firmware cohort shows an energy/motor regression)")
    print("\n  baked-in profiles:")
    for name, count in registry["_profile"].value_counts().items():
        tiers = sorted(registry[registry["_profile"] == name]["_severity"].unique())
        spread = "" if name == "normal" else f"   severity {tiers}"
        print(f"    {name:22} {count:>4}{spread}")


if __name__ == "__main__":
    main()
