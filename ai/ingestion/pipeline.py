from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.ingestion.loader import TableLoadResult, load_all_tables
from ai.reference import location_for_station


def build_asset_master(station_dock_master: pd.DataFrame) -> pd.DataFrame:
    """
    Build the operational asset registry.

    For the POC, each charger/dock pair is treated as a monitorable asset.
    asset_id is derived from BOTH station_id and dock_id (e.g. "QIS-001-05")
    so IDs stay globally unique once data covers more than one station —
    dock_id alone (e.g. "D05") is only unique within a single station.
    """
    assets = station_dock_master.copy()
    station_num = assets["station_id"].str.extract(r"(\d+)$", expand=False).fillna(assets["station_id"])
    dock_num = assets["dock_id"].str.extract(r"(\d+)$", expand=False).fillna(assets["dock_id"])
    assets["asset_id"] = "QIS-" + station_num + "-" + dock_num
    assets["asset_type"] = "QIS_DOCK"
    # A real "City, State" per station (ai/reference.py), not the raw
    # station_id - none of the sample CSVs carry an actual location
    # anywhere (see "Input CSV format"'s station_dock_master schema).
    assets["location"] = assets["station_id"].map(location_for_station)
    assets["operational_status"] = assets["dock_status"]
    return assets[
        [
            "asset_id",
            "station_id",
            "dock_id",
            "charger_id",
            "asset_type",
            "location",
            "row_number",
            "dock_position",
            "operational_status",
        ]
    ]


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

    asset_master = build_asset_master(tables["station_dock_master"])
    tables["asset_master"] = asset_master

    written = write_parquet_tables(tables, processed_data_dir)
    manifest_path = write_manifest(processed_data_dir, load_results, len(asset_master))

    return {
        "tables_written": written,
        "manifest_path": str(manifest_path),
        "asset_count": len(asset_master),
        "load_results": load_results,
    }
