"""
Charger-level daily feature engineering.

Distinct from the dock-level pipeline (ai/features/engineering.py) even though
a charger maps 1:1 to a dock in station_dock_master. The dock engine scores a
dock *slot* - it deliberately mixes charger-side and battery-side signals
(battery_temperature_mean, cell_voltage_delta_mean) because a slot's health is
about whether swaps complete there. This module scores the charger *unit*:
only the power-electronics signals that say whether the charger itself is
failing (conversion efficiency, output delivery, input supply quality, thermal,
faults/comms). That separation is why the two engines legitimately disagree,
and why a fleet can have healthy docks fed by a degrading charger.

Two aggregation groups, and the split matters:

  - "under load": rows where the charger is actually CHARGING. efficiency,
    output voltage/current/power and charger temperature are all ~0 or idle-
    valued when it is not, so averaging across idle rows destroys the signal -
    measured on this dataset, fleet efficiency reads 68.3% across all rows vs
    96.1% across charging rows only, a 28-point distortion that would swamp
    any real degradation.
  - "availability": rows regardless of status - offline_rate, fault_count and
    utilisation are precisely about time spent NOT charging, so they must see
    every row.

`asset_id` holds a composite "<station_id>-<charger_id>" (e.g. QIS001-CHG01):
charger_id is only unique WITHIN a station (see _add_asset_id()'s docstring in
ai/features/engineering.py), and the column is named asset_id - not charger_id -
so the generic compute_baselines()/compute_latest_window()/compute_trends() in
ai/features/baselines.py and every scoring engine work unchanged, exactly as
the battery and station pipelines do.
"""

from __future__ import annotations

import pandas as pd

# Metrics used for charger baseline comparison and downstream engines.
CHARGER_BASELINE_METRICS = [
    "charger_temperature_mean",
    "charger_temperature_max",
    "efficiency_mean",
    "efficiency_min",
    "output_voltage_mean",
    "output_current_mean",
    "output_current_std",
    "output_power_mean",
    "input_voltage_mean",
    "input_voltage_std",
    "input_power_mean",
    "energy_delivered_sum",
    "charging_duration_mean",
    "session_count",
    "offline_rate",
    "fault_count",
    "utilisation_rate",
]

TREND_METRICS = [
    "charger_temperature_mean",
    "efficiency_mean",
    "output_power_mean",
    "output_current_std",
    "offline_rate",
    "fault_count",
]

CHARGING_STATUS = "CHARGING"
OFFLINE_COMMUNICATION_STATUS = "OFFLINE"


def build_charger_asset_id(df: pd.DataFrame) -> pd.Series:
    """Fleet-unique charger key - see the module docstring.

    "<station_id>-<charger_id>" for a charger that sits in a station's dock,
    because charger_id is only unique within a station. A STANDALONE charger
    belongs to no station and no dock (fleet depots, customer sites, roadside
    kiosks - see scripts/generate_standalone_chargers.py): its station_id is
    null and its charger_id is already fleet-unique, so the key is the
    charger_id alone. Prefixing those with the string "nan" would be the
    silent failure here - they would score perfectly well under a key that
    matches nothing in the registry.
    """
    station = df["station_id"].astype("string")
    charger = df["charger_id"].astype("string")
    standalone = station.isna() | (station.str.strip() == "")
    return (charger.where(standalone, station + "-" + charger)).astype(str)


def build_charger_load_daily(charger_data: pd.DataFrame) -> pd.DataFrame:
    """Power-electronics behaviour while the charger is actually delivering
    charge. See the module docstring for why idle rows are excluded here."""
    df = charger_data[charger_data["charger_status"] == CHARGING_STATUS].copy()
    if df.empty:
        return pd.DataFrame(columns=["asset_id", "date"])
    df["asset_id"] = build_charger_asset_id(df)
    df["date"] = df["timestamp"].dt.date

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        charger_temperature_mean=("charger_temperature_c", "mean"),
        charger_temperature_max=("charger_temperature_c", "max"),
        efficiency_mean=("efficiency_percent", "mean"),
        efficiency_min=("efficiency_percent", "min"),
        output_voltage_mean=("output_voltage_v", "mean"),
        output_current_mean=("output_current_a", "mean"),
        output_current_std=("output_current_a", "std"),
        output_power_mean=("output_power_kw", "mean"),
        input_voltage_mean=("input_voltage_v", "mean"),
        input_voltage_std=("input_voltage_v", "std"),
        input_power_mean=("input_power_kw", "mean"),
        energy_delivered_sum=("energy_delivered_kwh", "sum"),
        charging_duration_mean=("charging_duration_sec", "mean"),
        session_count=("charging_session_id", "nunique"),
    )


def build_charger_availability_daily(charger_data: pd.DataFrame) -> pd.DataFrame:
    """Uptime/fault behaviour across EVERY reading, charging or not - these
    metrics are about time spent unavailable, so filtering to charging rows
    would define the problem away."""
    df = charger_data.copy()
    df["asset_id"] = build_charger_asset_id(df)
    df["date"] = df["timestamp"].dt.date
    # Precomputed boolean columns + native "sum"/"mean" rather than a lambda
    # inside .agg() - pandas routes any custom lambda through its slow
    # per-group Python fallback (see ai/features/battery_engineering.py's
    # build_battery_telemetry_daily() for the full note; it was the single
    # largest cost in the whole reset pipeline before it was fixed there).
    df["_has_fault"] = df["fault_code"].notna()
    df["_is_offline"] = df["communication_status"] == OFFLINE_COMMUNICATION_STATUS
    df["_is_charging"] = df["charger_status"] == CHARGING_STATUS

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        fault_count=("_has_fault", "sum"),
        offline_rate=("_is_offline", "mean"),
        utilisation_rate=("_is_charging", "mean"),
        reading_count=("timestamp", "count"),
    )


def build_charger_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    charger_data = tables["charger_data"]
    load_daily = build_charger_load_daily(charger_data)
    availability_daily = build_charger_availability_daily(charger_data)

    # Outer join: a charger that was offline/idle all day has availability
    # rows but no load rows, and still needs to appear (that IS the signal).
    daily = availability_daily.merge(load_daily, on=["asset_id", "date"], how="outer")

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    for col in ("fault_count", "session_count", "energy_delivered_sum"):
        if col in daily.columns:
            daily[col] = daily[col].fillna(0)

    return daily
