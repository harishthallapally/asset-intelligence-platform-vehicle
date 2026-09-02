#!/usr/bin/env python3
"""
One-off export for the dashboard team: a synthetic "at-risk" asset in the
exact JSON shape GET /assets/{asset_id} returns, since the real sample data
is currently all-healthy (no failure scenario injected yet - see step 8).
Built from the same cooling-degradation fixture used to validate steps 3-5
(ai/testing/fixtures.py), not fabricated by hand.

Usage:
    python3 scripts/export_sample_dashboard_data.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.engines.anomaly import compute_anomaly_scores  # noqa: E402
from ai.engines.health import compute_health_scores  # noqa: E402
from ai.engines.recommendations import compute_recommendations  # noqa: E402
from ai.engines.risk import compute_predictive_risk  # noqa: E402
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends  # noqa: E402
from ai.testing.fixtures import build_synthetic_daily_features  # noqa: E402


def build_asset_detail(asset_id: str, scenario: str) -> dict:
    daily = build_synthetic_daily_features(asset_id, scenario=scenario, seed=7)
    baselines = compute_baselines(daily, baseline_days=60, exclude_recent_days=5)
    latest = compute_latest_window(daily, window_days=5)
    trends = compute_trends(daily, window_days=5)
    scoring_features = latest.merge(trends, on="asset_id", how="left")

    health = compute_health_scores(scoring_features, baselines)
    anomaly = compute_anomaly_scores(scoring_features, baselines)
    risk = compute_predictive_risk(health, anomaly)
    recs = compute_recommendations(risk)

    h = health.iloc[0]
    a = anomaly.iloc[0]
    r = risk.iloc[0]
    rec = recs.iloc[0]

    return {
        "asset_id": asset_id,
        "station_id": "QIS-DEMO",
        "location": "QIS-DEMO (synthetic - for UI testing only)",
        "asset_type": "QIS",
        "asset_sub_type": "QIS_DOCK",
        "status": "ACTIVE",
        "operational_status": "ACTIVE",
        "health_score": round(float(h["health_score"]), 1),
        "health_classification": h["classification"],
        "anomaly_score": round(float(a["anomaly_score"]), 1),
        "anomaly_severity": a["severity"],
        "risk_score": round(float(r["risk_score"]), 1),
        "risk_category": r["risk_category"],
        "priority": r["priority"],
        "likely_issue": r["likely_issue"],
        "prediction_window": r["prediction_window"],
        "dimension_scores": {
            "temperature": round(float(h["temperature_score"]), 1),
            "charging": round(float(h["charging_score"]), 1),
            "electrical": round(float(h["electrical_score"]), 1),
            "connectivity": round(float(h["connectivity_score"]), 1),
            "operational": round(float(h["operational_score"]), 1),
        },
        "detected_signals": [s.strip() for s in a["detected_signals"].split(";")],
        "sla": rec["sla"],
        "business_impact": rec["business_impact"],
        "suggested_checks": [c.strip() for c in rec["suggested_checks"].split(";")],
        "risk_note": r["risk_note"],
        "scored_at": None,
    }


def main() -> None:
    out_dir = PROJECT_ROOT / "docs" / "sample_data"
    out_dir.mkdir(parents=True, exist_ok=True)

    detail = build_asset_detail("QIS-DEMO-COOLING", scenario="cooling")
    path = out_dir / "asset_detail_at_risk_SYNTHETIC.json"
    path.write_text(json.dumps(detail, indent=2))
    print(f"Wrote {path}")
    print(json.dumps(detail, indent=2))


if __name__ == "__main__":
    main()
