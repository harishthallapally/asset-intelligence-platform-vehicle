from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from ai.ingestion.schemas import (
    ALL_CSV_FILES,
    resolve_dataset_file,
    CATEGORY_COLUMNS,
    CSV_DTYPES,
    CSV_FILES,
    OPTIONAL_CSV_FILES,
    TABLE_SCHEMAS,
    TIMESTAMP_COLUMNS,
)


class IngestionError(Exception):
    """Raised when CSV validation or loading fails."""


@dataclass
class TableLoadResult:
    table_name: str
    source_file: str
    row_count: int
    columns: list[str]
    timestamp_range: dict[str, str] = field(default_factory=dict)


def _validate_columns(table_name: str, df: pd.DataFrame) -> None:
    expected = TABLE_SCHEMAS[table_name]
    missing = [col for col in expected if col not in df.columns]
    if missing:
        raise IngestionError(
            f"{table_name}: missing columns {missing}. Found: {list(df.columns)}"
        )


def _parse_timestamps(table_name: str, df: pd.DataFrame) -> pd.DataFrame:
    for col in TIMESTAMP_COLUMNS.get(table_name, []):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def load_csv_table(raw_data_dir: Path, table_name: str) -> tuple[pd.DataFrame, TableLoadResult]:
    if table_name not in ALL_CSV_FILES:
        raise IngestionError(f"Unknown table: {table_name}")

    source_file = ALL_CSV_FILES[table_name]
    # Gzipped or plain - see resolve_dataset_file(). pandas decompresses from
    # the extension, so the read below is unchanged either way.
    source_path = resolve_dataset_file(raw_data_dir, source_file)
    if source_path is None:
        raise IngestionError(f"Missing source file: {raw_data_dir / source_file} (.gz or plain)")

    # Explicit dtypes (ai/ingestion/schemas.py's CSV_DTYPES) where we have
    # them - see that dict's comment for why this matters at multi-station
    # scale. .get(table_name, {}) leaves station_dock_master (no entry, tiny
    # anyway) reading with pandas' normal type inference.
    df = pd.read_csv(source_path, dtype=CSV_DTYPES.get(table_name, {}))
    for col in CATEGORY_COLUMNS.get(table_name, []):
        # .astype("category") AFTER the read completes, not via read_csv's
        # own dtype= - see CATEGORY_COLUMNS's docstring for why passing
        # dtype="category" straight into read_csv breaks on larger files.
        if col in df.columns:
            df[col] = df[col].astype("category")
    _validate_columns(table_name, df)
    df = _parse_timestamps(table_name, df)

    timestamp_range: dict[str, str] = {}
    for col in TIMESTAMP_COLUMNS.get(table_name, []):
        if col in df.columns and df[col].notna().any():
            timestamp_range[col] = f"{df[col].min()} -> {df[col].max()}"

    result = TableLoadResult(
        table_name=table_name,
        source_file=source_file,
        row_count=len(df),
        columns=list(df.columns),
        timestamp_range=timestamp_range,
    )
    return df, result


def load_all_tables(raw_data_dir: Path) -> tuple[dict[str, pd.DataFrame], list[TableLoadResult]]:
    """Every required table, plus whichever optional tables this dataset
    happens to carry.

    A missing REQUIRED file is still a hard IngestionError - that is a broken
    dataset. A missing OPTIONAL file is simply absent: the four QIS-only
    datasets in data/raw_datasets/ predate 2W EV support and must keep
    ingesting unchanged, so "no vehicle_master.csv" has to mean "this network
    has no vehicles", not "this dataset is invalid".

    An optional file that IS present is validated exactly as strictly as a
    required one - a half-written vehicle_telemetry.csv should fail loudly
    rather than be silently skipped into a vehicle-free fleet.
    """
    tables: dict[str, pd.DataFrame] = {}
    results: list[TableLoadResult] = []

    for table_name in CSV_FILES:
        df, result = load_csv_table(raw_data_dir, table_name)
        tables[table_name] = df
        results.append(result)

    for table_name, source_file in OPTIONAL_CSV_FILES.items():
        if resolve_dataset_file(raw_data_dir, source_file) is None:
            continue
        df, result = load_csv_table(raw_data_dir, table_name)
        tables[table_name] = df
        results.append(result)

    return tables, results
