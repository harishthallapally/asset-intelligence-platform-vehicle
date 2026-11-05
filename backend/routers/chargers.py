"""
/chargers — two layers over the same physical unit:

  * raw state    : GET /chargers, /chargers/summary - communication and fault
                   state read straight from charger_data.
  * scored state : GET /chargers/scores, /risk/top, /{charger_uid} - the
                   charger's own health/anomaly/predictive-risk/recommendation
                   score from ai/engines/charger_*.py.

The scoring engine is deliberately separate from the dock-level one even
though station_dock_master maps charger:dock 1:1 - the dock engine scores a
swap SLOT (and mixes in battery-side signals to do it), while the charger
engine scores the power-electronics UNIT. See
ai/features/charger_engineering.py's module docstring for the full rationale.

Route order matters: the literal paths (/summary, /scores, /risk/top) are
declared BEFORE /{charger_uid}, or FastAPI would match them as a charger id.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    ChargerBatteryHistoryEntry,
    ChargerScoreDetail,
    ChargerScoreSummary,
    ChargersSummary,
    ChargerStatus,
)

router = APIRouter(prefix="/chargers", tags=["chargers"])


@router.get("", response_model=list[ChargerStatus])
def list_chargers(
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    return repository.list_chargers(insights_only=insights_only)


@router.get("/summary", response_model=ChargersSummary)
def chargers_summary():
    return repository.get_chargers_summary()


@router.get("/scores", response_model=list[ChargerScoreSummary])
def list_charger_scores(
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    """Every registered charger, risk-ranked. Includes chargers that have
    never reported (score fields null, `online` false) - they are offline,
    not absent."""
    return repository.list_charger_scores(insights_only=insights_only)


@router.get("/risk/top", response_model=list[ChargerScoreSummary])
def charger_risk_list(limit: int = Query(10, ge=1, le=100)):
    return repository.get_charger_risk_list(limit=limit)


@router.get("/{charger_uid}", response_model=ChargerScoreDetail)
def get_charger(charger_uid: str):
    """Charger 360. `charger_uid` is "<station_id>-<charger_id>"
    (e.g. QIS018-CHG11) - charger_id alone repeats across stations."""
    detail = repository.get_charger_detail(charger_uid)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown charger: {charger_uid}")
    return detail


@router.get("/{charger_uid}/batteries", response_model=list[ChargerBatteryHistoryEntry])
def charger_battery_history(charger_uid: str, limit: int = Query(10, ge=1, le=100)):
    """Batteries this charger has recently held, newest first."""
    if repository.get_charger_detail(charger_uid) is None:
        raise HTTPException(status_code=404, detail=f"Unknown charger: {charger_uid}")
    return repository.get_charger_battery_history(charger_uid, limit=limit)
