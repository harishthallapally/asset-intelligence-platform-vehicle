from pathlib import Path

import pandas as pd

from backend.config import settings

# name -> (mtime at last read, the DataFrame read at that mtime). Every API
# request that touches processed data re-reads its parquet file from disk -
# a deliberate choice (see backend/repository.py's module docstring: "reads
# Parquet fresh on every call... guarantees the API always reflects whatever
# is currently on disk") that's free on a local SSD but was confirmed to be
# the dominant cost of every API response once deployed - a single
# /dashboard/command-center call fans out into dozens of these reads across
# its sub-functions, and Railway's disk read latency per file made that
# add up to seconds (the classic "gets faster on repeated calls" pattern
# in the logs was OS page-cache warming, not the app itself changing
# behavior). Caching by mtime keeps the *same* guarantee - the moment
# /demo/reset or /demo/inject rewrites a table, its mtime changes and the
# very next read notices and re-parses it - while skipping disk I/O
# entirely for the overwhelming majority of calls, which are GETs between
# resets. Returns a .copy() on every hit specifically so a caller that
# mutates its result (a few repository.py functions add scratch columns)
# can never corrupt what's shared in the cache - a copy of an
# already-in-RAM DataFrame is still far cheaper than a fresh disk read.
_TABLE_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}


def load_processed_table(name: str) -> pd.DataFrame:
    path = settings.processed_data_dir / f"{name}.parquet"
    if not path.exists():
        _TABLE_CACHE.pop(name, None)
        raise FileNotFoundError(
            f"Missing processed table '{name}'. Run scripts/run_ingestion.py first."
        )

    mtime = path.stat().st_mtime
    cached = _TABLE_CACHE.get(name)
    if cached is not None and cached[0] == mtime:
        return cached[1].copy()

    df = pd.read_parquet(path)
    _TABLE_CACHE[name] = (mtime, df)
    return df.copy()


def load_all_processed() -> dict[str, pd.DataFrame]:
    tables = [
        "asset_master",
        "station_dock_master",
        "charger_data",
        "battery_data",
        "swap_records",
        "peripheral_data",
    ]
    return {name: load_processed_table(name) for name in tables}
