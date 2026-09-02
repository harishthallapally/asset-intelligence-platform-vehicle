#!/usr/bin/env python3
"""
Validation check (not part of the pipeline): run the health, anomaly, risk,
and recommendation engines against synthetic assets with a KNOWN degradation
pattern injected, so we can confirm steps 2-5 actually flag a degrading
asset and recommend the right checks before building step 6 (FastAPI) on
top of them. See ai/testing/fixtures.py for details.

Usage:
    python3 scripts/validate_degradation_scenario.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.anomaly import compute_anomaly_scores  # noqa: E402
from ai.engines.field_actions import create_field_action, list_field_actions  # noqa: E402
from ai.engines.health import compute_health_scores  # noqa: E402
from ai.engines.recommendations import SLA_MAP, compute_recommendations  # noqa: E402
from ai.engines.risk import compute_predictive_risk  # noqa: E402
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends  # noqa: E402
from ai.testing.fixtures import build_validation_dataset  # noqa: E402

# What we expect each synthetic asset to look like once scored, so a human
# (or CI later) can see PASS/FAIL at a glance instead of eyeballing numbers.
# likely_issue_code=None means "don't check, any/no category is fine".
EXPECTATIONS = {
    "QIS-TEST-NORMAL": {
        "health_not": None,
        "anomaly_severity_in": {"LOW"},
        "risk_category_in": {"LOW"},
        "likely_issue_code": None,
        "check_keyword": "no action required",
    },
    "QIS-TEST-COOLING": {
        "health_not": "HEALTHY",
        "anomaly_severity_in": {"MEDIUM", "HIGH", "CRITICAL"},
        "risk_category_in": {"MODERATE", "HIGH", "CRITICAL"},
        "likely_issue_code": "cooling",
        "check_keyword": "cooling fan",
    },
    "QIS-TEST-CHARGING": {
        "health_not": "HEALTHY",
        "anomaly_severity_in": {"MEDIUM", "HIGH", "CRITICAL"},
        "risk_category_in": {"MODERATE", "HIGH", "CRITICAL"},
        "likely_issue_code": "charging",
        "check_keyword": "current sensor",
    },
    "QIS-TEST-CONNECTIVITY": {
        "health_not": "HEALTHY",
        "anomaly_severity_in": {"MEDIUM", "HIGH", "CRITICAL"},
        "risk_category_in": {"MODERATE", "HIGH", "CRITICAL"},
        "likely_issue_code": "connectivity",
        "check_keyword": "network",
    },
    "QIS-TEST-STATION_PERFORMANCE": {
        "health_not": "HEALTHY",
        "anomaly_severity_in": {"MEDIUM", "HIGH", "CRITICAL"},
        "risk_category_in": {"MODERATE", "HIGH", "CRITICAL"},
        "likely_issue_code": "station_performance",
        "check_keyword": "swap mechanism",
    },
}


def main() -> None:
    daily_features = build_validation_dataset()

    baselines = compute_baselines(daily_features, baseline_days=60, exclude_recent_days=5)
    latest_window = compute_latest_window(daily_features, window_days=5)
    trends = compute_trends(daily_features, window_days=5)
    scoring_features = latest_window.merge(trends, on="asset_id", how="left")

    health = compute_health_scores(scoring_features, baselines).set_index("asset_id")
    anomaly = compute_anomaly_scores(scoring_features, baselines).set_index("asset_id")
    risk_df = compute_predictive_risk(health.reset_index(), anomaly.reset_index())
    risk = risk_df.set_index("asset_id")
    recommendations = compute_recommendations(risk_df).set_index("asset_id")

    header = f"{'asset_id':<32} {'health':>7} {'class':<10} {'anomaly':>8} {'severity':<10} {'risk':>6} {'category':<10} {'likely_issue':<32} result"
    print(header)
    print("-" * len(header))

    all_pass = True
    for asset_id, expect in EXPECTATIONS.items():
        h = health.loc[asset_id]
        a = anomaly.loc[asset_id]
        r = risk.loc[asset_id]
        rec = recommendations.loc[asset_id]

        ok = True
        if expect["health_not"] is not None and h["classification"] == expect["health_not"]:
            ok = False
        if a["severity"] not in expect["anomaly_severity_in"]:
            ok = False
        if r["risk_category"] not in expect["risk_category_in"]:
            ok = False
        if expect["likely_issue_code"] is not None and r["likely_issue_code"] != expect["likely_issue_code"]:
            ok = False
        if expect["check_keyword"] not in rec["suggested_checks"].lower():
            ok = False
        if rec["priority"] != r["priority"] or rec["sla"] != SLA_MAP[r["priority"]]:
            ok = False
        all_pass &= ok

        print(
            f"{asset_id:<32} {h['health_score']:>7.1f} {h['classification']:<10} "
            f"{a['anomaly_score']:>8.1f} {a['severity']:<10} "
            f"{r['risk_score']:>5.1f}% {r['risk_category']:<10} {str(r['likely_issue_code']):<32} "
            f"{'PASS' if ok else 'FAIL'}"
        )
        print(f"  signals: {a['detected_signals']}")
        print(f"  risk: priority={r['priority']} window={r['prediction_window']} — {r['likely_issue']}")
        print(f"  recommendation: SLA={rec['sla']} impact={rec['business_impact']}")
        print(f"    checks: {rec['suggested_checks']}")

    print("-" * len(header))

    # Field action creation (§10.3) — sanity check on the top at-risk asset.
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        top_asset_id = risk_df.iloc[0]["asset_id"]
        top_rec = recommendations.loc[top_asset_id].to_dict()
        top_rec["asset_id"] = top_asset_id
        action = create_field_action(top_rec, tmp_dir)
        stored = list_field_actions(tmp_dir)
        action_ok = (
            action["action_id"].startswith("FA-")
            and action["status"] == "UNASSIGNED"
            and len(stored) == 1
            and stored.iloc[0]["action_id"] == action["action_id"]
        )
        all_pass &= action_ok
        print(f"Field action creation: {action['action_id']} for {top_asset_id} — {'PASS' if action_ok else 'FAIL'}")

    print("-" * len(header))
    print("ALL CHECKS PASSED" if all_pass else "SOME CHECKS FAILED — review engine thresholds/weights")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
