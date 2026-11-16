"""Expected schemas for raw CSV files."""

TABLE_SCHEMAS: dict[str, list[str]] = {
    "station_dock_master": [
        "station_id",
        "dock_id",
        "row_number",
        "dock_position",
        "charger_id",
        "dock_status",
    ],
    "swap_records": [
        "swap_id",
        "timestamp_start",
        "timestamp_end",
        "station_id",
        "vehicle_id",
        "rfid_id",
        "incoming_battery_id",
        "incoming_battery_soc",
        "incoming_battery_voltage",
        "incoming_battery_temperature",
        "accepted_dock_id",
        "accepted_charger_id",
        "released_battery_id",
        "released_battery_soc",
        "released_battery_voltage",
        "released_battery_temperature",
        "released_dock_id",
        "released_charger_id",
        "swap_duration_sec",
        "swap_status",
        "failure_reason",
        "operator_id",
    ],
    "charger_data": [
        "timestamp",
        "station_id",
        "dock_id",
        "charger_id",
        "battery_id",
        "charger_status",
        "input_voltage_v",
        "input_current_a",
        "input_power_kw",
        "output_voltage_v",
        "output_current_a",
        "output_power_kw",
        "efficiency_percent",
        "charger_temperature_c",
        "ambient_temperature_c",
        "charging_soc_percent",
        "charging_target_soc_percent",
        "charging_session_id",
        "energy_delivered_kwh",
        "charging_duration_sec",
        "fault_code",
        "communication_status",
        "firmware_version",
    ],
    "battery_data": [
        "timestamp",
        "station_id",
        "battery_id",
        "dock_id",
        "battery_status",
        "soc_percent",
        "soh_percent",
        "voltage_v",
        "current_a",
        "temperature_min_c",
        "temperature_max_c",
        "temperature_avg_c",
        "cell_voltage_min_v",
        "cell_voltage_max_v",
        "cell_voltage_delta_v",
        "cycle_count",
        "charge_count",
        "discharge_count",
        "total_energy_charged_kwh",
        "total_energy_discharged_kwh",
        "charging_duration_sec",
        "last_charge_timestamp",
        "last_swap_timestamp",
        "bms_status",
        "bms_fault_code",
        "battery_firmware_version",
    ],
    # --- 2W EV (Phase 1 addendum) -----------------------------------------
    # Optional tables: see OPTIONAL_CSV_FILES below. A dataset without them
    # is a valid QIS-only dataset, not a broken one.
    #
    # Chargers that belong to no swap station and no dock - fleet depots,
    # customer sites, roadside kiosks. station_dock_master is the registry for
    # station-bound chargers; this is the registry for the rest, and the two
    # are unioned in backend/repository.py's _build_charger_status(). Their
    # telemetry lands in charger_data with station_id/dock_id/battery_id null,
    # so the charger engines score them unchanged while the dock, battery and
    # station pipelines exclude them. Optional, so the four QIS-only datasets
    # already in data/raw_datasets/ stay valid.
    "standalone_charger_master": [
        "charger_id",
        "site_code",
        "site_name",
        "site_type",
        "city",
        "state",
        "location",
        "commissioned_date",
        "rated_power_kw",
        "firmware_version",
    ],
    "vehicle_master": [
        "asset_id",
        "asset_sub_type",
        "manufacturer",
        "model",
        "firmware_version",
        "registration_number",
        "home_station_id",
        "manufacture_date",
        "installation_date",
        "commissioning_date",
        "warranty_months",
        "battery_warranty_start",
        "battery_warranty_months",
        "battery_warranty_distance_km",
        "status",
    ],
    # §5's "minimum telemetry" list, verbatim, except that §5's `asset_id`
    # is kept as the id column name (it already matches the common asset
    # model) rather than being renamed to vehicle_id.
    "vehicle_telemetry": [
        "timestamp",
        "asset_id",
        "battery_soc",
        "battery_voltage",
        "battery_current",
        "battery_temperature",
        "motor_temperature",
        "motor_current",
        "motor_rpm",
        "vehicle_speed",
        "vehicle_odometer",
        "charging_status",
        "charging_duration",
        "energy_consumption",
        "range_estimate",
        "gps_latitude",
        "gps_longitude",
        "connectivity_status",
        "error_code",
        "vehicle_status",
    ],
    # --- Software asset (V3.0 addendum) -----------------------------------
    # Optional, exactly like the 2W EV tables above: a dataset without them is
    # a valid hardware-only dataset, not a broken one.
    #
    # §6's mapping of a cohort onto the common asset model. latitude/longitude
    # are present but always empty - §6 gives a software asset a region and no
    # coordinates, and keeping the columns means the common model has one shape
    # across every asset type rather than a software-shaped exception.
    "app_cohort_master": [
        "asset_id",
        "asset_type",
        "asset_sub_type",
        "app_id",
        "platform",
        "os_major",
        "device_class",
        "manufacturer",
        "model",
        "region",
        "latitude",
        "longitude",
        "install_count",
        "baseline_app_version",
        "installation_date",
        "commissioning_date",
        "status",
    ],
    # §7's rollup model. One row per cohort per hour (Android) or per day
    # (iOS - MetricKit delivers once per 24h, §9.2); `rollup_period` carries
    # which. Every rate column is accompanied by its denominator in the same
    # row, which §7 requires and §19.3 depends on: a rate without its exposure
    # cannot be scored.
    "app_telemetry": [
        "timestamp",
        "asset_id",
        "rollup_period",
        "app_version",
        "version_adoption_share",
        "build_number",
        "sessions",
        "users",
        "foreground_seconds",
        "crash_sessions",
        "anr_sessions",
        "oom_exits",
        "watchdog_exits",
        "cpu_limit_exits",
        "system_stopped_exits",
        "user_requested_exits",
        "handled_exception_count",
        "cold_start_p50_ms",
        "cold_start_p95_ms",
        "warm_start_p95_ms",
        "slow_frame_rate",
        "frozen_frame_rate",
        "main_thread_block_p95_ms",
        "hang_seconds_per_session",
        "peak_rss_mb_p95",
        "avg_rss_mb",
        "cpu_seconds_per_session",
        "energy_mah_per_hour",
        "thermal_throttled_share",
        "disk_write_mb_per_session",
        "api_request_count",
        "api_error_rate",
        "api_latency_p95_ms",
        "api_timeout_rate",
        "retry_rate",
        "offline_session_share",
        "ble_connect_attempts",
        "ble_connect_success_rate",
        "ble_disconnect_rate",
        "ble_gatt_error_count",
        "ble_scan_to_connect_p95_ms",
        "location_fix_p95_ms",
        "location_accuracy_m_p50",
        "permission_denied_rate",
        "swap_flow_started",
        "swap_flow_completed",
        "swap_flow_completion_rate",
        "force_quit_rate",
        "session_length_p50_s",
        "memory_pressure_critical_share",
        "device_available_mem_mb_p50",
        "background_restricted_share",
        "low_power_mode_share",
        "wifi_session_share",
        "station_id",
    ],
    # §8's labelled termination events - the software equivalent of
    # swap_records: an event table beside a reading table. NORMAL exits are
    # deliberately absent; the session count in app_telemetry is the
    # denominator, so materialising them would add no information.
    "app_exit_events": [
        "exit_id",
        "timestamp",
        "asset_id",
        "app_version",
        "platform",
        "os_version",
        "device_brand",
        "device_class",
        "exit_reason",
        "exit_sub_reason",
        "importance_at_exit",
        "foreground",
        "rss_at_exit_mb",
        "available_mem_at_exit_mb",
        "thermal_state",
        "low_power_mode",
        "session_duration_s",
        "screen_name",
        "main_thread_blocked_ms",
        "ble_session_active",
        "station_id",
        "trace_signature",
    ],
    "peripheral_data": [
        "timestamp",
        "station_id",
        "peripheral_type",
        "peripheral_id",
        "dock_id",
        "parameter",
        "value",
        "unit",
        "status",
        "severity",
        "event_code",
        "description",
    ],
}

