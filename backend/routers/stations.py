"""/stations — one level up from docks/chargers, per-station rollups AND
(unlike GET /stations, which is a physical dock/charger rollup) the
station's own real predictive score from ai/engines/station_*.py - see
backend/repository.py's "Station-level" section for the distinction."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    StationBattery,
    StationOverview,
    StationScoreDetail,
    StationScoreSummary,
    StationsSummary,
)

router = APIRouter(prefix="/stations", tags=["stations"])


@router.get("", response_model=list[StationOverview])
def list_stations():
    return repository.get_stations_overview()


@router.get("/summary", response_model=StationsSummary)
def stations_summary():
    return repository.get_stations_summary()


@router.get("/scores", response_model=list[StationScoreSummary])
def list_station_scores(
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    """The station's own predictive score (health/anomaly/risk), not the
    physical dock/charger rollup GET /stations returns. NOTE: declared
    before /{station_id} below - route order matters here, or "scores"
    would be parsed as a station_id."""
    return repository.list_station_scores(insights_only=insights_only)


@router.get("/risk/top", response_model=list[StationScoreSummary])
def station_risk_list(
    sort_by: str = Query("risk", pattern="^(risk|impact|priority)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    """Risk-ranked station list - same shape/sort options as
    /batteries/risk/top, at station granularity."""
    return repository.get_station_risk_list(sort_by=sort_by, order=order)


@router.get("/{station_id}", response_model=StationScoreDetail)
def get_station(
    station_id: str,
    include_context: bool = Query(
        False,
        description=(
            "Include LOW-severity, non-escalating insights (a healthy station's own "
            "'no significant risk' line, a months-out climate projection). Hidden by "
            "default so a real finding is not buried under filler."
        ),
    ),
):
    detail = repository.get_station_detail(station_id, include_context=include_context)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Station not found: {station_id}")
    return detail


@router.get("/{station_id}/batteries", response_model=list[StationBattery])
def get_station_batteries(station_id: str):
    """Every battery currently reporting itself at this station, with the dock
    and charger it occupies plus its own health/risk - risk-ranked."""
    if repository.get_station_detail(station_id) is None:
        raise HTTPException(status_code=404, detail=f"Station not found: {station_id}")
    return repository.get_station_batteries(station_id)
