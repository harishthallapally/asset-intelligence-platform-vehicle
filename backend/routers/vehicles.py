"""
/vehicles — 2W EV asset type (Phase 1 addendum).

A separate router from /assets for the same reason /batteries is: this is its
own scoring pipeline (ai/engines/vehicle_*.py) over its own telemetry profile
(§5), keyed on its own asset_ids. /assets stays dock-level.

Cross-asset views deliberately do NOT live here - §15's Command Center
filter, §16's pooled counts and §17's mixed risk table are served by
/operations and /dashboard, which is where every other asset type's pooled
view already lives. This router keeps only what is genuinely vehicle-scoped.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    VehicleClassProfile,
    VehicleDetail,
    VehicleFleetSummary,
    VehicleLinkage,
    VehicleSummary,
    VehicleTelemetryPoint,
)

router = APIRouter(prefix="/vehicles", tags=["vehicles"])


@router.get("", response_model=list[VehicleSummary])
def list_vehicles(
    classification: str | None = Query(None, description="Health classification, e.g. AT_RISK"),
    risk_category: str | None = Query(None, description="Risk category, e.g. HIGH"),
    vehicle_class: str | None = Query(None, description="asset_sub_type, e.g. 2W"),
    location: str | None = Query(None, description="Substring match on 'City, State'"),
    priority: str | None = Query(None, description="P1 | P2 | P3 | P4"),
    issue_code: str | None = Query(None, description="likely_issue_code, e.g. battery_thermal"),
    status: str | None = Query(None, description="Registry lifecycle status, e.g. ACTIVE"),
    warranty_status: str | None = Query(None, description="Battery warranty: IN_WARRANTY | EXPIRING_SOON | EXPIRED"),
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    """§15's filter set - Location, Health, Risk, Priority, Issue Type and
    Status - at vehicle granularity, plus battery warranty status."""
    return repository.list_vehicles(
        classification=classification,
        risk_category=risk_category,
        vehicle_class=vehicle_class,
        location=location,
        priority=priority,
        issue_code=issue_code,
        status=status,
        warranty_status=warranty_status,
        insights_only=insights_only,
    )


@router.get("/summary", response_model=VehicleFleetSummary)
def vehicle_fleet_summary():
    """NOTE: declared before /{asset_id} - route order matters here, or
    "summary" would be parsed as a vehicle id."""
    return repository.get_vehicle_fleet_summary()


@router.get("/classes", response_model=list[VehicleClassProfile])
def vehicle_classes():
    """Every configured vehicle class, active or not, straight from
    config/asset_models.json - §11's configurable weights and §23's "future
    additions ... much easier". An inactive class is one the platform defines
    but this deployment does not score (§25 keeps Phase 1 to 2W).

    NOTE: declared before /{asset_id} - see vehicle_fleet_summary()."""
    return repository.list_vehicle_classes()


@router.get("/risk/top", response_model=list[VehicleSummary])
def vehicle_risk_list(
    sort_by: str = Query("risk", pattern="^(risk|impact|priority)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(20, ge=1, le=200),
):
    """Risk-ranked vehicle list - same shape and sort options as
    /batteries/risk/top and /stations/risk/top."""
    return repository.get_vehicle_risk_list(sort_by=sort_by, order=order, limit=limit)


@router.get("/{asset_id}", response_model=VehicleDetail)
def get_vehicle(asset_id: str):
    """§18/§19's 2W EV Asset 360. Accepts both the canonical "EV-2W-1028" and
    the short "EV-1028" the addendum also uses - see resolve_vehicle_id()."""
    detail = repository.get_vehicle_detail(asset_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Vehicle not found: {asset_id}")
    return detail


@router.get("/{asset_id}/telemetry", response_model=list[VehicleTelemetryPoint])
def get_vehicle_telemetry(asset_id: str, days: int = Query(30, ge=1, le=180)):
    """§19's battery-temperature / energy / range trend charts."""
    if repository.resolve_vehicle_id(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"Vehicle not found: {asset_id}")
    return repository.get_vehicle_telemetry(asset_id, days=days)


@router.get("/{asset_id}/linkage", response_model=VehicleLinkage)
def get_vehicle_linkage(asset_id: str):
    """§6's "station proximity" - the vehicle's home depot and that station's
    own score. A vehicle degrading at a station that is also degrading is a
    different operational call from one degrading at a healthy station."""
    linkage = repository.get_vehicle_linkage(asset_id)
    if linkage is None:
        raise HTTPException(status_code=404, detail=f"Vehicle not found: {asset_id}")
    return linkage
