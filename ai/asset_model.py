"""
The common asset model - Phase 1 addendum §4 ("the system must not hardcode
QIS-specific fields into the core asset model").

One registry shape for every monitored asset type. A QIS dock and a 2W EV
differ in their telemetry and in their health dimensions; they must not
differ in how they are identified, located, filtered, or listed. That is
what makes the Command Center's asset-type filter (§15) and the cross-asset
risk table (§17) possible without either side special-casing the other.

§4's field list mixes two different lifetimes, and keeping them apart matters:

  - COMMON_ASSET_COLUMNS below are *registry* facts - written once, at
    ingestion, into asset_master.parquet.
  - health_score / risk_score / risk_level, also named in §4, are *derived*.
    backend/repository.py joins them from the scoring tables on every read.
    They are deliberately NOT stored here: asset_master is rewritten only by
    ingestion, while scores are rewritten by every /demo/inject and every
    background drift cycle, so a stored copy would be stale within one tick.

Type-specific columns (a dock's station_id/dock_id/charger_id, a vehicle's
home station) are appended AFTER the common block and are absent for asset
types that have no such concept. Generic code may only read the common
block; anything reaching for an extension column has to know the asset type
it is looking at.
"""

from __future__ import annotations

import pandas as pd

# Asset *type* is the family a Command Center filter offers (§15: All / QIS /
# 2W EV). Asset *sub-type* is the specific thing within that family - which is
# where the old flat "QIS_DOCK" value now lives, and where a future 3W EV
# would sit under a shared EV family.
ASSET_TYPE_QIS = "QIS"
ASSET_TYPE_2W_EV = "2W_EV"

SUB_TYPE_QIS_DOCK = "QIS_DOCK"
SUB_TYPE_2W = "2W"

# NOTE ON NAMING: §4 lists both `status` and `operational_state`. `status` is
# the registry lifecycle (is this asset commissioned and in service at all);
# the live operational state is carried by the pre-existing
# `operational_status` column, which already means exactly §4's
# `operational_state` and is already part of the shipped /assets response.
# Keeping the existing name rather than renaming it - §5 itself says the field
# list is indicative and "should be aligned with data available" - avoids
# breaking a published API contract to satisfy a spelling.
COMMON_ASSET_COLUMNS: list[str] = [
    "asset_id",
    "asset_type",
    "asset_sub_type",
    "manufacturer",
    "model",
    "location",
    "latitude",
    "longitude",
    "installation_date",
    "commissioning_date",
    "status",
    "operational_status",
    "last_seen",
]

QIS_EXTENSION_COLUMNS: list[str] = [
    "station_id",
    "dock_id",
    "charger_id",
    "row_number",
    "dock_position",
]


def order_asset_columns(df: pd.DataFrame, extension_columns: list[str] | None = None) -> pd.DataFrame:
    """Common block first (always in COMMON_ASSET_COLUMNS order), then this
    asset type's own columns.

    Any common column the caller didn't set is created as null rather than
    left missing, so every asset type produces an identically-shaped frame.
    That is a hard requirement, not tidiness: asset_master is a pd.concat of
    all types, and a concat over frames with differing columns silently
    produces NaN-padded results whose column ORDER depends on which type was
    built first - a difference that would then show up as reordered JSON keys
    in /assets between datasets."""
    result = df.copy()
    for col in COMMON_ASSET_COLUMNS:
        if col not in result.columns:
            result[col] = None
    extras = [c for c in (extension_columns or []) if c in result.columns]
    return result[COMMON_ASSET_COLUMNS + extras]
