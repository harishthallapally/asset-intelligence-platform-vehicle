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
    "vehicle_master": "vehicle_master.csv",
    "vehicle_telemetry": "vehicle_telemetry.csv",
}

ALL_CSV_FILES: dict[str, str] = {**CSV_FILES, **OPTIONAL_CSV_FILES}

TIMESTAMP_COLUMNS: dict[str, list[str]] = {
    "swap_records": ["timestamp_start", "timestamp_end"],
    "vehicle_telemetry": ["timestamp"],
    "charger_data": ["timestamp"],
    "battery_data": ["timestamp", "last_charge_timestamp", "last_swap_timestamp"],
    "peripheral_data": ["timestamp"],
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
}
