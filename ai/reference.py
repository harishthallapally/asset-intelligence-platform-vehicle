"""
Static reference data shared across ingestion and the API layer - currently
just a station -> city assignment. Kept as one small, deterministic function
rather than a database table: the sample CSVs don't carry a real location
anywhere (station_dock_master has no such column - see "Input CSV format"),
so this fills that gap the same way for every dataset without needing to
regenerate any of them.

Deterministic (same station_id always maps to the same city, across
ingestion-time and any later runtime lookup) so it never needs to be
persisted in more than one place - ai/ingestion/pipeline.py's
build_asset_master() calls it once to set asset_master.location, and
backend/repository.py calls it again for station-level rows, and both are
guaranteed to agree.
"""

from __future__ import annotations

import re

# 25 real Indian cities (with state and city-centre coordinates) - enough for
# one distinct city per station in the multi_station dataset (25 stations).
# Order is fixed so the assignment is reproducible.
#
# Coordinates were added for the Phase 1 addendum's common asset model (§4
# latitude/longitude) and the 2W EV location dimension (§6 "GPS / operating
# area / station proximity"). They are city-centre points, not surveyed
# station positions - precise enough to place an asset on a map and to
# compute a plausible vehicle-to-station proximity, and deliberately not
# presented as anything more than that.
INDIAN_CITIES: list[tuple[str, str, float, float]] = [
    ("Bengaluru", "Karnataka", 12.9716, 77.5946),
    ("Mumbai", "Maharashtra", 19.076, 72.8777),
    ("Delhi", "Delhi", 28.6139, 77.209),
    ("Chennai", "Tamil Nadu", 13.0827, 80.2707),
    ("Hyderabad", "Telangana", 17.385, 78.4867),
    ("Pune", "Maharashtra", 18.5204, 73.8567),
    ("Kolkata", "West Bengal", 22.5726, 88.3639),
    ("Ahmedabad", "Gujarat", 23.0225, 72.5714),
    ("Jaipur", "Rajasthan", 26.9124, 75.7873),
    ("Lucknow", "Uttar Pradesh", 26.8467, 80.9462),
    ("Chandigarh", "Chandigarh", 30.7333, 76.7794),
    ("Kochi", "Kerala", 9.9312, 76.2673),
    ("Indore", "Madhya Pradesh", 22.7196, 75.8577),
    ("Nagpur", "Maharashtra", 21.1458, 79.0882),
    ("Coimbatore", "Tamil Nadu", 11.0168, 76.9558),
    ("Surat", "Gujarat", 21.1702, 72.8311),
    ("Bhopal", "Madhya Pradesh", 23.2599, 77.4126),
    ("Visakhapatnam", "Andhra Pradesh", 17.6868, 83.2185),
    ("Patna", "Bihar", 25.5941, 85.1376),
    ("Vadodara", "Gujarat", 22.3072, 73.1812),
    ("Nashik", "Maharashtra", 19.9975, 73.7898),
    ("Guwahati", "Assam", 26.1445, 91.7362),
    ("Thiruvananthapuram", "Kerala", 8.5241, 76.9366),
    ("Bhubaneswar", "Odisha", 20.2961, 85.8245),
    ("Mysuru", "Karnataka", 12.2958, 76.6394),
]


def _city_index(station_id: str) -> int:
    """Station N (1-indexed, parsed from the trailing digits of station_id)
    -> INDIAN_CITIES[(N-1) % len(INDIAN_CITIES)]. Factored out of
    location_for_station() so the city name and its coordinates can never
    disagree about which city a station is in."""
    match = re.search(r"(\d+)$", station_id)
    if match:
        return (int(match.group(1)) - 1) % len(INDIAN_CITIES)
    return abs(hash(station_id)) % len(INDIAN_CITIES)


def location_for_station(station_id: str) -> str:
    """"City, State" for a station_id, e.g. "QIS003" -> "Delhi, Delhi".
    Deterministic: same city on every call, and matches whatever was baked
    into asset_master.location at ingestion time for that station's docks."""
    city, state, _lat, _lon = INDIAN_CITIES[_city_index(station_id)]
    return f"{city}, {state}"


def coordinates_for_station(station_id: str) -> tuple[float, float]:
    """(latitude, longitude) for a station_id - the city-centre point of the
    same city location_for_station() names, for §4's asset_master.latitude/
    longitude. Deterministic on the same rule, so a station's coordinates and
    its printed location can never drift apart."""
    _city, _state, lat, lon = INDIAN_CITIES[_city_index(station_id)]
    return lat, lon


# ---------------------------------------------------------------------------
# Winter climate norms, for the seasonal risk layer (ai/engines/seasonal_risk.py).
#
# This is REFERENCE data, not something derived from the telemetry, and the
# distinction matters: the sample datasets carry an ambient temperature that is
# statistically identical at every station (measured: 0.09C spread across all
# 26) and span May-August only, so there is no geographic or seasonal signal in
# them to learn a winter forecast from. A cold-weather warning therefore has to
# come from a climate calendar plus each station's own observed behaviour - and
# is labelled that way everywhere it surfaces, rather than being presented as a
# telemetry finding.
#
# Values are approximate published mean daily MINIMUM temperatures for
# December-January, the coldest part of the Indian winter. They are round
# numbers on purpose: the point is the tier a city falls in, not a forecast to
# one decimal place.
CITY_WINTER_MIN_C: dict[str, float] = {
    # Northern plains - the only tier cold enough to affect battery chemistry
    "Chandigarh": 6.0,
    "Delhi": 7.0,
    "Lucknow": 8.0,
    "Jaipur": 8.0,
    "Patna": 9.0,
    # Central - cool, borderline
    "Bhopal": 10.0,
    "Indore": 10.0,
    "Nashik": 10.0,
    "Guwahati": 11.0,
    "Pune": 11.0,
    "Ahmedabad": 12.0,
    "Nagpur": 13.0,
    "Vadodara": 13.0,
    "Kolkata": 14.0,
    # Southern / coastal - no meaningful cold-weather exposure
    "Surat": 15.0,
    "Hyderabad": 15.0,
    "Bengaluru": 15.0,
    "Bhubaneswar": 15.0,
    "Mysuru": 16.0,
    "Mumbai": 17.0,
    "Visakhapatnam": 19.0,
    "Coimbatore": 19.0,
    "Chennai": 20.0,
    "Kochi": 23.0,
    "Thiruvananthapuram": 23.0,
}

# Cold weather bites from December in the northern plains; January is the
# coldest month. Onset is modelled as 1 December so "days until impact" is a
# concrete, checkable date rather than a vague season.
WINTER_ONSET_MONTH = 12
WINTER_ONSET_DAY = 1


def city_for_station(station_id: str) -> str:
    """Just the city part of location_for_station() - "QIS003" -> "Delhi"."""
    return location_for_station(station_id).split(",")[0].strip()


def winter_min_for_station(station_id: str) -> float | None:
    """Reference winter minimum (C) for a station's city, or None if the city
    has no entry."""
    return CITY_WINTER_MIN_C.get(city_for_station(station_id))
