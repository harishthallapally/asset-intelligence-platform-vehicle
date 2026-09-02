from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ai.datastore import load_processed_table
from ai.engines.vehicle_anomaly import compute_vehicle_anomaly_scores
from ai.engines.vehicle_health import compute_vehicle_health_scores
from ai.engines.vehicle_recommendations import compute_vehicle_recommendations
from ai.engines.vehicle_risk import compute_vehicle_predictive_risk

# Every stage below no-ops rather than raising when the current dataset has no
# vehicles - the same contract ai/features/vehicle_pipeline.py's
# run_vehicle_feature_engineering() follows, and for the same reason:
# reset_demo() runs every asset type's stages unconditionally, and the four
# QIS-only datasets in data/raw_datasets/ must keep resetting cleanly.
_EMPTY = {"manifest_path": None, "outputs": {}, "vehicle_count": 0}


def _load(*tables: str):
    try:
        return [load_processed_table(t) for t in tables]
    except FileNotFoundError:
        return None


def run_vehicle_health_and_anomaly_scoring(processed_data_dir: Path) -> dict:
    loaded = _load("vehicle_scoring_features", "vehicle_baselines")
    if loaded is None:
        return {**_EMPTY, "health_scores": None, "anomaly_scores": None}
    scoring_features, baselines = loaded

    health_scores = compute_vehicle_health_scores(scoring_features, baselines)
    anomaly_scores = compute_vehicle_anomaly_scores(scoring_features, baselines)

    health_path = processed_data_dir / "vehicle_health_scores.parquet"
    anomaly_path = processed_data_dir / "vehicle_anomaly_scores.parquet"
    health_scores.to_parquet(health_path, index=False)
    anomaly_scores.to_parquet(anomaly_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "vehicle_count": len(health_scores),
        "health_summary": health_scores["classification"].value_counts().to_dict(),
        "anomaly_summary": anomaly_scores["severity"].value_counts().to_dict(),
        "top_anomalies": anomaly_scores.head(5)[["asset_id", "anomaly_score", "severity", "detected_signals"]]
        .to_dict(orient="records"),
        "outputs": {
            "vehicle_health_scores": str(health_path),
            "vehicle_anomaly_scores": str(anomaly_path),
        },
    }
    manifest_path = processed_data_dir / "vehicle_scoring_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "health_scores": health_scores,
        "anomaly_scores": anomaly_scores,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
        "vehicle_count": manifest["vehicle_count"],
    }


def run_vehicle_predictive_risk(processed_data_dir: Path) -> dict:
    loaded = _load("vehicle_health_scores", "vehicle_anomaly_scores")
    if loaded is None:
        return {**_EMPTY, "risk": None}
    health_scores, anomaly_scores = loaded

    risk = compute_vehicle_predictive_risk(health_scores, anomaly_scores)

    risk_path = processed_data_dir / "vehicle_predictive_risk.parquet"
    risk.to_parquet(risk_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "vehicle_count": len(risk),
        "risk_summary": risk["risk_category"].value_counts().to_dict(),
        "priority_summary": risk["priority"].value_counts().to_dict(),
        "likely_issue_summary": risk["likely_issue_code"].fillna("none").value_counts().to_dict(),
        "scenario_summary": risk["scenario_id"].fillna("none").value_counts().to_dict(),
        "confidence_summary": risk["confidence_band"].value_counts().to_dict(),
        "top_risk_vehicles": risk.head(5)[
            ["asset_id", "risk_score", "risk_category", "priority", "likely_issue", "scenario_id",
             "confidence", "prediction_window"]
        ].to_dict(orient="records"),
        "outputs": {"vehicle_predictive_risk": str(risk_path)},
    }
    manifest_path = processed_data_dir / "vehicle_risk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {"risk": risk, "manifest_path": str(manifest_path), "outputs": manifest["outputs"],
            "vehicle_count": manifest["vehicle_count"]}


def run_vehicle_recommendations(processed_data_dir: Path) -> dict:
    loaded = _load("vehicle_predictive_risk")
    if loaded is None:
        return {**_EMPTY, "recommendations": None}
    (risk,) = loaded

    recommendations = compute_vehicle_recommendations(risk)

    output_path = processed_data_dir / "vehicle_recommendations.parquet"
    recommendations.to_parquet(output_path, index=False)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "vehicle_count": len(recommendations),
        "priority_summary": recommendations["priority"].value_counts().to_dict(),
        "impact_summary": recommendations["business_impact"].value_counts().to_dict(),
        "top_recommendations": recommendations.head(5)[
            ["asset_id", "priority", "sla", "business_impact", "likely_issue", "recommended_action"]
        ].to_dict(orient="records"),
        "outputs": {"vehicle_recommendations": str(output_path)},
    }
    manifest_path = processed_data_dir / "vehicle_recommendation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {"recommendations": recommendations, "manifest_path": str(manifest_path),
            "outputs": manifest["outputs"], "vehicle_count": manifest["vehicle_count"]}
