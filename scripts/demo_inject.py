#!/usr/bin/env python3
"""
Step 8: Inject a failure scenario into a REAL asset for a live demo.

Usage:
    python3 scripts/demo_inject.py QIS-001-05 cooling --severity HIGH --days 5
    python3 scripts/demo_inject.py BAT00994 charging --kind battery --severity HIGH --days 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.demo.orchestration import inject_scenario, list_scenarios  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    scenario_codes = [s["code"] for s in list_scenarios()]

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset_id", help="e.g. QIS-001-05 (dock), or a battery_id like BAT00994 with --kind battery")
    parser.add_argument("scenario", choices=scenario_codes)
    parser.add_argument("--kind", choices=["dock", "battery"], default="dock")
    parser.add_argument("--severity", choices=["LOW", "MEDIUM", "HIGH", "CRITICAL"], default="HIGH")
    parser.add_argument("--days", type=int, default=5, help="ramp duration, 1-7 days")
    args = parser.parse_args()

    result = inject_scenario(
        asset_id=args.asset_id,
        scenario=args.scenario,
        processed_data_dir=settings.processed_data_dir,
        severity=args.severity,
        duration_days=args.days,
        kind=args.kind,
    )

    print(f"Injected '{result['scenario_label']}' into {result['asset_id']} ({result['kind']}) "
          f"({result['severity']} severity, {result['duration_days']}-day ramp)")
    print(f"  Metrics perturbed: {', '.join(result['metrics_perturbed'])}")
    print(f"  Health:  {result['health_score']} ({result['health_classification']})")
    print(f"  Anomaly: {result['anomaly_score']} ({result['anomaly_severity']})")
    print(f"  Risk:    {result['risk_score']}% ({result['risk_category']}, {result['priority']})")
    print(f"  Likely issue: {result['likely_issue']}")
    print("\nRun scripts/demo_reset.py to return to baseline before the real demo, or again after it.")


if __name__ == "__main__":
    main()
