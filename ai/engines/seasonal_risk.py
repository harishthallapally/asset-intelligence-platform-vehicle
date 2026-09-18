"""
Seasonal (cold-weather) risk - a forward-looking, calendar-driven warning that
sits alongside the telemetry-driven engines rather than inside them.

Why it is separate from ai/engines/station_risk.py: every other engine in this
package scores an asset against its OWN recent baseline, so it can only report
what the telemetry already shows. A winter warning is a different claim - it is
about a condition the data has not seen yet. Concretely, in these datasets:

  - ambient temperature is statistically identical at every station
    (measured 0.09C spread across all 26), so there is no geographic signal
  - the window covers May-August only, so there is no winter to learn from

So this engine is explicit about its two inputs and keeps them separable:

  1. CLIMATE REFERENCE (ai/reference.py's CITY_WINTER_MIN_C) - where the
     station is, and how cold that place gets. Not derived from telemetry.
  2. OBSERVED BEHAVIOUR (station_daily_features) - how THIS station currently
     charges. This is real, and it is what makes the warning specific rather
     than a generic statement about a city.

The projection combines them: reference climate says how far the temperature
will fall, observed behaviour says what it will fall FROM, and the impact model
below converts that into a concrete expected change in charge time.

Every output carries `basis="seasonal_projection"` and a note saying so, so it
can never be read as a measured deviation like the other engines' output.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from ai.reference import (
    WINTER_ONSET_DAY,
    WINTER_ONSET_MONTH,
    city_for_station,
    location_for_station,
    winter_min_for_station,
)

# Below this, cold starts measurably affecting lithium-ion charge acceptance;
# above it there is no meaningful cold-weather exposure worth alerting on.
COLD_IMPACT_THRESHOLD_C = 15.0

# Severity tiers by reference winter minimum. Chosen against battery chemistry,
# not evenly spaced: below ~7C charge acceptance falls off sharply enough that
# charge current has to be limited to avoid lithium plating, which is a real
# throughput problem for a swap station; 8-10C is a noticeable slowdown but not
# a limiting one.
SEVERITY_BANDS = [(7.0, "HIGH"), (10.0, "MODERATE"), (12.0, "LOW")]

# Engineering rule-of-thumb slopes, applied to the gap below
# COLD_IMPACT_THRESHOLD_C. Anchored so 5C gives ~+30% charge time and ~-12%
# usable capacity, which is the commonly cited ballpark for Li-ion at that
# temperature. Deliberately linear and coarse - this is a planning signal, not
# a spec sheet, and pretending to more precision than the inputs support would
# be misleading.
CHARGE_TIME_PCT_PER_DEGREE = 3.0
CAPACITY_DROP_PCT_PER_DEGREE = 1.2

SEASONAL_NOTE = (
    "Seasonal projection from location climate norms combined with this station's "
    "observed charging behaviour - not a measured deviation and not a confirmed "
    "failure prediction."
)

RECOMMENDED_ACTIONS = [
    "Schedule pre-winter HVAC/heating check at the station before onset",
    "Verify battery thermal management and cabinet insulation",
    "Review charge profiles for low-temperature charge-current limiting",
    "Plan for longer charge cycles when sizing winter swap capacity",
    "Confirm cold-weather firmware/BMS settings on this station's packs",
]


def _severity_for(winter_min_c: float) -> str | None:
    for ceiling, label in SEVERITY_BANDS:
        if winter_min_c <= ceiling:
            return label
    return None


def _winter_onset(as_of: date) -> date:
    """Next 1 December on or after `as_of`."""
    onset = date(as_of.year, WINTER_ONSET_MONTH, WINTER_ONSET_DAY)
    if onset < as_of:
        onset = date(as_of.year + 1, WINTER_ONSET_MONTH, WINTER_ONSET_DAY)
    return onset


def compute_seasonal_alerts(
    station_daily_features: pd.DataFrame,
    as_of: date | None = None,
    min_severity: str | None = None,
) -> list[dict]:
    """One alert per station whose city gets cold enough to matter.

    `station_daily_features` supplies the observed anchor (that station's own
    recent mean charge duration); `as_of` defaults to the newest date in it, so
    "days until onset" is relative to the data's own present rather than the
    wall clock.
    """
    if station_daily_features.empty:
        return []

    if as_of is None:
        as_of = pd.to_datetime(station_daily_features["date"]).max().date()
    onset = _winter_onset(as_of)
    days_until = (onset - as_of).days

    # Observed anchor: the station's own charge duration over the recent
    # window, not a fleet constant - two stations in the same city with
    # different current behaviour get different projected numbers.
    recent_cutoff = pd.to_datetime(as_of) - pd.Timedelta(days=6)
    df = station_daily_features.copy()
    df["date"] = pd.to_datetime(df["date"])
    recent = df[df["date"] >= recent_cutoff]
    observed = (
        recent.groupby("asset_id")["charging_duration_mean"].mean()
        if "charging_duration_mean" in recent.columns
        else pd.Series(dtype=float)
    )

    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1}
    floor = rank.get((min_severity or "").upper(), 0)

    alerts: list[dict] = []
    for station_id in sorted(df["asset_id"].unique()):
        winter_min = winter_min_for_station(station_id)
        if winter_min is None or winter_min >= COLD_IMPACT_THRESHOLD_C:
            continue
        severity = _severity_for(winter_min)
        if severity is None or rank[severity] < floor:
            continue

        gap = COLD_IMPACT_THRESHOLD_C - winter_min
        charge_pct = round(gap * CHARGE_TIME_PCT_PER_DEGREE, 1)
        capacity_pct = round(gap * CAPACITY_DROP_PCT_PER_DEGREE, 1)

        current_charge_s = observed.get(station_id)
        projected_charge_s = (
            round(float(current_charge_s) * (1 + charge_pct / 100.0))
            if current_charge_s is not None and pd.notna(current_charge_s)
            else None
        )

        alerts.append(
            {
                "station_id": station_id,
                "location": location_for_station(station_id),
                "city": city_for_station(station_id),
                "severity": severity,
                "basis": "seasonal_projection",
                "driver": "winter_temperature",
                "as_of": as_of.isoformat(),
                "onset_date": onset.isoformat(),
                "days_until_onset": days_until,
                "expected_winter_min_c": winter_min,
                "expected_charge_time_increase_pct": charge_pct,
                "expected_usable_capacity_drop_pct": capacity_pct,
                "observed_charge_duration_sec": (
                    round(float(current_charge_s)) if current_charge_s is not None and pd.notna(current_charge_s) else None
                ),
                "projected_charge_duration_sec": projected_charge_s,
                "headline": (
                    f"{city_for_station(station_id)} station may see reduced charging "
                    f"performance in ~{days_until} days as winter sets in "
                    f"(typical minimum {winter_min:.0f}C)"
                ),
                "suggested_checks": RECOMMENDED_ACTIONS,
                "note": SEASONAL_NOTE,
            }
        )

    alerts.sort(key=lambda a: (-rank[a["severity"]], a["expected_winter_min_c"]))
    return alerts
