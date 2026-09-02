from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.engines.station_anomaly import compute_station_anomaly_scores
from ai.engines.station_health import compute_station_health_scores
from ai.engines.station_recommendations import compute_station_recommendations
from ai.engines.station_risk import compute_station_predictive_risk


def run_station_health_and_anomaly_scoring(processed_data_dir: Path) -> dict:
    scoring_features = load_processed_table("station_scoring_features")
    baselines = load_processed_table("station_baselines")

    health_scores = compute_station_health_scores(scoring_features, baselines)
    anomaly_scores = compute_station_anomaly_scores(scoring_features, baselines)

    health_path = processed_data_dir / "station_health_scores.parquet"
    anomaly_path = processed_data_dir / "station_anomaly_scores.parquet"
    health_scores.to_parquet(health_path, index=False)
    anomaly_scores.to_parquet(anomaly_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "station_count": len(health_scores),
        "health_summary": health_scores["classification"].value_counts().to_dict(),
        "anomaly_summary": anomaly_scores["severity"].value_counts().to_dict(),
        "outputs": {
            "station_health_scores": str(health_path),
            "station_anomaly_scores": str(anomaly_path),
        },
    }
    manifest_path = processed_data_dir / "station_scoring_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "health_scores": health_scores,
        "anomaly_scores": anomaly_scores,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }


def run_station_predictive_risk(processed_data_dir: Path) -> dict:
    health_scores = load_processed_table("station_health_scores")
    anomaly_scores = load_processed_table("station_anomaly_scores")

    risk = compute_station_predictive_risk(health_scores, anomaly_scores)

    risk_path = processed_data_dir / "station_predictive_risk.parquet"
    risk.to_parquet(risk_path, index=False)

    manifest = {
        "scored_at_utc": datetime.now(timezone.utc).isoformat(),
        "station_count": len(risk),
        "risk_summary": risk["risk_category"].value_counts().to_dict(),
        "priority_summary": risk["priority"].value_counts().to_dict(),
        "outputs": {"station_predictive_risk": str(risk_path)},
    }
    manifest_path = processed_data_dir / "station_risk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "risk": risk,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }


def run_station_recommendations(processed_data_dir: Path) -> dict:
    risk = load_processed_table("station_predictive_risk")

    recommendations = compute_station_recommendations(risk)

    output_path = processed_data_dir / "station_recommendations.parquet"
    recommendations.to_parquet(output_path, index=False)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "station_count": len(recommendations),
        "priority_summary": recommendations["priority"].value_counts().to_dict(),
        "outputs": {"station_recommendations": str(output_path)},
    }
    manifest_path = processed_data_dir / "station_recommendation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    return {
        "recommendations": recommendations,
        "manifest_path": str(manifest_path),
        "outputs": manifest["outputs"],
    }
