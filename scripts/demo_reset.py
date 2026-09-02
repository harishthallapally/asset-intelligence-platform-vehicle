#!/usr/bin/env python3
"""
Step 8: Reset the demo to a clean baseline (re-runs the full pipeline from a
named dataset's raw CSVs). Defaults to settings.default_dataset
("normal_operations"); pass a dataset name to switch - see
data/raw_datasets/ for what's available, or run with --list.

Usage:
    python3 scripts/demo_reset.py                  # default dataset
    python3 scripts/demo_reset.py degraded_fleet    # named dataset
    python3 scripts/demo_reset.py --list
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.demo.orchestration import list_datasets, reset_demo, resolve_dataset_dir  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", default=None, help="named dataset, e.g. degraded_fleet")
    parser.add_argument("--list", action="store_true", help="list available datasets and exit")
    args = parser.parse_args()

    if args.list:
        for d in list_datasets(settings.datasets_dir):
            print(f"  {d['name']}  ({d['path']})")
        return

    dataset_name = args.dataset or settings.default_dataset
    raw_data_dir = resolve_dataset_dir(settings.datasets_dir, dataset_name)
    result = reset_demo(raw_data_dir, settings.processed_data_dir, dataset_name=dataset_name)

    print(f"Demo reset complete — dataset: {result['dataset']}")
    print(f"  Assets: {result['asset_count']}, Batteries: {result['battery_count']}")
    print(f"  Cleared field actions: {result['cleared_field_actions']}")
    print(f"  Health summary: {result['health_summary']}")
    print(f"  Risk summary: {result['risk_summary']}")
    print(f"  Battery health summary: {result['battery_health_summary']}")
    print(f"  Battery risk summary: {result['battery_risk_summary']}")


if __name__ == "__main__":
    main()
