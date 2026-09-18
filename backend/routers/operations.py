"""
/operations — Command Center KPIs, Predictive Operations screen,
recommendations, and Field Action creation (POC-06, POC-07 Screens 1 & 4).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    AIRiskSummary,
    AssetHealthDistribution,
    FailureReason,
    FieldActionCreateRequest,
    FieldActionResponse,
    FirmwareVersionRisk,
    FleetAlert,
    OperationsSummary,
    PredictiveWarning,
    RecommendationItem,
    RiskListItem,
)

router = APIRouter(prefix="/operations", tags=["operations"])


@router.get("/summary", response_model=OperationsSummary)
def operations_summary():
    return repository.get_operations_summary()


@router.get("/health-distribution", response_model=AssetHealthDistribution)
def health_distribution():
    """'Asset Health Distribution' donut, pooled across every asset class in
    the sample data - batteries, chargers/docks, stations and 2W EVs - not
    batteries alone. `by_asset_type` carries the per-class breakdown behind
    the pooled total - see get_fleet_health_distribution() in
    backend/repository.py."""
    return repository.get_fleet_health_distribution()


@router.get("/risk-summary", response_model=AIRiskSummary)
def risk_summary():
    """'AI Risk Summary (Next 24 Hrs)' tile, pooled across every asset class
    in the sample data - batteries, chargers/docks, stations and 2W EVs -
    not batteries alone. `maintenance_due` is an approximation - see its `note`.
    `by_asset_type` carries the per-class breakdown behind the pooled total
    - see get_fleet_risk_summary() in backend/repository.py."""
    return repository.get_fleet_risk_summary()


@router.get("/predictive-warnings", response_model=list[PredictiveWarning])
def predictive_warnings(
    asset_type: str | None = Query(None, description="Filter: STATION | DOCK | CHARGER | BATTERY | 2W_EV"),
    min_category: str | None = Query(None, description="Minimum risk_category: LOW | MODERATE | HIGH | CRITICAL"),
):
    """§17's cross-asset risk feed - Station, Dock, Charger, Battery and
    2W EV in one ranked list, which is the point: it proves the platform can
    prioritise different asset types within one operations environment. See
    get_predictive_warnings() in backend/repository.py."""
    try:
        return repository.get_predictive_warnings(asset_type=asset_type, min_category=min_category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/risk", response_model=list[RiskListItem])
def risk_list(
    sort_by: str = Query("risk", pattern="^(risk|impact|priority|location)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    return repository.get_risk_list(sort_by=sort_by, order=order)


@router.get("/recommendations", response_model=list[RecommendationItem])
def recommendations(priority: str | None = Query(None, description="Filter by priority, e.g. P1")):
    return repository.get_recommendations(priority=priority)


@router.get("/field-actions", response_model=list[FieldActionResponse])
def list_field_actions():
    return repository.list_all_field_actions()


@router.post("/field-actions", response_model=FieldActionResponse, status_code=201)
def create_field_action(payload: FieldActionCreateRequest):
    """
    Creates a field action from the asset's current recommendation (§10.3).
    Engineer assignment is out of scope for Phase 1 — status is always
    created as UNASSIGNED.
    """
    try:
        return repository.create_field_action_for_asset(payload.asset_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/alerts", response_model=list[FleetAlert])
def fleet_alerts(limit: int = Query(20, ge=1, le=200)):
    """Cross-fleet "Top Critical Alerts" feed — charger faults, BMS faults,
    station alerts, and swap failures, merged newest-first."""
    return repository.get_fleet_alerts(limit=limit)


@router.get("/failure-reasons", response_model=list[FailureReason])
def failure_reasons(
    limit: int = Query(5, ge=1, le=50),
    scope: str = Query("battery", pattern="^(battery|asset)$"),
):
    """"Top Failure Reasons" — % breakdown of currently detected anomaly
    signals across the fleet. scope=battery (default) or scope=asset."""
    return repository.get_top_failure_reasons(limit=limit, scope=scope)


@router.get("/firmware-risk", response_model=FirmwareVersionRisk)
def firmware_risk():
    """Version-risk rollup: at-risk rate per firmware/software release, with
    any over-represented version flagged as a likely bad rollout. Turns
    scattered per-asset failures into one finding - "these aren't N separate
    problems, they're all on version X". Covers the asset types whose firmware
    varies (chargers, 2W EVs)."""
    return repository.get_firmware_version_risk()
