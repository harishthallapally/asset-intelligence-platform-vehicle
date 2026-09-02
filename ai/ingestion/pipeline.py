from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.asset_model import (
    ASSET_TYPE_QIS,
    QIS_EXTENSION_COLUMNS,
    SUB_TYPE_QIS_DOCK,
    order_asset_columns,
)
from ai.ingestion.loader import TableLoadResult, load_all_tables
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

    manufacturer / model / installation_date / commissioning_date are left
    null for QIS docks: station_dock_master carries no such columns (see
    "Input CSV format") and nothing downstream derives them. Deliberately
    NOT synthesized the way `location` is — ai/reference.py fills location
    because the Network view genuinely needs somewhere to place an asset,
    whereas no screen renders a dock's manufacturer, so inventing one would
    be fabricating client asset data for no gain.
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

    return order_asset_columns(assets, QIS_EXTENSION_COLUMNS)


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


def run_ingestion(raw_data_dir: Path, processed_data_dir: Path) -> dict:
    tables, load_results = load_all_tables(raw_data_dir)

    asset_master = build_asset_master(tables["station_dock_master"], tables.get("charger_data"))
    tables["asset_master"] = asset_master

    written = write_parquet_tables(tables, processed_data_dir)
    manifest_path = write_manifest(processed_data_dir, load_results, len(asset_master))

    return {
        "tables_written": written,
        "manifest_path": str(manifest_path),
        "asset_count": len(asset_master),
        "load_results": load_results,
    }