# Map logical table name -> source CSV filename
CSV_FILES: dict[str, str] = {
    "station_dock_master": "station_dock_master.csv",
    "swap_records": "swap_records.csv",
    "charger_data": "charger_data.csv",
    "battery_data": "battery_data.csv",
    "peripheral_data": "peripheral_data.csv",
}

# Tables a dataset MAY carry. Loaded when present, skipped silently when not
# - which is what lets 2W EV be added to the platform without invalidating
# the four QIS-only datasets already in data/raw_datasets/. Deliberately kept
# out of CSV_FILES: ai/demo/orchestration.py derives its REQUIRED_CSV_FILES
# (the "is this directory a usable dataset?" check behind GET /demo/datasets)
# from CSV_FILES, and an optional table must never make a dataset unusable.
OPTIONAL_CSV_FILES: dict[str, str] = {
    "standalone_charger_master": "standalone_charger_master.csv",
    "vehicle_master": "vehicle_master.csv",
    "vehicle_telemetry": "vehicle_telemetry.csv",
    "app_cohort_master": "app_cohort_master.csv",
    "app_telemetry": "app_telemetry.csv",
    "app_exit_events": "app_exit_events.csv",
}

ALL_CSV_FILES: dict[str, str] = {**CSV_FILES, **OPTIONAL_CSV_FILES}


