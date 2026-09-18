#!/usr/bin/env python3
"""
Validation check (not part of the pipeline): confirm station-level scenario
injection (ai/demo/orchestration.py's inject_scenario(kind="station")) picks
the right likely_issue for each of the four requirement-doc scenarios, at
both HIGH and CRITICAL. Same shape as
scripts/validate_battery_degradation_scenario.py, and for the same reason -
it runs against a REAL station from the configured dataset through the
actual /demo/inject code path.

Unlike the battery table, CRITICAL is asserted for all four scenarios here.
STATION_CRITICAL_SCENARIO_METRICS is built so the spill into non-target
dimensions only ever touches each dimension's QUIET metric (one whose
anomaly label is absent from station_risk.py's UNAMBIGUOUS_SIGNAL_CATEGORY),
which is what keeps the +25 category boost unique to the target - see that
dict's docstring in ai/demo/scenarios.py. This script is what "verified
empirically" in that docstring refers to.

Picks the fleet's own highest-health station as the target so a station's
pre-existing degradation can't be mistaken for the injection's effect.

Usage:
    python3 scripts/validate_station_degradation_scenario.py
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

warnings.filterwarnings("ignore")

from ai.datastore import load_processed_table  # noqa: E402
from ai.demo.orchestration import inject_scenario, reset_demo, resolve_dataset_dir  # noqa: E402
from backend.config import settings  # noqa: E402

# Maps each scenario code to the station_risk.py category it must resolve to.
EXPECTATIONS = {
    "cooling": "environment",
    "charging": "charging_degradation",
    "connectivity": "reliability",
    "station_performance": "throughput_degradation",
}


def main() -> None:
    raw_dir = resolve_dataset_dir(settings.datasets_dir, settings.default_dataset)
    reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)

    health = load_processed_table("station_health_scores")
    station_id = health.sort_values("health_score", ascending=False).iloc[0]["station_id"]

    header = (
        f"{'scenario':<22} {'severity':<9} {'health':>7} {'class':<9} {'risk':>6} "
        f"{'category':<9} {'expected likely_issue':<24} result"
    )
    print(f"Target station: {station_id} (highest health = cleanest baseline)\n")
    print(header)
    print("-" * len(header))

    all_pass = True
    for scenario, expected in EXPECTATIONS.items():
        for severity, duration in [("HIGH", 5), ("CRITICAL", 7)]:
            reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)
            r = inject_scenario(
                asset_id=station_id,
                scenario=scenario,
                processed_data_dir=settings.processed_data_dir,
                severity=severity,
                duration_days=duration,
                kind="station",
            )

            risk = load_processed_table("station_predictive_risk")
            actual_code = risk.set_index("station_id").loc[station_id]["likely_issue_code"]
            ok = actual_code == expected
            # CRITICAL must also actually BE critical - the whole point of the
            # widened metric set is crossing the health<50 line.
            if severity == "CRITICAL":
                ok &= r["health_classification"] == "CRITICAL"
            label = "PASS" if ok else f"FAIL (got {actual_code} / {r['health_classification']})"

            all_pass &= ok
            print(
                f"{scenario:<22} {severity:<9} {r['health_score']:>7.1f} {r['health_classification']:<9} "
                f"{r['risk_score']:>5.1f}% {r['risk_category']:<9} {expected:<24} {label}"
            )

    print("-" * len(header))
    reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)
    print("Reset back to a clean baseline.")
    print("ALL CHECKS PASSED" if all_pass else "SOME CHECKS FAILED")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
