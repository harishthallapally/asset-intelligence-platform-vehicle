#!/usr/bin/env python3
"""
Step 8: Apply a full scenario pack (CSV) in one shot - no per-asset POST
calls needed. Defaults to data/demo/scenario_pack.csv (5 assets HIGH, 5
MEDIUM, 5 LOW, spread across all 4 failure types).

Usage:
    python3 scripts/demo_apply_pack.py [path/to/scenario_pack.csv]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.demo.orchestration import apply_scenario_pack  # noqa: E402
from backend.config import settings  # noqa: E402

DEFAULT_PACK = PROJECT_ROOT / "data" / "demo" / "scenario_pack.csv"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", nargs="?", default=str(DEFAULT_PACK))
    args = parser.parse_args()

    result = apply_scenario_pack(Path(args.csv_path), settings.processed_data_dir)

    print(f"{'asset_id':<14} {'scenario':<32} {'severity':<8} {'risk':>6}  category   priority  likely_issue")
    print("-" * 110)
    for r in result["applied"]:
        print(
            f"{r['asset_id']:<14} {r['scenario_label']:<32} {r['severity']:<8} "
            f"{r['risk_score']:>5.1f}%  {r['risk_category']:<10} {r['priority']:<9} {r['likely_issue']}"
        )

    if result["errors"]:
        print("\nErrors:")
        for e in result["errors"]:
            print(f"  {e['asset_id']}: {e['error']}")

    print(f"\nApplied {len(result['applied'])} of {len(result['applied']) + len(result['errors'])} rows.")
    print("Run scripts/demo_reset.py to return to baseline before or after the real demo.")


if __name__ == "__main__":
    main()
