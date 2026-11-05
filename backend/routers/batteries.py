"""
/batteries — battery-level scoring (ai/engines/battery_*.py), a separate
pipeline from /assets (dock-level). A battery moves between docks via swaps,
so it's scored by battery_id directly rather than by whichever dock it's
currently plugged into. See ai/features/battery_engineering.py.

Fleet-wide, all-asset-type versions of the health distribution and AI risk
summary (battery + charger + station pooled) live under /operations instead
- see backend/routers/operations.py. This router keeps only what's genuinely
battery-scoped, including the health trend (no equivalent daily history
exists for chargers/stations to build one from).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    BatteryLinkage,
    BatteryDetail,
    BatteryFleetSummary,
    BatteryHealthTrendPoint,
    BatterySummary,
    BatteryTelemetryPoint,
)

router = APIRouter(prefix="/batteries", tags=["batteries"])


@router.get("", response_model=list[BatterySummary])
def list_batteries(
    classification: str | None = Query(None, description="Filter by health classification, e.g. AT_RISK"),
    risk_category: str | None = Query(None, description="Filter by risk category, e.g. HIGH"),
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    return repository.list_batteries(
        classification=classification,
        risk_category=risk_category,
        insights_only=insights_only,
    )


@router.get("/summary", response_model=BatteryFleetSummary)
def battery_fleet_summary():
    """Overall Health Score + Asset Health Distribution + AI Risk Summary,
    all at battery granularity. NOTE: declared before /{battery_id} below -
    route order matters here, or "summary" would be parsed as a battery_id."""
    return repository.get_battery_fleet_summary()


@router.get("/health/trend", response_model=list[BatteryHealthTrendPoint])
def battery_health_trend(days: int = Query(7, ge=1, le=30, description="Number of trailing days")):
    """'Battery Health Trend (Overall)' line chart - % Healthy/Warning/
    Critical per day, recomputed from daily telemetry (no precomputed daily
    history exists) - see get_battery_health_trend() in backend/repository.py.
    NOTE: declared before /{battery_id} - route order matters here (see
    battery_fleet_summary() above)."""
    return repository.get_battery_health_trend(days=days)


@router.get("/{battery_id}", response_model=BatteryDetail)
def get_battery(battery_id: str):
    detail = repository.get_battery_detail(battery_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Battery not found: {battery_id}")
    return detail


@router.get("/{battery_id}/telemetry", response_model=list[BatteryTelemetryPoint])
def get_battery_telemetry(battery_id: str, days: int = Query(30, ge=1, le=180)):
    """Per-battery trend chart - the battery-granularity equivalent of
    GET /assets/{asset_id}/telemetry (POC-07 §11 Screen 3)."""
    if repository.get_battery_detail(battery_id) is None:
        raise HTTPException(status_code=404, detail=f"Battery not found: {battery_id}")
    return repository.get_battery_telemetry(battery_id, days=days)


@router.get("/{battery_id}/linkage", response_model=BatteryLinkage)
def get_battery_linkage(battery_id: str, history_limit: int = Query(10, ge=1, le=50)):
    """Where this battery physically sits (station / dock / charger), the score
    of the charger it is sitting on, and its recent swap movements.

    The charger's own health is included deliberately: a battery degrading on a
    charger that is ALSO degrading is a different operational call than one
    degrading on a healthy charger."""
    linkage = repository.get_battery_linkage(battery_id, history_limit=history_limit)
    if linkage is None:
        raise HTTPException(status_code=404, detail=f"Battery not found: {battery_id}")
    return linkage


@router.get("/risk/top", response_model=list[BatterySummary])
def battery_risk_list(
    sort_by: str = Query("risk", pattern="^(risk|impact|priority)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    """"Top At Risk Batteries" table — sorted list with the fields the
    dashboard mockup's table needs (risk score, priority, likely issue)."""
    return repository.get_battery_risk_list(sort_by=sort_by, order=order)
