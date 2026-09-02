#!/usr/bin/env python3
"""
Databricks Apps startup bootstrap: rebuilds the full processed dataset (dock
+ battery pipelines) from the raw CSVs before the API server starts.

Runs on every app start/restart rather than depending on pre-built Parquet
files being synced up with the source code (data/processed/ is gitignored,
and Databricks Apps deploys source, not a Docker build step) - the raw CSVs
are the only thing that needs to ship with the app, and this keeps the same
"repeatable demo" pattern from step 8 (ai/demo/orchestration.reset_demo)
working identically in the cloud as it does locally.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.demo.orchestration import reset_demo  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = reset_demo(settings.raw_data_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)
    print(
        f"Bootstrap complete: {result['asset_count']} assets, {result['battery_count']} batteries "
        f"(dataset={settings.default_dataset}, raw_data_dir={settings.raw_data_dir}, "
        f"processed_data_dir={settings.processed_data_dir})"
    )


if __name__ == "__main__":
    main()