def resolve_dataset_file(directory, filename: str):
    """The on-disk path for a dataset table, gzipped or plain.

    The shipped dataset stores its large tables as `.csv.gz`: the raw CSVs are
    189MB, which is both what every deploy has to upload and what sits in git
    history, and they compress about 4.6x. pandas reads and writes `.csv.gz`
    transparently from the extension, so nothing downstream of this function
    needs to know which form it got.

    `.csv.gz` is preferred and plain `.csv` is the fallback, rather than the
    other way round, so a directory holding both serves the compressed one.
    The fallback is not legacy support that can be removed later: the other
    datasets in data/raw_datasets/ are still plain CSV and must keep loading.

    Returns None when neither exists, so callers can report a missing table
    rather than a missing `.gz`.
    """
    from pathlib import Path

    directory = Path(directory)
    gz = directory / f"{filename}.gz"
    if gz.exists():
        return gz
    plain = directory / filename
    return plain if plain.exists() else None

TIMESTAMP_COLUMNS: dict[str, list[str]] = {
    "swap_records": ["timestamp_start", "timestamp_end"],
    "vehicle_telemetry": ["timestamp"],
    "charger_data": ["timestamp"],
    "battery_data": ["timestamp", "last_charge_timestamp", "last_swap_timestamp"],
    "peripheral_data": ["timestamp"],
    "app_telemetry": ["timestamp"],
    "app_exit_events": ["timestamp"],
}

