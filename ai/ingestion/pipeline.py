from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.asset_model import (
    APP_EXTENSION_COLUMNS,
    ASSET_TYPE_2W_EV,
    ASSET_TYPE_APP_MOBILE,
    ASSET_TYPE_QIS,
    QIS_EXTENSION_COLUMNS,
    SUB_TYPE_QIS_DOCK,
    VEHICLE_EXTENSION_COLUMNS,
    concat_asset_frames,
    order_asset_columns,
)
from ai.ingestion.loader import TableLoadResult, load_all_tables
from ai.ingestion.schemas import OPTIONAL_CSV_FILES
from ai.reference import coordinates_for_station, location_for_station


def _qis_asset_id(station_id: pd.Series, dock_id: pd.Series) -> pd.Series:
    """"QIS-<station digits>-<dock digits>", e.g. ("QIS001", "D05") ->
    "QIS-001-05". Factored out so a dock's registry row and its telemetry
    can never key on differently-derived ids."""
    station_num = station_id.str.extract(r"(\d+)$", expand=False).fillna(station_id)
    dock_num = dock_id.str.extract(r"(\d+)$", expand=False).fillna(dock_id)
    return "QIS-" + station_num + "-" + dock_num


def _last_seen_by_asset(charger_data: pd.DataFrame | None) -> pd.Series:
    """asset_id -> most recent telemetry timestamp, for the common model's
    `last_seen` (§4).

    Read from charger_data because that is the table a dock actually reports
    on. Computed here, at ingestion, rather than per-request: one groupby-max
    over an already-parsed datetime column is cheap even at 1.2M rows,
    whereas filling this column at read time would force every /assets call
    to touch a ~46MB raw table for one field.
    """
    if charger_data is None or charger_data.empty:
        return pd.Series(dtype="datetime64[ns]")
    df = charger_data[["station_id", "dock_id", "timestamp"]].copy()
    df["asset_id"] = _qis_asset_id(df["station_id"].astype(str), df["dock_id"].astype(str))
    return df.groupby("asset_id")["timestamp"].max()


def _stable_seed(asset_id: str) -> int:
    """A deterministic per-asset integer, reproducible across processes.
    Python's built-in hash() is salted per run, so it CANNOT be used for
    values baked into a table that must match between ingestion runs - this
    uses hashlib, like ai/reference.py keys city assignment on trailing
    digits for the same reason."""
    import hashlib

    return int(hashlib.md5(asset_id.encode()).hexdigest()[:8], 16)


