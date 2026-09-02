#!/usr/bin/env python3
"""
Generates a second raw dataset, "degraded_fleet", from "normal_operations" -
a genuinely different set of CSVs, not a runtime injection. Unlike
ai/demo/orchestration.py's inject_scenario() (which perturbs the
already-aggregated asset_daily_features table), this rewrites RAW telemetry
rows in the CSVs themselves - charger_temperature_c, efficiency_percent,
communication_status, swap_status, and so on - over the final 7 days of the
timeline, so the pipeline discovers the degradation by actually re-ingesting
different source data, the same way it would from a second real client
export.

Reuses the exact asset/scenario/severity assignment already validated in
data/demo/scenario_pack.csv (5 HIGH, 5 MEDIUM, 5 LOW across the four POC-02
failure types) so the story is identical to what's already been proven to
attribute correctly - only the mechanism (raw CSV vs. daily-feature
injection) differs.

Usage:
    python3 scripts/generate_degraded_dataset.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings  # noqa: E402

SOURCE_DATASET = "normal_operations"
TARGET_DATASET = "degraded_fleet"
DEGRADE_DAYS = 7
SCENARIO_PACK_CSV = PROJECT_ROOT / "data" / "demo" / "scenario_pack.csv"

# Fraction-of-tail-window-rows affected, and ramp magnitude, per severity.
# Same three-tier spirit as ai/demo/scenarios.py's SEVERITY_SIGMA, just
# expressed as direct raw-value deltas since there's no baseline yet to
# scale against (that only exists after ingestion).
SEVERITY_SCALE = {"LOW": 0.35, "MEDIUM": 0.65, "HIGH": 1.0}


def rng_for(asset_id: str) -> np.random.Generator:
    """Independent, reproducible RNG per asset - deliberately NOT one shared
    generator threaded through the whole loop. A shared generator makes
    every asset's result depend on how many random draws every
    earlier-processed asset happened to consume, so tuning one scenario's
    magnitude silently shifts unrelated assets' outcomes (bit us once
    already - see git history / session notes). Python's hash() is
    randomized per-process, hence sha256 for a stable seed across runs."""
    digest = hashlib.sha256(asset_id.encode()).hexdigest()
    return np.random.default_rng(int(digest, 16) % (2**32))

# Authentic (description, severity) pairs, taken directly from the real
# peripheral_data.csv vocabulary rather than invented - see the exploration
# in this session for the full list.
ALERT_VOCAB = {
    "cooling": ("Charger temperature high", "WARNING"),
    "connectivity": ("Device communication lost", "WARNING"),
    "station_performance": ("Dock door timeout", "WARNING"),
    "critical": ("Multiple fault conditions detected", "CRITICAL"),
}
SWAP_FAILURE_REASONS = ["DOCK_ERROR", "BATTERY_LOCK_ERROR", "RFID_ERROR", "COMMUNICATION_ERROR"]


def ramp_fraction(timestamps: pd.Series, window_start: pd.Timestamp, window_end: pd.Timestamp) -> np.ndarray:
    """0 at window_start, 1 at window_end - same linear-onset idea as the
    daily-feature injector, just applied per-row instead of per-day."""
    span = (window_end - window_start).total_seconds()
    elapsed = (timestamps - window_start).dt.total_seconds().clip(lower=0)
    return np.clip(elapsed / span, 0.0, 1.0).to_numpy()


def _add_current_noise(charger: pd.DataFrame, mask_c: pd.Series, fraction: np.ndarray, std: float,
                        rng: np.random.Generator) -> None:
    """Only perturb rows where the charger was already delivering current -
    a reading that was genuinely 0 (idle/not connected) must stay 0/near-0,
    not swing negative or nonzero just because 'instability' is being
    injected. Clipped to >= 0 as a hard physical floor either way.

    `fraction` is row-aligned with charger.loc[mask_c] (same order, same
    length) - the boolean mask below selects the matching subset of it."""
    was_active = np.asarray(charger.loc[mask_c, "output_current_a"] > 0)
    active = mask_c & (charger["output_current_a"] > 0)
    noise = rng.normal(0, std, size=int(active.sum())) * fraction[was_active]
    charger.loc[active, "output_current_a"] = (charger.loc[active, "output_current_a"] + noise).clip(lower=0)


def degrade_cooling(charger: pd.DataFrame, battery: pd.DataFrame, dock_id: str, mask_c: pd.Series,
                     mask_b: pd.Series, fraction: np.ndarray, fraction_b: np.ndarray, scale: float,
                     rng: np.random.Generator) -> None:
    # was 14.0 - needed margin so this reliably outweighs organic
    # station_performance-category noise that can fire on the same dock.
    charger.loc[mask_c, "charger_temperature_c"] += fraction * scale * 20.0
    charger.loc[mask_c, "charging_duration_sec"] = (
        charger.loc[mask_c, "charging_duration_sec"] * (1 + fraction * scale * 0.35)
    ).round().astype(int)
    _add_current_noise(charger, mask_c, fraction, scale * 0.8, rng)
    fault_roll = rng.random(mask_c.sum()) < (fraction * scale * 0.15)
    charger.loc[mask_c, "fault_code"] = np.where(fault_roll, "CHG_TEMP_HIGH", charger.loc[mask_c, "fault_code"])

    battery.loc[mask_b, "temperature_avg_c"] += fraction_b * scale * 6.0
    battery.loc[mask_b, "temperature_max_c"] += fraction_b * scale * 7.0


def degrade_charging(charger: pd.DataFrame, battery: pd.DataFrame, dock_id: str, mask_c: pd.Series,
                      mask_b: pd.Series, fraction: np.ndarray, fraction_b: np.ndarray, scale: float,
                      rng: np.random.Generator) -> None:
    # Efficiency is only a meaningful figure while actually charging -
    # dragging an idle reading's efficiency down is physically meaningless.
    active_eff = mask_c & (charger["charging_duration_sec"] > 0)
    charger.loc[active_eff, "efficiency_percent"] -= fraction[
        np.asarray(charger.loc[mask_c, "charging_duration_sec"] > 0)
    ] * scale * 60.0  # was 18.0, then 32.0, then 45.0 - kept losing to organic per-dock noise below the 1.5 detection bar
    charger.loc[active_eff, "efficiency_percent"] = charger.loc[active_eff, "efficiency_percent"].clip(lower=40.0)

    charger.loc[mask_c, "charging_duration_sec"] = (
        charger.loc[mask_c, "charging_duration_sec"] * (1 + fraction * scale * 0.3)
    ).round().astype(int)
    _add_current_noise(charger, mask_c, fraction, scale * 0.9, rng)
    fault_roll = rng.random(mask_c.sum()) < (fraction * scale * 0.12)
    charger.loc[mask_c, "fault_code"] = np.where(fault_roll, "CHG_TEMP_HIGH", charger.loc[mask_c, "fault_code"])

    battery.loc[mask_b, "charging_duration_sec"] = (
        battery.loc[mask_b, "charging_duration_sec"] * (1 + fraction_b * scale * 0.25)
    ).round().astype(int)


def degrade_connectivity(charger: pd.DataFrame, dock_id: str, mask_c: pd.Series, fraction: np.ndarray, scale: float,
                          rng: np.random.Generator) -> None:
    # 0.45 -> 0.65: offline_rate carries the least weight of any health
    # dimension (10%, vs 25% for temperature/charging - see
    # ai/engines/health.py), so it needs a stronger push to clear the
    # anomaly z>=1.5 bar against this asset's own baseline noise.
    offline_roll = rng.random(mask_c.sum()) < (fraction * scale * 0.65)
    charger.loc[mask_c, "communication_status"] = np.where(
        offline_roll, "OFFLINE", charger.loc[mask_c, "communication_status"]
    )


CRITICAL_BATTERY_IDS = ["BAT017", "BAT035", "BAT048"]
# D13/D14/D15 have zero charger/battery telemetry in normal_operations (see
# the session's earlier investigation) - a dock-keyed perturbation there is
# a no-op, so CRITICAL docks must be picked from D01-D12 only.
CRITICAL_DOCK_ASSET_IDS = ["QIS-001-01", "QIS-001-08"]


def _set_bms_fault(battery: pd.DataFrame, mask_b: pd.Series, roll: np.ndarray, rng: np.random.Generator) -> None:
    """Assign bms_fault_code only on rows where `roll` is True. Source
    battery_data's bms_fault_code column is entirely empty in
    normal_operations, so pandas infers it as float64 (all-NaN) - both a
    plain `np.where(roll, "SOME_CODE", battery.loc[mask_b, "bms_fault_code"])`
    and a direct string assignment raise/coerce badly against a float64
    column on this pandas version. Cast the column to object once (a no-op
    if it's already been cast by an earlier call) so a subsequent string
    assignment lands cleanly - leaves untouched rows as NaN, not the
    literal string 'nan'."""
    if battery["bms_fault_code"].dtype != object:
        battery["bms_fault_code"] = battery["bms_fault_code"].astype(object)
    idx = battery.index[mask_b][roll]
    if len(idx) == 0:
        return
    battery.loc[idx, "bms_fault_code"] = rng.choice(["BMS_CELL_IMBALANCE", "BMS_OVERTEMP"], size=len(idx))


def degrade_critical_dock(charger: pd.DataFrame, battery: pd.DataFrame, dock_id: str, mask_c: pd.Series,
                           mask_b: pd.Series, fraction_c: np.ndarray, fraction_b: np.ndarray,
                           rng: np.random.Generator) -> None:
    """Comprehensive, multi-dimension degradation for a dock deliberately
    chosen to land in CRITICAL health (<50) / CRITICAL risk (>=81) -
    unlike degrade_cooling/degrade_charging/degrade_connectivity above,
    which each touch only one health dimension fully and one or two others
    partially (by design - they're meant to tell a single-cause story).

    Investigated in-session: the health score is a weighted average across
    5 dimensions (ai/engines/health.py), and even a maxed-out single-
    category injection leaves 2-3 dimensions untouched at 100, which
    structurally caps the overall score well above the CRITICAL line no
    matter how hard that one category is pushed. A genuinely near-failure
    asset in the real world usually shows compounding symptoms across
    several subsystems anyway, so this touches every dimension's full
    metric pair at once rather than just one signal - both more realistic
    for "this asset is actually about to fail" and the only way to
    actually cross the threshold.
    """
    was_active_c = np.asarray(charger.loc[mask_c, "output_current_a"] > 0)

    # temperature dimension (both charger_temperature_mean and
    # battery_temperature_mean - HEALTH_CHECKS["temperature"])
    charger.loc[mask_c, "charger_temperature_c"] += fraction_c * 30.0
    battery.loc[mask_b, "temperature_avg_c"] += fraction_b * 11.0
    battery.loc[mask_b, "temperature_max_c"] += fraction_b * 13.0

    # charging dimension (both charging_duration_mean and efficiency_mean)
    active_eff = mask_c & (charger["charging_duration_sec"] > 0)
    charger.loc[active_eff, "efficiency_percent"] = (
        charger.loc[active_eff, "efficiency_percent"]
        - fraction_c[np.asarray(charger.loc[mask_c, "charging_duration_sec"] > 0)] * 45.0
    ).clip(lower=35.0)
    charger.loc[mask_c, "charging_duration_sec"] = (
        charger.loc[mask_c, "charging_duration_sec"] * (1 + fraction_c * 0.55)
    ).round().astype(int)

    # electrical dimension (both output_current_std and cell_voltage_delta_mean)
    _add_current_noise(charger, mask_c, fraction_c, 1.8, rng)
    battery.loc[mask_b, "cell_voltage_delta_v"] += fraction_b * 0.28

    # connectivity dimension (offline_rate). Kept moderate (not the ~0.7
    # peak the other degrade_* functions use) and the dock's single LATEST
    # reading is forced back online below - get_charger_status() (backend/
    # repository.py) treats "no current communication" as Offline
    # regardless of health classification, which would otherwise override
    # this dock's CRITICAL health/risk with an Offline label on whichever
    # run happens to roll OFFLINE for the last timestamp. offline_rate this
    # elevated (~20% of a week, vs a healthy baseline near 0-2%) already
    # crashes the connectivity dimension via z-score without needing the
    # asset to look currently unreachable.
    offline_roll = rng.random(mask_c.sum()) < (fraction_c * 0.2)
    charger.loc[mask_c, "communication_status"] = np.where(
        offline_roll, "OFFLINE", charger.loc[mask_c, "communication_status"]
    )
    last_idx = charger.loc[mask_c, "timestamp"].idxmax()
    charger.loc[last_idx, "communication_status"] = "ONLINE"

    # operational dimension (swap_success_rate handled via
    # degrade_station_performance() below; alert_count/fault_count here)
    fault_roll = rng.random(mask_c.sum()) < (fraction_c * 0.35)
    charger.loc[mask_c, "fault_code"] = np.where(fault_roll, "CHG_TEMP_HIGH", charger.loc[mask_c, "fault_code"])
    bms_roll = rng.random(mask_b.sum()) < (fraction_b * 0.25)
    _set_bms_fault(battery, mask_b, bms_roll, rng)
    _ = was_active_c  # kept for parity/readability with _add_current_noise's own masking


def degrade_critical_battery(battery: pd.DataFrame, charger: pd.DataFrame, battery_id: str,
                              window_start: pd.Timestamp, window_end: pd.Timestamp,
                              rng: np.random.Generator) -> None:
    """Comprehensive per-BATTERY degradation, independent of whichever dock
    the battery happened to be sitting in - a battery moves between docks
    via swaps (see ai/features/battery_engineering.py), so a dock-keyed
    injection like degrade_critical_dock() above would smear its effect
    across whichever OTHER batteries also passed through that dock,
    diluting all of them rather than reliably crashing the one battery of
    interest. Filtering battery_data/charger_data by battery_id directly
    sidesteps that entirely.

    Touches all 5 of the battery health engine's dimensions
    (ai/engines/battery_health.py): thermal, cell_balance, capacity,
    charging_electrical, operational - same "compounding symptoms" reasoning
    as degrade_critical_dock()."""
    mask_b = (battery["battery_id"] == battery_id) & (battery["timestamp"] >= window_start)
    fraction_b = ramp_fraction(battery.loc[mask_b, "timestamp"], window_start, window_end)

    battery.loc[mask_b, "temperature_avg_c"] += fraction_b * 13.0  # thermal
    battery.loc[mask_b, "temperature_max_c"] += fraction_b * 15.0
    battery.loc[mask_b, "cell_voltage_delta_v"] += fraction_b * 0.30  # cell_balance
    battery.loc[mask_b, "soh_percent"] = (battery.loc[mask_b, "soh_percent"] - fraction_b * 22.0).clip(lower=55.0)  # capacity
    bms_roll = rng.random(mask_b.sum()) < (fraction_b * 0.3)  # operational
    _set_bms_fault(battery, mask_b, bms_roll, rng)

    # charging_electrical - the battery's OWN charging sessions, wherever
    # they happened, not a specific dock's telemetry.
    mask_c = (charger["battery_id"] == battery_id) & (charger["timestamp"] >= window_start)
    fraction_c = ramp_fraction(charger.loc[mask_c, "timestamp"], window_start, window_end)
    active_eff = mask_c & (charger["charging_duration_sec"] > 0)
    charger.loc[active_eff, "efficiency_percent"] = (
        charger.loc[active_eff, "efficiency_percent"]
        - fraction_c[np.asarray(charger.loc[mask_c, "charging_duration_sec"] > 0)] * 40.0
    ).clip(lower=35.0)
    _add_current_noise(charger, mask_c, fraction_c, 1.6, rng)


def degrade_station_performance(swaps: pd.DataFrame, dock_id: str, window_start: pd.Timestamp, scale: float,
                                 rng: np.random.Generator) -> None:
    involved = (swaps["accepted_dock_id"] == dock_id) | (swaps["released_dock_id"] == dock_id)
    tail = involved & (swaps["timestamp_start"] >= window_start) & (swaps["swap_status"] == "SUCCESS")
    idx = swaps.index[tail]
    n_fail = int(len(idx) * scale * 0.55)  # was 0.4 - too weak for MEDIUM/LOW severity to clear detection threshold
    if n_fail == 0:
        return
    fail_idx = rng.choice(idx, size=n_fail, replace=False)
    swaps.loc[fail_idx, "swap_status"] = "FAILED"
    swaps.loc[fail_idx, "failure_reason"] = rng.choice(SWAP_FAILURE_REASONS, size=n_fail)


def add_alerts(peripheral: pd.DataFrame, station_id: str, dock_id: str, scenario: str,
                window_start: pd.Timestamp, window_end: pd.Timestamp, scale: float,
                rng: np.random.Generator) -> pd.DataFrame:
    if scenario not in ALERT_VOCAB:
        return peripheral
    description, severity = ALERT_VOCAB[scenario]
    n_alerts = max(1, int(scale * 6))
    offsets = rng.uniform(0, (window_end - window_start).total_seconds(), size=n_alerts)
    timestamps = [window_start + pd.Timedelta(seconds=float(o)) for o in offsets]
    rows = pd.DataFrame(
        {
            "timestamp": timestamps,
            "station_id": station_id,
            "peripheral_type": "ALERT",
            "peripheral_id": [f"ALERT{rng.integers(100, 999)}" for _ in range(n_alerts)],
            "dock_id": dock_id,
            "parameter": "fault_code",
            "value": description.upper().replace(" ", "_"),
            "unit": None,
            "status": "ACTIVE",
            "severity": severity,
            "event_code": [f"E{rng.integers(100, 999)}" for _ in range(n_alerts)],
            "description": description,
        }
    )
    return pd.concat([peripheral, rows], ignore_index=True)


def main() -> None:
    source_dir = settings.datasets_dir / SOURCE_DATASET
    target_dir = settings.datasets_dir / TARGET_DATASET
    target_dir.mkdir(parents=True, exist_ok=True)

    charger = pd.read_csv(source_dir / "charger_data.csv", parse_dates=["timestamp"])
    battery = pd.read_csv(source_dir / "battery_data.csv", parse_dates=["timestamp"])
    swaps = pd.read_csv(source_dir / "swap_records.csv", parse_dates=["timestamp_start", "timestamp_end"])
    peripheral = pd.read_csv(source_dir / "peripheral_data.csv", parse_dates=["timestamp"])
    station_dock_master = pd.read_csv(source_dir / "station_dock_master.csv")

    pack = pd.read_csv(SCENARIO_PACK_CSV)  # asset_id, scenario, severity, duration_days

    window_end = charger["timestamp"].max()
    window_start = window_end - pd.Timedelta(days=DEGRADE_DAYS)

    for _, row in pack.iterrows():
        # asset_id "QIS-001-05" -> dock_id "D05"
        dock_id = "D" + row["asset_id"].split("-")[-1]
        scenario = row["scenario"]
        scale = SEVERITY_SCALE[row["severity"].upper()]
        station_id = station_dock_master.loc[station_dock_master["dock_id"] == dock_id, "station_id"].iloc[0]
        rng = rng_for(row["asset_id"])  # independent per asset - see rng_for() docstring

        mask_c = (charger["dock_id"] == dock_id) & (charger["timestamp"] >= window_start)
        mask_b = (battery["dock_id"] == dock_id) & (battery["timestamp"] >= window_start)
        fraction_c = ramp_fraction(charger.loc[mask_c, "timestamp"], window_start, window_end)
        fraction_b = ramp_fraction(battery.loc[mask_b, "timestamp"], window_start, window_end)

        if row["asset_id"] in CRITICAL_DOCK_ASSET_IDS:
            # Overrides whatever single-category scenario the pack assigned
            # this dock - see degrade_critical_dock()'s docstring for why a
            # single category structurally can't reach CRITICAL health/risk.
            degrade_critical_dock(charger, battery, dock_id, mask_c, mask_b, fraction_c, fraction_b, rng)
            degrade_station_performance(swaps, dock_id, window_start, 1.4, rng)
            peripheral = add_alerts(peripheral, station_id, dock_id, "critical", window_start, window_end, 1.5, rng)
            print(f"  {row['asset_id']} ({dock_id}): CRITICAL (multi-dimension) - degraded")
            continue

        if scenario == "cooling":
            degrade_cooling(charger, battery, dock_id, mask_c, mask_b, fraction_c, fraction_b, scale, rng)
        elif scenario == "charging":
            degrade_charging(charger, battery, dock_id, mask_c, mask_b, fraction_c, fraction_b, scale, rng)
        elif scenario == "connectivity":
            degrade_connectivity(charger, dock_id, mask_c, fraction_c, scale, rng)
        elif scenario == "station_performance":
            degrade_station_performance(swaps, dock_id, window_start, scale, rng)

        peripheral = add_alerts(peripheral, station_id, dock_id, scenario, window_start, window_end, scale, rng)

        print(f"  {row['asset_id']} ({dock_id}): {scenario} @ {row['severity']} - degraded")

    for battery_id in CRITICAL_BATTERY_IDS:
        degrade_critical_battery(battery, charger, battery_id, window_start, window_end, rng_for(battery_id))
        print(f"  {battery_id}: CRITICAL (multi-dimension) - degraded")

    charger.to_csv(target_dir / "charger_data.csv", index=False)
    battery.to_csv(target_dir / "battery_data.csv", index=False)
    swaps.to_csv(target_dir / "swap_records.csv", index=False)
    peripheral.to_csv(target_dir / "peripheral_data.csv", index=False)
    station_dock_master.to_csv(target_dir / "station_dock_master.csv", index=False)
    if (source_dir / "dataset_summary.csv").exists():
        (target_dir / "dataset_summary.csv").write_text((source_dir / "dataset_summary.csv").read_text())

    print(f"\nWrote degraded dataset to {target_dir}")


if __name__ == "__main__":
    main()