# Explicit dtypes for the largest raw tables, passed to pd.read_csv() -
# plain read_csv() infers float64 for every numeric column and object
# (a full Python string per cell) for every text column, which is what
# actually blew a 1GB container's memory limit on multi_station (429MB of
# CSVs, ~1.2M rows each in charger_data/battery_data - see the Railway OOM
# investigation). Two safe, well-supported downcasts:
#   - float64 -> float32 for sensor/telemetry readings: halves their memory,
#     and no code anywhere compares these with exact-equality or needs more
#     than ~7 significant digits of precision (they're all rounded to 1-3
#     decimals at generation time anyway).
#   - int64 -> int32 for small bounded counters (cycle/charge/discharge
#     counts, duration in seconds): these columns already round-tripped
#     through pandas' own int64 auto-inference with no NaN, so int32's
#     +-2.1 billion range has enormous headroom.
# Deliberately NOT applied to station_id/dock_id/charger_id/battery_id
# (used as merge/join keys throughout the pipeline - category-vs-object
# merges are usually fine in pandas, but the risk isn't worth it for what's
# a secondary contributor to the total) or to genuinely high-cardinality
# columns like charging_session_id (~1 unique value per row - category
# dtype would cost more than it saves). `category` IS applied to the
# low-cardinality status/enum/firmware columns below, which are only ever
# used for equality filters (e.g. `df["charger_status"] == "CHARGING"`),
# never as merge keys - category dtype supports that natively.
CSV_DTYPES: dict[str, dict[str, str]] = {
    "charger_data": {
        # Standalone chargers (no station, no dock) leave these three empty,
        # so the column holds both strings and NaN and pandas picks the dtype
        # per CHUNK - which is what the "Columns (1,2,4) have mixed types"
        # warning on load was reporting. Pinned to the nullable string dtype:
        # the value is genuinely absent on those rows, and these are join
        # keys, so an inferred float NaN column would merge against nothing.
        "station_id": "string",
        "dock_id": "string",
        "battery_id": "string",
        "input_voltage_v": "float32",
        "input_current_a": "float32",
        "input_power_kw": "float32",
        "output_voltage_v": "float32",
        "output_current_a": "float32",
        "output_power_kw": "float32",
        "efficiency_percent": "float32",
        "charger_temperature_c": "float32",
        "ambient_temperature_c": "float32",
        "charging_soc_percent": "float32",
        "charging_target_soc_percent": "float32",
        "energy_delivered_kwh": "float32",
        "charging_duration_sec": "int32",
    },
    "battery_data": {
        "soc_percent": "float32",
        "soh_percent": "float32",
        "voltage_v": "float32",
        "current_a": "float32",
        "temperature_min_c": "float32",
        "temperature_max_c": "float32",
        "temperature_avg_c": "float32",
        "cell_voltage_min_v": "float32",
        "cell_voltage_max_v": "float32",
        "cell_voltage_delta_v": "float32",
        "cycle_count": "int32",
        "charge_count": "int32",
        "discharge_count": "int32",
        "total_energy_charged_kwh": "float32",
        "total_energy_discharged_kwh": "float32",
        "charging_duration_sec": "int32",
    },
    "swap_records": {
        "incoming_battery_soc": "float32",
        "incoming_battery_voltage": "float32",
        "incoming_battery_temperature": "float32",
        "released_battery_soc": "float32",
        "released_battery_voltage": "float32",
        "released_battery_temperature": "float32",
        "swap_duration_sec": "int32",
    },
    "peripheral_data": {},
    # Same reasoning as charger_data/battery_data above: 200 vehicles x 728
    # steps is ~146k rows today, but the full-size local dataset runs a
    # 40-minute interval (~655k rows) and this table has 13 numeric columns.
    # float32 for readings, int32 for bounded counters.
    # Same reasoning as the tables above. app_telemetry is the widest table in
    # the dataset (55 columns x ~240k rows): at float64 it reads as ~105MB
    # resident, which on a 1GB container is worth halving on its own. Counts
    # are int32-safe by a wide margin - a cohort-hour cannot plausibly see two
    # billion sessions - but they are read as float because the Android-only
    # and iOS-only columns are deliberately EMPTY on the other platform (§8),
    # and an integer column cannot hold that. float32 keeps those NaNs while
    # still halving the width.
    "app_telemetry": {
        "version_adoption_share": "float32",
        "sessions": "int32",
        "users": "int32",
        "foreground_seconds": "int32",
        "crash_sessions": "int32",
        "anr_sessions": "float32",
        "oom_exits": "int32",
        "watchdog_exits": "float32",
        "cpu_limit_exits": "int32",
        "system_stopped_exits": "float32",
        "user_requested_exits": "float32",
        "handled_exception_count": "int32",
        "cold_start_p50_ms": "float32",
        "cold_start_p95_ms": "float32",
        "warm_start_p95_ms": "float32",
        "slow_frame_rate": "float32",
        "frozen_frame_rate": "float32",
        "main_thread_block_p95_ms": "float32",
        "hang_seconds_per_session": "float32",
        "peak_rss_mb_p95": "float32",
        "avg_rss_mb": "float32",
        "cpu_seconds_per_session": "float32",
        "energy_mah_per_hour": "float32",
        "thermal_throttled_share": "float32",
        "disk_write_mb_per_session": "float32",
        "api_request_count": "int32",
        "api_error_rate": "float32",
        "api_latency_p95_ms": "float32",
        "api_timeout_rate": "float32",
        "retry_rate": "float32",
        "offline_session_share": "float32",
        "ble_connect_attempts": "int32",
        "ble_connect_success_rate": "float32",
        "ble_disconnect_rate": "float32",
        "ble_gatt_error_count": "int32",
        "ble_scan_to_connect_p95_ms": "float32",
        "location_fix_p95_ms": "float32",
        "location_accuracy_m_p50": "float32",
        "permission_denied_rate": "float32",
        "swap_flow_started": "int32",
        "swap_flow_completed": "int32",
        "swap_flow_completion_rate": "float32",
        "force_quit_rate": "float32",
        "session_length_p50_s": "float32",
        "memory_pressure_critical_share": "float32",
        "device_available_mem_mb_p50": "float32",
        "background_restricted_share": "float32",
        "low_power_mode_share": "float32",
        "wifi_session_share": "float32",
        "station_id": "object",
    },
    "app_exit_events": {
        # Mostly empty (only Bluetooth-session exits carry one), which pandas
        # otherwise reads as a mixed float/object column and warns about.
        "station_id": "object",
        "rss_at_exit_mb": "float32",
        "available_mem_at_exit_mb": "float32",
        "session_duration_s": "float32",
        "main_thread_blocked_ms": "float32",
    },
    "vehicle_telemetry": {
        "battery_soc": "float32",
        "battery_voltage": "float32",
        "battery_current": "float32",
        "battery_temperature": "float32",
        "motor_temperature": "float32",
        "motor_current": "float32",
        "motor_rpm": "int32",
        "vehicle_speed": "float32",
        "vehicle_odometer": "float32",
        "charging_duration": "int32",
        "energy_consumption": "float32",
        "range_estimate": "float32",
        "gps_latitude": "float32",
        "gps_longitude": "float32",
    },
}

