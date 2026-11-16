"""
Station-level daily feature engineering.

Unlike the dock-level pipeline (ai/features/engineering.py) and the
battery-level pipeline (ai/features/battery_engineering.py), a station has no
existing per-asset telemetry of its own to reuse - it's built by re-grouping
the same three raw tables at station_id/date granularity instead of
dock_id/date, PLUS peripheral signal that no other engine in this codebase
ever consumes: build_peripheral_daily() in ai/features/engineering.py
explicitly drops HVAC readings ("Station-level peripherals (HVAC) have empty
dock_id - keep only dock-linked events") and only ever looks at ALERT-type
events, never DOOR. This is HVAC and DOOR peripheral telemetry's only
consumer anywhere in the pipeline.

Dimensions map to requirements §6.4's "Station Performance Degradation"
scenario: swap success ↓, charging duration ↑, error events ↑, station
throughput ↓ - plus an environment dimension from HVAC.

Output shape matches the dock/battery daily_features exactly (asset_id,
date, + metric columns) so compute_baselines()/compute_latest_window()/
compute_trends() in ai/features/baselines.py work unchanged - just pass
STATION_BASELINE_METRICS/STATION_MAX_METRICS/TREND_METRICS. `asset_id` here
holds a station_id.
"""

from __future__ import annotations

import pandas as pd

STATION_BASELINE_METRICS = [
    "charging_duration_mean",
    "charger_fault_count",
    "swap_count",
    "swap_success_rate",
    "swap_failed_count",
    "swap_duration_mean",
    "hvac_temperature_mean",
    "hvac_temperature_max",
    "hvac_humidity_mean",
    "door_event_count",
    "alert_count",
    "warning_alert_count",
    "critical_alert_count",
]

# Window-scoring uses the single worst day within the window for these,
# rather than the window's mean - same "worst single day" convention as the
# dock-level engine's default max_metrics (ai/features/baselines.py).
STATION_MAX_METRICS = ["hvac_temperature_max", "critical_alert_count", "charger_fault_count", "swap_failed_count"]

TREND_METRICS = [
    "swap_count",
    "swap_success_rate",
    "charging_duration_mean",
    "hvac_temperature_mean",
    "alert_count",
]


def build_station_charging_daily(charger_data: pd.DataFrame) -> pd.DataFrame:
    """Station-wide charging telemetry, averaged across every charger at the
    station rather than per-dock - "Charging duration ↑" from requirements
    §6.4."""
    df = charger_data.copy()
    # Standalone chargers (no station, no dock - see
    # scripts/generate_standalone_chargers.py) share this table with the
    # station-bound ones. groupby() would drop their null key anyway, but
    # relying on that is how a future dropna=False quietly invents a station.
    df = df[df["station_id"].notna() & (df["station_id"].astype(str).str.strip() != "")]
    df["date"] = df["timestamp"].dt.date
    df = df.rename(columns={"station_id": "asset_id"})
    # Precomputed boolean + native "sum", not a `lambda` inside .agg() - see
    # ai/features/engineering.py's build_charger_daily() for why (pandas
    # silently runs any custom lambda through its slow per-group Python
    # fallback instead of a vectorized reduction).
    df["_has_fault"] = df["fault_code"].notna()

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        charging_duration_mean=("charging_duration_sec", "mean"),
        charger_fault_count=("_has_fault", "sum"),
    )


def build_station_swap_daily(swap_records: pd.DataFrame) -> pd.DataFrame:
    """Station-wide swap throughput - "Swap success ↓" / "Station throughput
    ↓" from requirements §6.4. Each swap event already carries station_id
    directly - no accepted/released dock split needed, unlike the dock-level
    build_swap_daily()."""
    df = swap_records.copy()
    df["date"] = df["timestamp_start"].dt.date
    df = df.rename(columns={"station_id": "asset_id"})
    df["_is_success"] = df["swap_status"] == "SUCCESS"  # see build_station_charging_daily()'s note
    df["_is_failed"] = df["swap_status"] == "FAILED"

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        swap_count=("swap_id", "count"),
        swap_success_rate=("_is_success", "mean"),
        swap_failed_count=("_is_failed", "sum"),
        swap_duration_mean=("swap_duration_sec", "mean"),
    )


def build_station_peripheral_daily(peripheral_data: pd.DataFrame) -> pd.DataFrame:
    """Every peripheral_type - HVAC, DOOR, ALERT - grouped by station,
    regardless of dock_id (HVAC rows have none at all). "Error events ↑"
    from requirements §6.4 = alert_count here."""
    df = peripheral_data.copy()
    df["date"] = df["timestamp"].dt.date
    df = df.rename(columns={"station_id": "asset_id"})
    df["value_numeric"] = pd.to_numeric(df["value"], errors="coerce")

    hvac_temp = df[(df["peripheral_type"] == "HVAC") & (df["parameter"] == "temperature")]
    hvac_humidity = df[(df["peripheral_type"] == "HVAC") & (df["parameter"] == "humidity")]
    door = df[df["peripheral_type"] == "DOOR"]
    alerts = df[df["peripheral_type"] == "ALERT"].copy()
    alerts["_warning"] = alerts["severity"] == "WARNING"  # see build_station_charging_daily()'s note
    alerts["_critical"] = alerts["severity"] == "CRITICAL"

    temp_daily = hvac_temp.groupby(["asset_id", "date"], as_index=False).agg(
        hvac_temperature_mean=("value_numeric", "mean"),
        hvac_temperature_max=("value_numeric", "max"),
    )
    humidity_daily = hvac_humidity.groupby(["asset_id", "date"], as_index=False).agg(
        hvac_humidity_mean=("value_numeric", "mean"),
    )
    # Count of rows, not of event_code - DOOR/HVAC rows rarely populate
    # event_code (that field is really an ALERT-type concept), so counting
    # it here would silently undercount door activity.
    door_daily = door.groupby(["asset_id", "date"], as_index=False).agg(
        door_event_count=("timestamp", "count"),
    )
    alert_daily = alerts.groupby(["asset_id", "date"], as_index=False).agg(
        alert_count=("timestamp", "count"),
        warning_alert_count=("_warning", "sum"),
        critical_alert_count=("_critical", "sum"),
    )

    daily = temp_daily.merge(humidity_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(door_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(alert_daily, on=["asset_id", "date"], how="outer")
    return daily


def build_station_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    charging_daily = build_station_charging_daily(tables["charger_data"])
    swap_daily = build_station_swap_daily(tables["swap_records"])
    peripheral_daily = build_station_peripheral_daily(tables["peripheral_data"])

    daily = charging_daily.merge(swap_daily, on=["asset_id", "date"], how="outer")
    daily = daily.merge(peripheral_daily, on=["asset_id", "date"], how="outer")

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    count_cols = [
        "charger_fault_count",
        "swap_count",
        "swap_failed_count",
        "door_event_count",
        "alert_count",
        "warning_alert_count",
        "critical_alert_count",
    ]
    for col in count_cols:
        if col in daily.columns:
            daily[col] = daily[col].fillna(0)

    return daily
