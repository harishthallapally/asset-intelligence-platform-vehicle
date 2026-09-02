from __future__ import annotations

import pandas as pd


def _add_asset_id(df: pd.DataFrame, dock_col: str, asset_master: pd.DataFrame) -> pd.DataFrame:
    """Join on (station_id, dock_col) - dock_id (and charger_id) are only
    unique WITHIN a station (see build_asset_master()'s docstring in
    ai/ingestion/pipeline.py), so a dock_id-only join silently merges rows
    from different stations together the moment more than one station
    shares the same dock numbering (e.g. every station has a "D01")."""
    mapping = asset_master[["station_id", "dock_id", "asset_id"]].rename(columns={"dock_id": dock_col})
    out = df.merge(mapping, on=["station_id", dock_col], how="left")
    return out.dropna(subset=["asset_id"])


def build_charger_daily(charger_data: pd.DataFrame, asset_master: pd.DataFrame) -> pd.DataFrame:
    df = charger_data.copy()
    df["date"] = df["timestamp"].dt.date
    df = _add_asset_id(df, "dock_id", asset_master)
    # Precomputed boolean columns + native "mean"/"sum", not a `lambda`
    # inside .agg() - pandas silently runs any custom lambda through its
    # slow per-group Python fallback instead of a vectorized (Cython)
    # reduction, even though it looks vectorized. Confirmed by profiling to
    # be the single largest cost in the whole /demo/reset pipeline at
    # multi-station scale (bigger than every scoring engine combined) -
    # same trap fixed for compute_baselines() in ai/features/baselines.py;
    # see that function's docstring note for the full explanation.
    df["_offline"] = df["communication_status"] == "OFFLINE"
    df["_has_fault"] = df["fault_code"].notna()
    df["_charging"] = df["charger_status"] == "CHARGING"

    grouped = df.groupby(["asset_id", "date"], as_index=False).agg(
        charger_temperature_mean=("charger_temperature_c", "mean"),
        charger_temperature_max=("charger_temperature_c", "max"),
        charger_temperature_std=("charger_temperature_c", "std"),
        ambient_temperature_mean=("ambient_temperature_c", "mean"),
        charging_duration_mean=("charging_duration_sec", "mean"),
        charging_duration_max=("charging_duration_sec", "max"),
        output_current_mean=("output_current_a", "mean"),
        output_current_std=("output_current_a", "std"),
        efficiency_mean=("efficiency_percent", "mean"),
        efficiency_min=("efficiency_percent", "min"),
        offline_rate=("_offline", "mean"),
        fault_count=("_has_fault", "sum"),
        charging_sessions=("_charging", "sum"),
    )
    return grouped


def build_battery_daily(battery_data: pd.DataFrame, asset_master: pd.DataFrame) -> pd.DataFrame:
    df = battery_data.copy()
    df["date"] = df["timestamp"].dt.date
    df = _add_asset_id(df, "dock_id", asset_master)
    df["_has_bms_fault"] = df["bms_fault_code"].notna()  # see build_charger_daily()'s note

    grouped = df.groupby(["asset_id", "date"], as_index=False).agg(
        battery_temperature_mean=("temperature_avg_c", "mean"),
        battery_temperature_max=("temperature_max_c", "max"),
        battery_temperature_std=("temperature_avg_c", "std"),
        cell_voltage_delta_mean=("cell_voltage_delta_v", "mean"),
        cell_voltage_delta_max=("cell_voltage_delta_v", "max"),
        soh_mean=("soh_percent", "mean"),
        battery_charging_duration_mean=("charging_duration_sec", "mean"),
        bms_fault_count=("_has_bms_fault", "sum"),
    )
    return grouped


def build_swap_daily(swap_records: pd.DataFrame, asset_master: pd.DataFrame) -> pd.DataFrame:
    """Aggregate swap metrics per dock (accepted + released activity). Joins
    on (station_id, dock_id) - see _add_asset_id()'s docstring above for why
    a dock_id-only join isn't safe once more than one station exists."""
    mapping = asset_master[["station_id", "dock_id", "asset_id"]]

    accepted = swap_records.copy()
    accepted["date"] = accepted["timestamp_start"].dt.date
    accepted = accepted.merge(
        mapping.rename(columns={"dock_id": "accepted_dock_id"}), on=["station_id", "accepted_dock_id"], how="left"
    )
    accepted = accepted.dropna(subset=["asset_id"])

    released = swap_records.copy()
    released["date"] = released["timestamp_start"].dt.date
    released = released.merge(
        mapping.rename(columns={"dock_id": "released_dock_id"}), on=["station_id", "released_dock_id"], how="left"
    )
    released = released.dropna(subset=["asset_id"])

    combined = pd.concat([accepted, released], ignore_index=True)
    combined["_is_success"] = combined["swap_status"] == "SUCCESS"  # see build_charger_daily()'s note
    combined["_is_failed"] = combined["swap_status"] == "FAILED"

    grouped = combined.groupby(["asset_id", "date"], as_index=False).agg(
        swap_count=("swap_id", "count"),
        swap_success_rate=("_is_success", "mean"),
        swap_failed_count=("_is_failed", "sum"),
        swap_duration_mean=("swap_duration_sec", "mean"),
    )
    return grouped


def build_peripheral_daily(peripheral_data: pd.DataFrame, asset_master: pd.DataFrame) -> pd.DataFrame:
    df = peripheral_data.copy()
    df["date"] = df["timestamp"].dt.date
    # Station-level peripherals (HVAC) have empty dock_id — keep only dock-linked events
    df = df[df["dock_id"].notna() & (df["dock_id"] != "")]
    df = _add_asset_id(df, "dock_id", asset_master)

    alerts = df[df["peripheral_type"] == "ALERT"].copy()
    alerts["_warning"] = alerts["severity"] == "WARNING"  # see build_charger_daily()'s note
    alerts["_critical"] = alerts["severity"] == "CRITICAL"
    grouped = alerts.groupby(["asset_id", "date"], as_index=False).agg(
        alert_count=("event_code", "count"),
        warning_alert_count=("_warning", "sum"),
        critical_alert_count=("_critical", "sum"),
    )
    return grouped


def build_asset_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    asset_master = tables["asset_master"]

    charger_daily = build_charger_daily(tables["charger_data"], asset_master)
    battery_daily = build_battery_daily(tables["battery_data"], asset_master)
    swap_daily = build_swap_daily(tables["swap_records"], asset_master)
    peripheral_daily = build_peripheral_daily(tables["peripheral_data"], asset_master)

    # Full outer join on asset_id + date so no activity day is dropped
    daily = charger_daily.merge(battery_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(swap_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(peripheral_daily, on=["asset_id", "date"], how="outer")

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    # Fill count columns with 0 where no events occurred
    count_cols = [
        "fault_count",
        "bms_fault_count",
        "swap_count",
        "swap_failed_count",
        "alert_count",
        "warning_alert_count",
        "critical_alert_count",
    ]
    for col in count_cols:
        if col in daily.columns:
            daily[col] = daily[col].fillna(0)

    return daily
