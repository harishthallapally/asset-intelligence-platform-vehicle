from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ai.datastore import load_processed_table
from ai.engines.app_anomaly import compute_app_anomaly_scores
from ai.engines.app_health import NOT_SCORED, compute_app_health_scores
from ai.engines.app_recommendations import compute_app_recommendations
from ai.engines.app_risk import compute_app_predictive_risk

# Every stage below no-ops rather than raising when the current dataset has no
# software assets - the same contract ai/features/app_pipeline.py's
# run_app_feature_engineering() follows, and for the same reason: reset_demo()
# runs every asset type's stages unconditionally, and the hardware-only
# datasets in data/raw_datasets/ must keep resetting cleanly.
_EMPTY = {"manifest_path": None, "outputs": {}, "cohort_count": 0}


def _load(*tables: str):
    try:
        return [load_processed_table(t) for t in tables]
    except FileNotFoundError:
        return None


def run_app_health_and_anomaly_scoring(processed_data_dir: Path) -> dict:
    loaded = _load("app_scoring_features", "app_baselines")
    if loaded is None:
        return {**_EMPTY, "health_scores": None, "anomaly_scores": None}
    scoring_features, baselines = loaded

    health_scores = compute_app_health_scores(scoring_features, baselines)
    anomaly_scores = compute_app_anomaly_scores(scoring_features, baselines)

    health_path = processed_data_dir / "app_health_scores.parquet"
    anomaly_path = processed_data_dir / "app_anomaly_scores.parquet"
    health_scores.to_parquet(health_path, index=False)
    anomaly_scores.to_parquet(anomaly_path, index=False)

    not_scored = int((health_scores["classification"] == NOT_SCORED).sum()) if not health_scores.empty else 0

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort_count": len(health_scores),
        # §24: NOT SCORED is its own Command Center state, so it is reported
        # here rather than folded into the health summary's other bands.
        "not_scored_count": not_scored,
        "health_summary": health_scores["classification"].value_counts().to_dict(),
        "anomaly_summary": anomaly_scores["severity"].value_counts().to_dict(),
        "top_anomalies": (
            anomaly_scores.head(5)[["asset_id", "anomaly_score", "severity", "detected_signals"]]
            .to_dict(orient="records")
            if not anomaly_scores.empty
            else []
        ),
        "outputs": {
            "app_health_scores": str(health_path),
            "app_anomaly_scores": str(anomaly_path),
        },
    }
    manifest_path = processed_data_dir / "app_scoring_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "health_scores": health_scores,
        "anomaly_scores": anomaly_scores,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
        "cohort_count": manifest["cohort_count"],
        "not_scored_count": not_scored,
    }


def run_app_predictive_risk(processed_data_dir: Path) -> dict:
    loaded = _load("app_health_scores", "app_anomaly_scores", "app_scoring_features")
    if loaded is None:
        return {**_EMPTY, "risk": None}
    health_scores, anomaly_scores, scoring_features = loaded

    risk = compute_app_predictive_risk(health_scores, anomaly_scores, scoring_features)

    risk_path = processed_data_dir / "app_predictive_risk.parquet"
    risk.to_parquet(risk_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort_count": len(risk),
        "risk_summary": risk["risk_category"].value_counts().to_dict() if not risk.empty else {},
        "scenario_summary": (
            risk["scenario_id"].fillna("none").value_counts().to_dict() if not risk.empty else {}
        ),
        "release_attributed": (
            int(risk["attributed_version"].notna().sum()) if not risk.empty else 0
        ),
        "outputs": {"app_predictive_risk": str(risk_path)},
    }
    manifest_path = processed_data_dir / "app_risk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "risk": risk,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
        "cohort_count": manifest["cohort_count"],
    }


def run_app_recommendations(processed_data_dir: Path) -> dict:
    loaded = _load("app_predictive_risk")
    if loaded is None:
        return {**_EMPTY, "recommendations": None}
    (risk,) = loaded

    recommendations = compute_app_recommendations(risk)

    rec_path = processed_data_dir / "app_recommendations.parquet"
    recommendations.to_parquet(rec_path, index=False)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort_count": len(recommendations),
        "priority_summary": (
            recommendations["priority"].value_counts().to_dict() if not recommendations.empty else {}
        ),
        "action_summary": (
            recommendations["action_class"].value_counts().to_dict() if not recommendations.empty else {}
        ),
        "outputs": {"app_recommendations": str(rec_path)},
    }
    manifest_path = processed_data_dir / "app_recommendation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "recommendations": recommendations,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
        "cohort_count": manifest["cohort_count"],
    }
