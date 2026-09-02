#!/usr/bin/env python3
"""
Validation check (not part of the pipeline): confirm battery-level scenario
injection (ai/demo/orchestration.py's inject_scenario(kind="battery")) picks
the right likely_issue for each of the four requirement-doc scenarios, at
both HIGH (the recommended demo severity) and CRITICAL - unlike
scripts/validate_degradation_scenario.py's hand-built synthetic fixtures,
this runs against a REAL battery from the currently-configured dataset via
the actual /demo/inject code path, since that's what a live demo (and the
BAT00994 walkthrough this was built for) actually exercises.

Picks the fleet's own highest-health battery as the target, specifically to
rule out a battery's pre-existing telemetry noise skewing the result - see
ai/demo/scenarios.py's BATTERY_SCENARIO_METRICS module docstring for why
that matters (BAT00994 itself has naturally noisy charging telemetry in the
sample data that this check deliberately avoids depending on).

Usage:
    python3 scripts/validate_battery_degradation_scenario.py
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

# expected_at_high: checked strictly - HIGH severity is confirmed correct for
# every scenario regardless of which battery is targeted.
# expected_at_critical: None means "known limitation, don't assert" - see
# BATTERY_CRITICAL_SCENARIO_METRICS's docstring in ai/demo/scenarios.py for
# why "charging" and "connectivity" specifically can't be asserted here.
EXPECTATIONS = {
    "cooling": {"expected_at_high": "thermal", "expected_at_critical": "thermal"},
    "charging": {"expected_at_high": "charging_anomaly", "expected_at_critical": None},
    "connectivity": {"expected_at_high": "operational", "expected_at_critical": None},
    "station_performance": {"expected_at_high": "capacity_degradation", "expected_at_critical": "capacity_degradation"},
}


def main() -> None:
    raw_dir = resolve_dataset_dir(settings.datasets_dir, settings.default_dataset)
    reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)

    # The fleet's own highest-health battery - see module docstring for why
    # a clean baseline is picked deliberately rather than a fixed battery_id.
    health = load_processed_table("battery_health_scores")
    battery_id = health.sort_values("health_score", ascending=False).iloc[0]["battery_id"]

    header = f"{'scenario':<22} {'severity':<9} {'health':>7} {'class':<9} {'risk':>6} {'category':<9} {'likely_issue_code':<22} result"
    print(f"Target battery: {battery_id} (clean baseline)\n")
    print(header)
    print("-" * len(header))

    all_pass = True
    for scenario, expect in EXPECTATIONS.items():
        for severity, duration in [("HIGH", 5), ("CRITICAL", 7)]:
            reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)
            r = inject_scenario(
                asset_id=battery_id,
                scenario=scenario,
                processed_data_dir=settings.processed_data_dir,
                severity=severity,
                duration_days=duration,
                kind="battery",
            )

            expected_key = "expected_at_high" if severity == "HIGH" else "expected_at_critical"
            expected = expect[expected_key]
            if expected is None:
                ok, label = True, "SKIP (known limitation)"
            else:
                # inject_scenario()'s own return dict only carries the human
                # label (`likely_issue`), not the raw code - read the code
                # back from the risk table it just wrote, same as the API's
                # BatteryDetail.likely_issue_code would.
                risk = load_processed_table("battery_predictive_risk")
                actual_code = risk.set_index("battery_id").loc[battery_id]["likely_issue_code"]
                ok = actual_code == expected
                label = "PASS" if ok else f"FAIL (got {actual_code})"

            all_pass &= ok
            print(
                f"{scenario:<22} {severity:<9} {r['health_score']:>7.1f} {r['health_classification']:<9} "
                f"{r['risk_score']:>5.1f}% {r['risk_category']:<9} {str(expected):<22} {label}"
            )

    print("-" * len(header))
    reset_demo(raw_dir, settings.processed_data_dir, dataset_name=settings.default_dataset)
    print("Reset back to a clean baseline.")
    print("ALL CHECKS PASSED" if all_pass else "SOME CHECKS FAILED")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
