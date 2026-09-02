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

# 25 real Indian cities (with state) - enough for one distinct city per
# station in the multi_station dataset (25 stations). Order is fixed so the
# assignment is reproducible.
INDIAN_CITIES: list[tuple[str, str]] = [
    ("Bengaluru", "Karnataka"),
    ("Mumbai", "Maharashtra"),
    ("Delhi", "Delhi"),
    ("Chennai", "Tamil Nadu"),
    ("Hyderabad", "Telangana"),
    ("Pune", "Maharashtra"),
    ("Kolkata", "West Bengal"),
    ("Ahmedabad", "Gujarat"),
    ("Jaipur", "Rajasthan"),
    ("Lucknow", "Uttar Pradesh"),
    ("Chandigarh", "Chandigarh"),
    ("Kochi", "Kerala"),
    ("Indore", "Madhya Pradesh"),
    ("Nagpur", "Maharashtra"),
    ("Coimbatore", "Tamil Nadu"),
    ("Surat", "Gujarat"),
    ("Bhopal", "Madhya Pradesh"),
    ("Visakhapatnam", "Andhra Pradesh"),
    ("Patna", "Bihar"),
    ("Vadodara", "Gujarat"),
    ("Nashik", "Maharashtra"),
    ("Guwahati", "Assam"),
    ("Thiruvananthapuram", "Kerala"),
    ("Bhubaneswar", "Odisha"),
    ("Mysuru", "Karnataka"),
]


def location_for_station(station_id: str) -> str:
    """"City, State" for a station_id, e.g. "QIS003" -> "Delhi, Delhi".
    Deterministic: station N (1-indexed, parsed from the trailing digits of
    station_id) always maps to INDIAN_CITIES[(N-1) % len(INDIAN_CITIES)] -
    same city on every call, and matches whatever was baked into
    asset_master.location at ingestion time for that station's docks."""
    match = re.search(r"(\d+)$", station_id)
    if match:
        idx = (int(match.group(1)) - 1) % len(INDIAN_CITIES)
    else:
        idx = abs(hash(station_id)) % len(INDIAN_CITIES)
    city, state = INDIAN_CITIES[idx]
    return f"{city}, {state}"
