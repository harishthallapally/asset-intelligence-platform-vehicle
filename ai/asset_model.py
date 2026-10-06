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
# Software asset (V3.0 addendum §6). Its sub-type is the platform, so the
# Command Center filter can offer "Software" and then narrow to Android or iOS
# without the filter knowing anything about cohorts.
ASSET_TYPE_APP_MOBILE = "APP_MOBILE"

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
    # Firmware / software release the asset is currently running. Every asset
    # type carries one - a charger runs charger firmware, a battery its BMS
    # firmware, a vehicle its controller/app software. Surfaced at registry
    # level (not just buried in telemetry) so the version-risk rollup can
    # correlate a failure pattern with a software release.
    "firmware_version",
    "location",
    "latitude",
    "longitude",
    # manufacture_date is the build date, distinct from installation_date
    # (fitted) and commissioning_date (put into service) - all three are §4
    # lifecycle dates. warranty_months is the equipment warranty term; the
    # derived status is computed at read time in backend/repository.py. A 2W
    # EV also carries a separate battery_warranty (distance + time) - this
    # general warranty is the whole-asset one, time-based.
    "manufacture_date",
    "installation_date",
    "commissioning_date",
    "warranty_months",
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

VEHICLE_EXTENSION_COLUMNS: list[str] = [
    "registration_number",
    "home_station_id",
    # Battery warranty (registry facts; derived status is computed at read
    # time in backend/repository.py - see get_vehicle_battery_warranty()).
    "battery_warranty_start",
    "battery_warranty_months",
    "battery_warranty_distance_km",
]

# Fixed order for the concatenated registry. Declared once, here, rather than
# derived from whichever frames happen to be present - see
# concat_asset_frames() for why that distinction matters.
# A software cohort (V3.0 addendum §5.1). These five are what identify the
# population rather than the application: the same app on Android 14 low-RAM
# devices is a different asset from the same app on iOS 18.
APP_EXTENSION_COLUMNS: list[str] = [
    "app_id",
    "platform",
    "os_major",
    "device_class",
    "install_count",
]

ALL_EXTENSION_COLUMNS: list[str] = (
    QIS_EXTENSION_COLUMNS + VEHICLE_EXTENSION_COLUMNS + APP_EXTENSION_COLUMNS
)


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


def concat_asset_frames(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Combine per-asset-type registry frames into one asset_master.

    Not a bare pd.concat. Each type contributes only its OWN extension
    columns, so the frames genuinely differ in shape, and pd.concat resolves
    that by ordering columns as first-frame-wins then appending the rest -
    meaning asset_master's column order would depend on which asset types a
    dataset happens to contain and in what order they were built. A QIS-only
    dataset and a QIS+vehicle dataset would then produce different column
    orders for the same rows, which surfaces as reordered keys in the /assets
    JSON. Reindexing onto the full declared union pins the order instead, and
    fills each type's missing extension columns with null.
    """
    present = [f for f in frames if f is not None and not f.empty]
    columns = COMMON_ASSET_COLUMNS + ALL_EXTENSION_COLUMNS
    if not present:
        return pd.DataFrame(columns=columns)
    return pd.concat(present, ignore_index=True).reindex(columns=columns)