def _synthesize_lifecycle(asset_id: str) -> dict:
    """A coherent manufacture -> install -> commission lifecycle plus an
    equipment warranty term, synthesized deterministically for QIS docks.

    station_dock_master carries none of these (see "Input CSV format"), and
    the addendum asks for manufacture date / warranty across every asset type.
    Synthesized the same way `location` is - deterministic, reproducible, and
    clearly demo data - rather than fabricated per run. Manufacture dates
    spread across ~2 years so the fleet shows a realistic age range."""
    seed = _stable_seed(asset_id)
    manufacture = pd.Timestamp("2023-01-01") + pd.Timedelta(days=seed % 730)
    installation = manufacture + pd.Timedelta(days=30 + (seed // 730) % 60)
    commissioning = installation + pd.Timedelta(days=5 + (seed // 43800) % 25)
    warranty_months = [24, 36, 36, 60][seed % 4]
    # ISO strings, not date objects: asset_master is a concat of QIS rows and
    # vehicle rows, and the vehicle dates arrive from CSV as strings - mixing
    # date objects and strings in one column makes it un-serializable to
    # Parquet. Strings are what every reader downstream already expects.
    return {
        "manufacture_date": str(manufacture.date()),
        "installation_date": str(installation.date()),
        "commissioning_date": str(commissioning.date()),
        "warranty_months": warranty_months,
    }


def _firmware_by_asset(charger_data: pd.DataFrame | None) -> pd.Series:
    """asset_id -> the charger firmware version it most often reports. This is
    real data (charger_data.firmware_version), surfaced at registry level so
    the version-risk rollup can group assets by the software they run."""
    if charger_data is None or charger_data.empty or "firmware_version" not in charger_data.columns:
        return pd.Series(dtype=object)
    df = charger_data[["station_id", "dock_id", "firmware_version"]].copy()
    df["asset_id"] = _qis_asset_id(df["station_id"].astype(str), df["dock_id"].astype(str))
    # mode per asset (most frequent version reported), robust to a mid-window
    # firmware change leaving a few rows on the old version.
    return df.groupby("asset_id")["firmware_version"].agg(
        lambda s: s.mode().iloc[0] if not s.mode().empty else None
    )


def build_asset_master(
    station_dock_master: pd.DataFrame,
    charger_data: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Build the QIS slice of the operational asset registry, in the common
    asset model shape (ai/asset_model.py, Phase 1 addendum §4).

    For the POC, each charger/dock pair is treated as a monitorable asset.
    asset_id is derived from BOTH station_id and dock_id (e.g. "QIS-001-05")
    so IDs stay globally unique once data covers more than one station —
    dock_id alone (e.g. "D05") is only unique within a single station.

    `asset_type` is now the asset FAMILY ("QIS"), with the previous flat
    "QIS_DOCK" value preserved as `asset_sub_type`. That split is what lets
    §15's Command Center filter offer "All / QIS / 2W EV" without either
    asset type knowing anything about the other.

    manufacturer / model are left null for QIS docks (station_dock_master
    carries no such columns and no screen renders them). manufacture_date /
    installation_date / commissioning_date / warranty_months ARE synthesized
    deterministically (see _synthesize_lifecycle) - the addendum asks for
    manufacture date and warranty across every asset type, and these are
    dates a maintenance view genuinely uses, unlike a made-up manufacturer
    name. firmware_version comes from real charger telemetry.
    """
    assets = station_dock_master.copy()
    assets["asset_id"] = _qis_asset_id(assets["station_id"].astype(str), assets["dock_id"].astype(str))
    assets["asset_type"] = ASSET_TYPE_QIS
    assets["asset_sub_type"] = SUB_TYPE_QIS_DOCK
    # A real "City, State" per station (ai/reference.py), not the raw
    # station_id - none of the sample CSVs carry an actual location
    # anywhere (see "Input CSV format"'s station_dock_master schema).
    assets["location"] = assets["station_id"].map(location_for_station)
    coordinates = [coordinates_for_station(sid) for sid in assets["station_id"]]
    assets["latitude"] = [lat for lat, _lon in coordinates]
    assets["longitude"] = [lon for _lat, lon in coordinates]
    # Registry lifecycle vs live state. station_dock_master carries only
    # dock_status, which is the live one; every dock present in the master is
    # by definition commissioned, so `status` is ACTIVE for all of them. 2W EV
    # rows get a real per-vehicle lifecycle from vehicle_master.csv instead.
    assets["status"] = "ACTIVE"
    assets["operational_status"] = assets["dock_status"]
    assets["last_seen"] = assets["asset_id"].map(_last_seen_by_asset(charger_data))

    # Firmware from real charger telemetry; lifecycle dates + warranty
    # synthesized deterministically (see _synthesize_lifecycle).
    assets["firmware_version"] = assets["asset_id"].map(_firmware_by_asset(charger_data))
    lifecycle = assets["asset_id"].map(_synthesize_lifecycle)
    for field in ("manufacture_date", "installation_date", "commissioning_date", "warranty_months"):
        assets[field] = [lc[field] for lc in lifecycle]

    return order_asset_columns(assets, QIS_EXTENSION_COLUMNS)


def build_vehicle_master(
    vehicle_master: pd.DataFrame,
    vehicle_telemetry: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build the 2W EV slice of the asset registry, in the same common asset
    model shape build_asset_master() produces for QIS docks (§4).

    The two types are deliberately built by separate functions rather than one
    parameterised one: what they share is the OUTPUT shape, not the derivation.
    A dock's location is its station's city and its live state is dock_status;
    a vehicle's registry location is its home depot's city while its live state
    comes from its most recent telemetry row. Forcing those through one
    function would mean a config dict of column mappings that is harder to read
    than the two explicit functions.

    `location`/`latitude`/`longitude` are the vehicle's HOME BASE, derived from
    home_station_id exactly as a dock's are - not its live position. Live GPS
    is per-reading and belongs in vehicle_telemetry (§5 gps_latitude/
    gps_longitude); putting a moving vehicle's current coordinates in a
    registry table would make asset_master go stale between ingests.

    `status` (registry lifecycle) comes from vehicle_master.csv, while
    `operational_status` (§4's operational_state) is the latest reported
    vehicle_status - the same split as a dock's ACTIVE registry row carrying a
    live dock_status.
    """
    vehicles = vehicle_master.copy()
    vehicles["asset_id"] = vehicles["asset_id"].astype(str)
    vehicles["asset_type"] = ASSET_TYPE_2W_EV
    vehicles["location"] = vehicles["home_station_id"].map(location_for_station)
    coordinates = [coordinates_for_station(sid) for sid in vehicles["home_station_id"]]
    vehicles["latitude"] = [lat for lat, _lon in coordinates]
    vehicles["longitude"] = [lon for _lat, lon in coordinates]

    latest = _latest_vehicle_telemetry(vehicle_telemetry)
    vehicles["last_seen"] = vehicles["asset_id"].map(latest["last_seen"])
    # A vehicle with no telemetry at all has no live state to report. Falling
    # back to the registry `status` would claim it is ACTIVE on no evidence,
    # which is precisely the case §6's connectivity monitoring exists to
    # surface - so it stays null and the connectivity dimension can see it.
    vehicles["operational_status"] = vehicles["asset_id"].map(latest["vehicle_status"])

    return order_asset_columns(vehicles, VEHICLE_EXTENSION_COLUMNS)


def build_app_cohort_assets(
    app_cohort_master: pd.DataFrame,
    app_telemetry: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build the software slice of the asset registry, in the same common asset
    model shape the QIS and 2W EV builders produce (§6).

    Two mappings are worth stating, because neither is obvious:

    `firmware_version` carries the cohort's CURRENT app_version. The common
    model already defines that column as "the firmware / software release the
    asset is currently running", and a release is exactly what a software asset
    runs - so putting the app version there means the platform's existing
    version-risk rollup (backend/repository.py) can correlate a failure pattern
    with a release for software with no new machinery at all. That rollup is
    precisely the "ten scattered failures are one bad rollout" view §20's
    attributed_version exists to support, so the reuse is the point rather than
    a coincidence. It is a deliberate refinement of §6, which assigned the
    version to `operational_state` before the common model's own
    firmware_version field was taken into account; carrying it in both would be
    redundant.

    `operational_status` therefore carries the live state instead - whether the
    cohort is still reporting - which is what every other asset type's
    operational_status means and what the §6 column was reaching for.

    latitude/longitude stay null, as §6 requires: a cohort has a region, not a
    position. The columns exist so the registry keeps one shape across types.
    """
    cohorts = app_cohort_master.copy()
    cohorts["asset_id"] = cohorts["asset_id"].astype(str)
    cohorts["asset_type"] = ASSET_TYPE_APP_MOBILE
    cohorts["asset_sub_type"] = cohorts["platform"]
    # §6: the cohort's region IS its location. There is nothing finer to give.
    cohorts["location"] = cohorts.get("region")
    cohorts["latitude"] = None
    cohorts["longitude"] = None
    # A cohort is not manufactured and carries no warranty. Null rather than a
    # synthesized date - unlike a dock, where a plausible lifecycle is useful,
    # inventing a manufacture date for a population of installs would be
    # inventing a fact about nothing.
    cohorts["manufacture_date"] = None
    cohorts["warranty_months"] = None

    latest = _latest_app_telemetry(app_telemetry)
    cohorts["firmware_version"] = cohorts["asset_id"].map(latest["app_version"])
    cohorts["last_seen"] = cohorts["asset_id"].map(latest["last_seen"])
    # A cohort with no telemetry has no live state to report, and saying ACTIVE
    # on no evidence is the same mistake the vehicle builder avoids.
    cohorts["operational_status"] = cohorts["asset_id"].map(latest["reporting_state"])

    return order_asset_columns(cohorts, APP_EXTENSION_COLUMNS)


def _latest_app_telemetry(app_telemetry: pd.DataFrame | None) -> dict[str, pd.Series]:
    """Per-cohort latest rollup facts for the registry."""
    empty = pd.Series(dtype=object)
    if app_telemetry is None or app_telemetry.empty:
        return {"app_version": empty, "last_seen": empty, "reporting_state": empty}

    ordered = app_telemetry.sort_values("timestamp")
    grouped = ordered.groupby("asset_id", observed=True)
    last_seen = grouped["timestamp"].max()
    app_version = grouped["app_version"].last().astype(str)
    # REPORTING / SILENT against the feed's own end, not wall-clock time: the
    # demo dataset is fixed in time, so comparing to now() would mark the whole
    # fleet silent the day after it was generated.
    feed_end = last_seen.max()
    reporting_state = last_seen.map(
        lambda ts: "REPORTING" if (feed_end - ts) <= pd.Timedelta(days=1) else "SILENT"
    )
    return {
        "app_version": app_version,
        "last_seen": last_seen,
        "reporting_state": reporting_state,
    }


def _latest_vehicle_telemetry(vehicle_telemetry: pd.DataFrame | None) -> dict[str, pd.Series]:
    """Per vehicle: its most recent telemetry timestamp and the vehicle_status
    reported at that timestamp. Empty Series when the dataset carries no
    vehicle telemetry, so every caller degrades to nulls rather than raising."""
    empty = {"last_seen": pd.Series(dtype="datetime64[ns]"), "vehicle_status": pd.Series(dtype=object)}
    if vehicle_telemetry is None or vehicle_telemetry.empty:
        return empty

    df = vehicle_telemetry[["asset_id", "timestamp", "vehicle_status"]].copy()
    df = df[df["timestamp"].notna()]
    if df.empty:
        return empty
    # idxmax over timestamp per asset, not .last() on a sort - sort order of
    # equal timestamps is not guaranteed and this table is not written in
    # asset order.
    latest_rows = df.loc[df.groupby("asset_id")["timestamp"].idxmax()].set_index("asset_id")
    return {
        "last_seen": latest_rows["timestamp"],
        "vehicle_status": latest_rows["vehicle_status"].astype(object),
    }


def write_parquet_tables(
    tables: dict[str, pd.DataFrame],
    processed_data_dir: Path,
) -> dict[str, str]:
    processed_data_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}

    for table_name, df in tables.items():
        output_path = processed_data_dir / f"{table_name}.parquet"
        df.to_parquet(output_path, index=False)
        written[table_name] = str(output_path)

    return written


def write_manifest(
    processed_data_dir: Path,
    load_results: list[TableLoadResult],
    asset_count: int,
) -> Path:
    manifest = {
        "ingested_at_utc": datetime.now(timezone.utc).isoformat(),
        "tables": [
            {
                "table_name": r.table_name,
                "source_file": r.source_file,
                "row_count": r.row_count,
                "timestamp_range": r.timestamp_range,
            }
            for r in load_results
        ],
        "asset_count": asset_count,
    }
    manifest_path = processed_data_dir / "ingestion_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest_path


# Every processed table an optional asset type writes across the whole
# pipeline (ingestion + features + all four scoring stages), keyed by the
# optional raw table whose absence means "this dataset has none of them".
# Used to clear a PREVIOUS dataset's outputs when the new one lacks that asset
# type - see run_ingestion(). Only vehicles are optional today; a dataset
# without vehicle CSVs must not keep serving the last dataset's vehicle scores.
OPTIONAL_DERIVED_TABLES: dict[str, list[str]] = {
    "vehicle_master": [
        "vehicle_master",
        "vehicle_telemetry",
        "vehicle_daily_features",
        "vehicle_baselines",
        "vehicle_scoring_features",
        "vehicle_health_scores",
        "vehicle_anomaly_scores",
        "vehicle_predictive_risk",
        "vehicle_recommendations",
    ],
    "app_cohort_master": [
        "app_cohort_master",
        "app_telemetry",
        "app_exit_events",
        "app_daily_features",
        "app_baselines",
        "app_scoring_features",
        "app_health_scores",
        "app_anomaly_scores",
        "app_predictive_risk",
        "app_recommendations",
    ],
}


def _clear_absent_optional_tables(tables: dict, processed_data_dir: Path) -> list[str]:
    """Delete processed parquet left behind by a prior dataset for any
    optional asset type the CURRENT dataset does not contain.

    Without this, resetting from a vehicle dataset to a QIS-only one would
    leave the vehicle_* parquets on disk: run_ingestion never rewrites them
    (no CSVs to write from), and every downstream feature/scoring stage
    no-ops on the missing raw table, so the OLD scores would keep being
    served as if they belonged to the new dataset. Every non-optional asset
    type is safe because run_ingestion overwrites its tables every time."""
    removed: list[str] = []
    for optional_raw, derived in OPTIONAL_DERIVED_TABLES.items():
        if optional_raw in tables:
            continue
        for name in derived:
            path = processed_data_dir / f"{name}.parquet"
            if path.exists():
                path.unlink()
                removed.append(name)
    return removed


def run_ingestion(raw_data_dir: Path, processed_data_dir: Path) -> dict:
    tables, load_results = load_all_tables(raw_data_dir)

    # One registry across every asset type present (§4). A dataset with no
    # vehicle_master.csv simply contributes no vehicle rows - see
    # load_all_tables()'s note on optional tables.
    asset_frames = [build_asset_master(tables["station_dock_master"], tables.get("charger_data"))]
    if "vehicle_master" in tables:
        asset_frames.append(
            build_vehicle_master(tables["vehicle_master"], tables.get("vehicle_telemetry"))
        )
    if "app_cohort_master" in tables:
        asset_frames.append(
            build_app_cohort_assets(tables["app_cohort_master"], tables.get("app_telemetry"))
        )
    asset_master = concat_asset_frames(asset_frames)
    tables["asset_master"] = asset_master

    written = write_parquet_tables(tables, processed_data_dir)
    cleared = _clear_absent_optional_tables(tables, processed_data_dir)
    manifest_path = write_manifest(processed_data_dir, load_results, len(asset_master))

    return {
        "tables_written": written,
        "cleared_optional_tables": cleared,
        "manifest_path": str(manifest_path),
        "asset_count": len(asset_master),
        "load_results": load_results,
    }
