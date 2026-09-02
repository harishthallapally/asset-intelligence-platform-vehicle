"""
POC-06 §10.3 — Field Action creation.

Turns a recommendation row into a persisted, trackable record: an action ID,
the recommended checks/SLA/priority frozen at creation time, and a status.
Actual engineer assignment is explicitly out of scope for Phase 1 (§10.3) —
status starts and stays "UNASSIGNED" until POC-07/08 UI work adds a real
assignment flow.

Backed by a flat Parquet file (data/processed/field_actions.parquet)
consistent with every other store in this project — good enough for a
single-demo-instance POC; would need a real DB (per §13.1) once this is
multi-user.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

FIELD_ACTIONS_COLUMNS = [
    "action_id",
    "asset_id",
    "likely_issue_code",
    "likely_issue",
    "priority",
    "sla",
    "business_impact",
    "suggested_checks",
    "risk_score",
    "risk_category",
    "status",
    "created_at_utc",
]


def _store_path(processed_data_dir: Path) -> Path:
    return processed_data_dir / "field_actions.parquet"


def list_field_actions(processed_data_dir: Path) -> pd.DataFrame:
    path = _store_path(processed_data_dir)
    if not path.exists():
        return pd.DataFrame(columns=FIELD_ACTIONS_COLUMNS)
    return pd.read_parquet(path)


def create_field_action(recommendation_row: dict, processed_data_dir: Path) -> dict:
    """
    recommendation_row: one row (as a dict) from compute_recommendations'
    output — must have asset_id, likely_issue_code, likely_issue, priority,
    sla, business_impact, suggested_checks, risk_score, risk_category.
    """
    action = {
        "action_id": f"FA-{uuid.uuid4().hex[:8].upper()}",
        "asset_id": recommendation_row["asset_id"],
        "likely_issue_code": recommendation_row["likely_issue_code"],
        "likely_issue": recommendation_row["likely_issue"],
        "priority": recommendation_row["priority"],
        "sla": recommendation_row["sla"],
        "business_impact": recommendation_row["business_impact"],
        "suggested_checks": recommendation_row["suggested_checks"],
        "risk_score": recommendation_row["risk_score"],
        "risk_category": recommendation_row["risk_category"],
        "status": "UNASSIGNED",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    existing = list_field_actions(processed_data_dir)
    updated = pd.concat([existing, pd.DataFrame([action])], ignore_index=True)
    processed_data_dir.mkdir(parents=True, exist_ok=True)
    updated.to_parquet(_store_path(processed_data_dir), index=False)

    return action
