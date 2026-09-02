#!/usr/bin/env python3
"""Step 2: Build daily features, baselines, and scoring features."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.features.pipeline import run_feature_engineering  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    result = run_feature_engineering(settings.processed_data_dir)

    print("Feature engineering complete.")
    print(f"  Assets: {result['asset_count']}")
    print(f"  Daily feature rows: {result['daily_feature_rows']}")
    print(f"  Manifest: {result['manifest_path']}")
    print("  Outputs:")
    for name, path in result["outputs"].items():
        print(f"    - {name}: {path}")


if __name__ == "__main__":
    main()
