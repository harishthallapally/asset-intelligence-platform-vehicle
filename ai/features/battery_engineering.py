"""
Battery-level daily feature engineering.

Unlike the dock-level pipeline (ai/features/engineering.py), this does NOT
need a dock/asset_master mapping step - battery_data and charger_data both
carry battery_id directly (a battery moves between docks via swaps, so
grouping by dock would mix different batteries' histories together; grouping
by battery_id follows the physical asset that actually degrades).

Output shape matches the dock-level daily_features exactly (asset_id, date,
+ metric columns) so the existing compute_baselines()/compute_latest_window()/
compute_trends() in ai/features/baselines.py work unchanged - just pass
BATTERY_BASELINE_METRICS / BATTERY_TREND_METRICS instead of the dock-level
defaults. `asset_id` here holds a battery_id; kept as `asset_id` rather than
renamed so every generic engine function keeps working without a special case.
"""

from __future__ import annotations

import pandas as pd

# Metrics used for battery baseline comparison and downstream engines.
BATTERY_BASELINE_METRICS = [
    "battery_temperature_mean",
    "battery_temperature_max",
    "soc_mean",
    "soh_mean",
    "voltage_mean",
    "voltage_std",
    "cell_voltage_delta_mean",
    "cell_voltage_delta_max",
    "bms_fault_count",
    "charging_duration_mean",
    "efficiency_mean",
    "efficiency_min",
    "output_current_std",
    "charger_fault_count",
    "swap_count",
    "swap_success_rate",
    "swap_duration_mean",
]

TREND_METRICS = [
    "battery_temperature_mean",
    "cell_voltage_delta_mean",
    "soh_mean",
    "efficiency_mean",
    "output_current_std",
    "swap_success_rate",
]


def build_battery_telemetry_daily(battery_data: pd.DataFrame) -> pd.DataFrame:
    """Battery's own BMS telemetry, grouped by (battery_id, date)."""
    df = battery_data.copy()
    df["date"] = df["timestamp"].dt.date
    df = df.rename(columns={"battery_id": "asset_id"})
    # Precomputed boolean column + native "sum", not `lambda s: s.notna().sum()`
    # inside .agg() - pandas silently runs any custom lambda through its
    # slow per-group Python fallback instead of a vectorized (Cython)
    # reduction, even though it looks vectorized (same trap as
    # ai/features/baselines.py's compute_baselines() - see its docstring
    # note; confirmed here too by profiling, and this was in fact the
    # single largest cost in the whole /demo/reset pipeline at
    # multi-station scale, bigger than every scoring engine combined).
    df["_has_bms_fault"] = df["bms_fault_code"].notna()

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        battery_temperature_mean=("temperature_avg_c", "mean"),
        battery_temperature_max=("temperature_max_c", "max"),
        soc_mean=("soc_percent", "mean"),
        soh_mean=("soh_percent", "mean"),
        voltage_mean=("voltage_v", "mean"),
        voltage_std=("voltage_v", "std"),
        cell_voltage_delta_mean=("cell_voltage_delta_v", "mean"),
        cell_voltage_delta_max=("cell_voltage_delta_v", "max"),
        bms_fault_count=("_has_bms_fault", "sum"),
    )


# Charger states in which power is actually flowing, and therefore the only
# ones where efficiency and charging duration mean anything.
#
# An IDLE or OFFLINE charger reports efficiency_percent = 0. That is not 0%
# efficiency, it is "no power is moving, the question does not apply" - and 29%
# of all charger rows are in that state. Averaging them in dragged every
# battery's efficiency_mean toward zero and, where a pack's only dock time that
# day happened to be idle, produced a flat 0.0 that read as a catastrophic
# charger fault. efficiency_mean feeds ai/engines/battery_health.py, so this
# was quietly depressing health scores across the fleet.
#
# FAULT is deliberately INCLUDED: those rows carry real efficiency readings
# (54-94%), power was flowing, and excluding them would hide exactly the
# degradation the platform exists to catch.
#
# Same trap and same fix as ai/features/charger_engineering.py's under-load
# split and ai/features/vehicle_engineering.py's driving-rows-only split.
POWERED_CHARGER_STATES = ("CHARGING", "COMPLETED", "FAULT")


def build_battery_charging_daily(charger_data: pd.DataFrame) -> pd.DataFrame:
    """The battery's own charging sessions, wherever/whichever charger it
    used that day - grouped by (battery_id, date), not by dock/charger."""
    df = charger_data.copy()
    df = df[df["battery_id"].notna()]
    df["date"] = df["timestamp"].dt.date
    df = df.rename(columns={"battery_id": "asset_id"})
    df["_has_charger_fault"] = df["fault_code"].notna()  # see build_battery_telemetry_daily()'s note

    # Fault count is over EVERY row - a fault raised on an idle charger is
    # still a fault, and counting it only while charging would undercount the
    # reliability signal.
    faults = df.groupby(["asset_id", "date"], as_index=False).agg(
        charger_fault_count=("_has_charger_fault", "sum"),
    )

    # The power metrics are over powered rows only - see POWERED_CHARGER_STATES.
    powered = df[df["charger_status"].isin(POWERED_CHARGER_STATES)]
    metrics = powered.groupby(["asset_id", "date"], as_index=False).agg(
        charging_duration_mean=("charging_duration_sec", "mean"),
        efficiency_mean=("efficiency_percent", "mean"),
        efficiency_min=("efficiency_percent", "min"),
        output_current_std=("output_current_a", "std"),
    )

    # Outer join: a day spent entirely idle still produces a row (so a charger
    # fault on it is not lost), with the power metrics left NULL rather than
    # zeroed - "it never charged" is not "it charged at 0% efficiency".
    return faults.merge(metrics, on=["asset_id", "date"], how="outer")


def build_battery_swap_daily(swap_records: pd.DataFrame) -> pd.DataFrame:
    """Swap activity for this battery, whether it was the incoming or the
    released battery in that swap event."""
    incoming = swap_records.copy()
    incoming["date"] = incoming["timestamp_start"].dt.date
    incoming = incoming.rename(columns={"incoming_battery_id": "asset_id"})

    released = swap_records.copy()
    released["date"] = released["timestamp_start"].dt.date
    released = released.rename(columns={"released_battery_id": "asset_id"})

    combined = pd.concat([incoming, released], ignore_index=True)
    combined = combined[combined["asset_id"].notna()]
    combined["_is_success"] = combined["swap_status"] == "SUCCESS"  # see build_battery_telemetry_daily()'s note

    return combined.groupby(["asset_id", "date"], as_index=False).agg(
        swap_count=("swap_id", "count"),
        swap_success_rate=("_is_success", "mean"),
        swap_duration_mean=("swap_duration_sec", "mean"),
    )


def build_battery_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    telemetry_daily = build_battery_telemetry_daily(tables["battery_data"])
    charging_daily = build_battery_charging_daily(tables["charger_data"])
    swap_daily = build_battery_swap_daily(tables["swap_records"])

    daily = telemetry_daily.merge(charging_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(swap_daily, on=["asset_id", "date"], how="outer")

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    count_cols = ["bms_fault_count", "charger_fault_count", "swap_count"]
    for col in count_cols:
        if col in daily.columns:
            daily[col] = daily[col].fillna(0)

    return daily
