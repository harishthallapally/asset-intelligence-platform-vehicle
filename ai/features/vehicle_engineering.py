"""
2W EV daily feature engineering - Phase 1 addendum §5 (telemetry model) and
§6 (the five operational categories the POC must monitor).

Grouped by (asset_id, date) straight from vehicle_telemetry, which already
carries asset_id (§5's own field name), so unlike the dock pipeline there is
no master-table join needed to get an asset key, and unlike the battery
pipeline there is no question of which physical thing degrades - a vehicle is
a vehicle.

FOUR AGGREGATION GROUPS, and the split is the whole point of this module:

  - "driving": rows where the vehicle is actually RUNNING. Motor temperature,
    motor current, RPM and speed are idle-valued the rest of the time, so
    averaging across every row destroys exactly the signal §9's motor-thermal
    scenario depends on. Measured on this dataset: motor temperature reads
    43.7C across all rows against 61.0C across driving rows - a 17.3C
    distortion that would swamp any real motor degradation. Same trap, same
    reasoning as ai/features/charger_engineering.py's under-load split.
  - "charging": rows where the vehicle is charging. charging_duration reads
    2166s across all rows against 8375s across charging rows.
  - "connectivity": every row REGARDLESS of status, plus the count of rows
    itself - §10's failure mode is that a vehicle stops reporting, so the
    absence of rows IS the measurement. Anything filtered by status would be
    blind to it.
  - "battery/whole-vehicle": every row, for the readings that stay meaningful
    in every state (pack temperature, SOC, voltage).

CLASS NORMALISATION. energy_per_km_index / range_index / utilisation_index
divide the raw metric by that vehicle's class nominal from
config/asset_models.json. Phase 1 scores 2W only, so today every index is a
2W index and adds nothing a raw value wouldn't - it is here because the
moment a second class is switched on (§23), a pooled cross-asset risk table
(§17) has to rank a 4W drawing 130 Wh/km against a 2W drawing 35 Wh/km, and
those are both "normal". Normalising at feature time rather than at ranking
time means the health engine, the anomaly engine and the risk table all
agree on what "normal consumption" means without any of them knowing about
vehicle classes.

Output shape matches the dock/battery/charger/station daily_features exactly
(asset_id, date, + metric columns) so compute_baselines() /
compute_latest_window() / compute_trends() in ai/features/baselines.py work
unchanged - just pass VEHICLE_BASELINE_METRICS / VEHICLE_MAX_METRICS /
TREND_METRICS.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ai.asset_config import asset_models

# Metrics used for vehicle baseline comparison and downstream engines,
# grouped by the §6 category they serve.
VEHICLE_BASELINE_METRICS = [
    # Battery (§6 "Battery")
    "battery_temperature_mean",
    "battery_temperature_max",
    "battery_temperature_std",
    "battery_soc_mean",
    "battery_soc_min",
    "battery_voltage_mean",
    "charging_duration_mean",
    "charge_session_count",
    # Motor / powertrain (§6 "Motor / Powertrain")
    "motor_temperature_mean",
    "motor_temperature_max",
    "motor_current_mean",
    "motor_current_max",
    "motor_rpm_mean",
    # Vehicle + energy (§6 "Vehicle")
    "distance_km",
    "vehicle_speed_mean",
    "vehicle_speed_max",
    "energy_consumption_total",
    "energy_per_km",
    "energy_per_km_index",
    "range_full_estimate",
    "range_index",
    "utilisation_index",
    # Connectivity (§6 "Connectivity")
    "connectivity_uptime",
    "offline_rate",
    "reading_count",
    "max_gap_minutes",
    "comm_error_count",
    # Operational behaviour (§11's sixth dimension)
    "error_count",
    "deep_discharge_count",
]

# Aggregated with max() rather than mean() over the scoring window - a peak
# that happened once still matters for these.
#
# Only genuine PEAK metrics belong here, and the distinction is not cosmetic.
# compute_baselines() always aggregates with mean(), so anything listed here
# compares a 7-day maximum against a 60-day average - two different
# statistics - which biases every asset upward whether or not anything is
# wrong. Measured with the event counts included: the 170 healthy vehicles
# showed deep_discharge_count at 1.01 in-window against a 0.40 baseline and
# fired a false signal on 21% of them, purely from max-vs-mean.
#
# Event counts (deep discharges, error events, comm errors) are therefore
# deliberately NOT here. For a vehicle those are a rate - "how often does
# this happen" - not an incident whose worst instance matters, so mean
# against mean is both the correct comparison and the stable one.
VEHICLE_MAX_METRICS = [
    "battery_temperature_max",
    "motor_temperature_max",
    "motor_current_max",
    "vehicle_speed_max",
    "max_gap_minutes",
]

# One metric per §7-§10 scenario, so a rising trend is attributable to a
# specific failure story rather than to "something moved".
TREND_METRICS = [
    "battery_temperature_mean",   # EV-01 battery thermal
    "energy_per_km",              # EV-02 battery performance
    "range_full_estimate",        # EV-02 battery performance
    "motor_temperature_mean",     # EV-03 motor thermal
    "motor_current_mean",         # EV-03 motor thermal
    "connectivity_uptime",        # EV-04 telematics
    "reading_count",              # EV-04 telematics
]

# Error codes that indicate the telematics/comms path specifically, rather
# than the vehicle itself. Split out because §10 is its own failure scenario
# and its own health dimension - a vehicle whose link is failing is a
# different operational call from one whose battery is failing, even though
# both raise "an error code".
COMM_ERROR_CODES = {"EV_TELEMATICS_LOSS", "EV_GPS_FIX_LOST"}

# Below this SOC, a reading counts as a deep discharge. Repeatedly running a
# pack down this far is an operator-behaviour signal (§11 "operational
# behaviour"), not a fault - which is why it is weighted separately from the
# battery dimension that measures the pack's own condition.
DEEP_DISCHARGE_SOC = 15.0

# Minimum share of a class's nominal daily distance before that day's
# energy-per-km is trusted. See _add_derived_metrics() for the measured
# reason this is not simply "any distance at all".
MIN_DISTANCE_FRACTION_FOR_EFFICIENCY = 0.25

# A reading whose gap to the previous reading exceeds this multiple of the
# sampling cadence is treated as spanning a reporting gap. See
# build_vehicle_distance_daily().
MAX_CONTIGUOUS_GAP_MULTIPLE = 1.5


def _nominal_by_sub_type() -> dict[str, dict[str, float]]:
    """asset_sub_type ("2W") -> that class's nominal operating values.

    Built from every configured vehicle model, active or not. Normalisation
    and scoring scope are different questions: a 3W's index should still be
    computed correctly if 3W rows ever appear in the data, even while §25
    keeps 3W out of what actually gets scored."""
    return {
        model.asset_sub_type: model.vehicle.nominal
        for model in asset_models().values()
        if model.is_vehicle and model.asset_sub_type
    }


def build_vehicle_battery_daily(telemetry: pd.DataFrame) -> pd.DataFrame:
    """Pack readings that stay meaningful in every vehicle state."""
    df = telemetry.copy()
    df["date"] = df["timestamp"].dt.date
    # Precomputed boolean + native "sum", never a lambda inside .agg() -
    # pandas silently routes custom lambdas through its per-group Python
    # fallback (see ai/features/baselines.py's compute_baselines() note).
    df["_is_deep_discharge"] = df["battery_soc"] < DEEP_DISCHARGE_SOC
    df["_has_error"] = df["error_code"].notna()
    df["_is_comm_error"] = df["error_code"].isin(COMM_ERROR_CODES)

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        battery_temperature_mean=("battery_temperature", "mean"),
        battery_temperature_max=("battery_temperature", "max"),
        battery_temperature_std=("battery_temperature", "std"),
        battery_soc_mean=("battery_soc", "mean"),
        battery_soc_min=("battery_soc", "min"),
        battery_voltage_mean=("battery_voltage", "mean"),
        deep_discharge_count=("_is_deep_discharge", "sum"),
        error_count=("_has_error", "sum"),
        comm_error_count=("_is_comm_error", "sum"),
    )


def build_vehicle_driving_daily(telemetry: pd.DataFrame) -> pd.DataFrame:
    """Motor/powertrain and speed, measured only while the vehicle is moving.

    See the module docstring for the 17.3C reason this cannot be averaged
    across idle rows. distance_km comes from the odometer's daily span rather
    than by integrating speed: the odometer is monotonic and authoritative,
    while integrating a sampled speed accumulates error at every step."""
    driving = telemetry[telemetry["vehicle_status"] == "RUNNING"].copy()
    driving["date"] = driving["timestamp"].dt.date

    daily = driving.groupby(["asset_id", "date"], as_index=False).agg(
        motor_temperature_mean=("motor_temperature", "mean"),
        motor_temperature_max=("motor_temperature", "max"),
        motor_current_mean=("motor_current", "mean"),
        motor_current_max=("motor_current", "max"),
        motor_rpm_mean=("motor_rpm", "mean"),
        vehicle_speed_mean=("vehicle_speed", "mean"),
        vehicle_speed_max=("vehicle_speed", "max"),
    )
    return daily


def build_vehicle_distance_daily(telemetry: pd.DataFrame) -> pd.DataFrame:
    """Distance and energy per day, both measured over ALL rows.

    Not just driving rows: the odometer is valid whatever the vehicle is
    doing, so using every row means a day whose driving rows were lost to a
    connectivity gap still reports the distance actually covered - and it
    keeps the energy numerator and the distance denominator over the same
    row set, which is what makes energy_per_km trustworthy."""
    df = telemetry[["asset_id", "timestamp", "vehicle_odometer", "energy_consumption"]].copy()
    df = df.sort_values(["asset_id", "timestamp"])
    df["date"] = df["timestamp"].dt.date
    # Each row's own distance, as the odometer's advance SINCE THE PREVIOUS
    # READING - diffed per vehicle across the whole series, not within the day.
    #
    # A day's (max - min) span is wrong here, and wrong in a way that quietly
    # destroys the efficiency metric. The odometer is recorded AFTER the step
    # it describes, so the day's first row already contains that step's
    # distance and is also the day's minimum - the span therefore excludes it
    # while the energy sum still includes its energy. Measured on this
    # dataset: a vehicle-day with 2.528 kWh over ~72 km scored 2.528 kWh
    # against a 29.2 km span, reporting 86.6 Wh/km instead of ~35. Diffing
    # per row pairs each row's energy with exactly the distance that produced
    # it, and the first reading of a vehicle's whole history (no predecessor)
    # contributes 0 rather than a spurious jump.
    df["_step_km"] = df.groupby("asset_id")["vehicle_odometer"].diff().fillna(0.0).clip(lower=0.0)

    # A reading that follows a reporting gap covers MORE than one step of
    # distance (the odometer kept counting through the silence) but carries
    # only its OWN step's energy. Including it makes the vehicle look more
    # efficient the more telemetry it loses - measured before this fix, the
    # §10 connectivity cohort scored energy_per_km at z=-2.49, a telematics
    # failure presenting as a 3-sigma efficiency GAIN.
    #
    # So efficiency is measured over contiguous readings only, while
    # distance_km still sums every step. The two are used for different
    # things and must be computed differently: utilisation is about how far
    # the vehicle actually went, and the odometer knows that even across a
    # gap; efficiency is a ratio, and a ratio is only valid where both sides
    # were observed. Dropping the gap READING rather than the whole DAY keeps
    # the rest of a partially-reported day usable.
    gap_seconds = df.groupby("asset_id")["timestamp"].diff().dt.total_seconds()
    cadence_seconds = gap_seconds.median()
    contiguous = gap_seconds <= cadence_seconds * MAX_CONTIGUOUS_GAP_MULTIPLE
    df["_measured_km"] = df["_step_km"].where(contiguous, 0.0)
    df["_measured_energy"] = df["energy_consumption"].where(contiguous, 0.0)

    daily = df.groupby(["asset_id", "date"], as_index=False).agg(
        distance_km=("_step_km", "sum"),
        energy_consumption_total=("energy_consumption", "sum"),
        measured_distance_km=("_measured_km", "sum"),
        measured_energy_kwh=("_measured_energy", "sum"),
    )
    return daily[
        ["asset_id", "date", "distance_km", "energy_consumption_total",
         "measured_distance_km", "measured_energy_kwh"]
    ]


def build_vehicle_charging_daily(telemetry: pd.DataFrame) -> pd.DataFrame:
    """Charging behaviour, measured only over charging rows (§6 "Charging
    behaviour", and §7's "charging duration up" / §8's "charging frequency
    up"). charge_session_count is the number of charging readings in the day -
    at a fixed sampling interval that is proportional to time spent charging,
    which is what §8 means by charging more often."""
    charging = telemetry[telemetry["charging_status"] == "CHARGING"].copy()
    if charging.empty:
        return pd.DataFrame(columns=["asset_id", "date", "charging_duration_mean", "charge_session_count"])
    charging["date"] = charging["timestamp"].dt.date
    return charging.groupby(["asset_id", "date"], as_index=False).agg(
        charging_duration_mean=("charging_duration", "mean"),
        charge_session_count=("charging_duration", "count"),
    )


def build_vehicle_connectivity_daily(telemetry: pd.DataFrame) -> pd.DataFrame:
    """§6 "Connectivity" / §10's failure scenario.

    reading_count is deliberately a metric in its own right: a failing
    telematics unit stops sending, so the count of rows received is the
    primary observable and the absence of data is the data. max_gap_minutes
    is the longest silence between consecutive readings within the day - it
    catches a unit that drops out for hours but recovers before midnight,
    which a daily count alone would only see as a small dip.

    Gaps spanning midnight are not measured (each day is grouped
    independently). Accepted: a vehicle silent across a day boundary already
    shows up as a depressed reading_count on both days."""
    df = telemetry[["asset_id", "timestamp", "connectivity_status"]].copy()
    df["date"] = df["timestamp"].dt.date
    df["_is_online"] = df["connectivity_status"] == "ONLINE"
    df["_is_offline"] = df["connectivity_status"] == "OFFLINE"

    df = df.sort_values(["asset_id", "timestamp"])
    gap = df.groupby(["asset_id", df["date"]])["timestamp"].diff().dt.total_seconds() / 60.0
    df["_gap_minutes"] = gap

    return df.groupby(["asset_id", "date"], as_index=False).agg(
        connectivity_uptime=("_is_online", "mean"),
        offline_rate=("_is_offline", "mean"),
        reading_count=("timestamp", "count"),
        max_gap_minutes=("_gap_minutes", "max"),
    )


def _add_derived_metrics(daily: pd.DataFrame, sub_type_by_asset: pd.Series) -> pd.DataFrame:
    """Per-km energy, projected full-charge range, and the class-normalised
    indices. See the module docstring on why normalisation happens here."""
    nominal_by_sub_type = _nominal_by_sub_type()
    sub_type = daily["asset_id"].map(sub_type_by_asset)

    def nominal_series(key: str) -> pd.Series:
        return sub_type.map(lambda st: nominal_by_sub_type.get(st, {}).get(key)).astype(float)

    nominal_daily_km = nominal_series("daily_distance_km")

    # A daily efficiency is only meaningful once the vehicle has covered
    # enough ground for the ratio to be about efficiency rather than about
    # the denominator. Gated at a fraction of the CLASS's nominal daily
    # distance, so the bar scales with the vehicle rather than being a
    # hardcoded kilometre count that suits a 2W and not a 4W.
    #
    # This threshold matters more than it looks. At a permissive 0.5 km gate,
    # short days dominated the distribution: daily energy_per_km came out
    # with mean 41.6 Wh/km against a true fleet figure of 35.0 and a spread
    # of 15-100 (CV 0.32), which inflated every vehicle's baseline standard
    # deviation so far that §8's real +24% consumption shift scored only
    # z=0.6 - well under the 1.5 needed to register as a signal at all.
    measurable = daily["measured_distance_km"] >= (
        nominal_daily_km * MIN_DISTANCE_FRACTION_FOR_EFFICIENCY
    )
    # Unconfigured class: fall back to a plain floor rather than dropping the
    # metric entirely.
    measurable = measurable.fillna(daily["measured_distance_km"] >= 1.0)

    daily["energy_per_km"] = np.where(
        measurable,
        daily["measured_energy_kwh"] * 1000.0 / daily["measured_distance_km"].where(measurable),
        np.nan,
    )

    # range_estimate is a function of current SOC, so comparing it directly
    # across days mostly measures how full the pack happened to be. Projecting
    # it to a full charge removes that and leaves the pack's actual ability to
    # convert charge into distance - which is what §8 says degrades.
    usable = daily["battery_soc_mean"] > 20.0
    daily["range_full_estimate"] = np.where(
        usable, daily["range_estimate_mean"] / (daily["battery_soc_mean"].where(usable) / 100.0), np.nan
    )

    # An unconfigured class leaves these NaN rather than raising: the raw
    # metrics still score, only the cross-class comparison is unavailable.
    daily["energy_per_km_index"] = daily["energy_per_km"] / nominal_series("energy_wh_per_km")
    daily["range_index"] = daily["range_full_estimate"] / nominal_series("range_km")
    daily["utilisation_index"] = daily["distance_km"] / nominal_daily_km
    return daily


def build_vehicle_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    telemetry = tables["vehicle_telemetry"]
    master = tables.get("vehicle_master")

    battery_daily = build_vehicle_battery_daily(telemetry)
    driving_daily = build_vehicle_driving_daily(telemetry)
    distance_daily = build_vehicle_distance_daily(telemetry)
    charging_daily = build_vehicle_charging_daily(telemetry)
    connectivity_daily = build_vehicle_connectivity_daily(telemetry)

    range_daily = telemetry.assign(date=telemetry["timestamp"].dt.date).groupby(
        ["asset_id", "date"], as_index=False
    ).agg(range_estimate_mean=("range_estimate", "mean"))

    # Outer joins throughout: a day with no driving rows still has battery and
    # connectivity readings, and a day a vehicle spent entirely silent still
    # has to produce a row so the connectivity dimension can see it.
    daily = battery_daily
    for other in (driving_daily, distance_daily, charging_daily, connectivity_daily, range_daily):
        daily = daily.merge(other, on=["asset_id", "date"], how="outer")

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    sub_type_by_asset = (
        master.set_index("asset_id")["asset_sub_type"]
        if master is not None and not master.empty
        else pd.Series(dtype=object)
    )
    daily = _add_derived_metrics(daily, sub_type_by_asset)

    # Counts are genuinely zero on a day with no such events; means are not.
    for col in ["deep_discharge_count", "error_count", "comm_error_count", "charge_session_count", "distance_km"]:
        if col in daily.columns:
            daily[col] = daily[col].fillna(0)

    return daily