# Applied via .astype() AFTER read_csv() completes, not via read_csv's own
# `dtype=` - passing dtype="category" straight into read_csv breaks on
# larger files: the C parser reads in internal chunks, each chunk builds
# its own categorical independently, and merging chunks whose categoricals
# happen to disagree (e.g. different category-code integer widths) raises
# "TypeError: dtype of categories must be the same" - reproduced on both
# degraded_fleet and multi_station. Converting the fully-concatenated
# DataFrame to category afterward sidesteps that entirely. Only
# low-cardinality columns that are NEVER used as merge/join keys - see
# CSV_DTYPES's docstring above for why join-key columns (station_id/
# dock_id/charger_id/battery_id) are deliberately excluded.
CATEGORY_COLUMNS: dict[str, list[str]] = {
    "charger_data": ["charger_status", "communication_status", "firmware_version", "fault_code"],
    "battery_data": ["battery_status", "bms_status", "bms_fault_code", "battery_firmware_version"],
    "swap_records": ["swap_status", "failure_reason", "operator_id"],
    "peripheral_data": ["peripheral_type", "parameter", "unit", "status", "severity"],
    "vehicle_telemetry": ["charging_status", "connectivity_status", "error_code", "vehicle_status"],
    "app_telemetry": ["rollup_period", "app_version"],
    "app_exit_events": [
        "app_version", "platform", "device_brand", "device_class", "exit_reason",
        "exit_sub_reason", "importance_at_exit", "thermal_state", "screen_name",
        "trace_signature",
    ],
}
