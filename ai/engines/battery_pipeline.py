from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.engines.battery_anomaly import compute_battery_anomaly_scores
from ai.engines.battery_health import compute_battery_health_scores
from ai.engines.battery_recommendations import compute_battery_recommendations
from ai.engines.battery_risk import compute_battery_predictive_risk


def run_battery_health_and_anomaly_scoring(processed_data_dir: Path) -> dict:
    scoring_features = load_processed_table("battery_scoring_features")
    baselines = load_processed_table("battery_baselines")

    health_scores = compute_battery_health_scores(scoring_features, baselines)
    anomaly_scores = compute_battery_anomaly_scores(scoring_features, baselines)

    health_path = processed_data_dir / "battery_health_scores.parquet"
    anomaly_path = processed_data_dir / "battery_anomaly_scores.parquet"
    health_scores.to_parquet(health_path, index=False)
    anomaly_scores.to_parquet(anomaly_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "battery_count": len(health_scores),
        "health_summary": health_scores["classification"].value_counts().to_dict(),
        "anomaly_summary": anomaly_scores["severity"].value_counts().to_dict(),
        "top_anomalies": anomaly_scores.head(5)[["battery_id", "anomaly_score", "severity", "detected_signals"]]
        .to_dict(orient="records"),
        "outputs": {
            "battery_health_scores": str(health_path),
            "battery_anomaly_scores": str(anomaly_path),
        },
    }
    manifest_path = processed_data_dir / "battery_scoring_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "health_scores": health_scores,
        "anomaly_scores": anomaly_scores,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }


def run_battery_predictive_risk(processed_data_dir: Path) -> dict:
    health_scores = load_processed_table("battery_health_scores")
    anomaly_scores = load_processed_table("battery_anomaly_scores")

    risk = compute_battery_predictive_risk(health_scores, anomaly_scores)

    risk_path = processed_data_dir / "battery_predictive_risk.parquet"
    risk.to_parquet(risk_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "battery_count": len(risk),
        "risk_summary": risk["risk_category"].value_counts().to_dict(),
        "priority_summary": risk["priority"].value_counts().to_dict(),
        "likely_issue_summary": risk["likely_issue_code"].fillna("none").value_counts().to_dict(),
        "top_risk_batteries": risk.head(5)[
            ["battery_id", "risk_score", "risk_category", "priority", "likely_issue", "prediction_window"]
        ].to_dict(orient="records"),
        "outputs": {"battery_predictive_risk": str(risk_path)},
    }
    manifest_path = processed_data_dir / "battery_risk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "risk": risk,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }


def run_battery_recommendations(processed_data_dir: Path) -> dict:
    risk = load_processed_table("battery_predictive_risk")

    recommendations = compute_battery_recommendations(risk)

    output_path = processed_data_dir / "battery_recommendations.parquet"
    recommendations.to_parquet(output_path, index=False)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "battery_count": len(recommendations),
        "priority_summary": recommendations["priority"].value_counts().to_dict(),
        "impact_summary": recommendations["business_impact"].value_counts().to_dict(),
        "top_recommendations": recommendations.head(5)[
            ["battery_id", "priority", "sla", "business_impact", "likely_issue", "suggested_checks"]
        ].to_dict(orient="records"),
        "outputs": {"battery_recommendations": str(output_path)},
    }
    manifest_path = processed_data_dir / "battery_recommendation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "recommendations": recommendations,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }
