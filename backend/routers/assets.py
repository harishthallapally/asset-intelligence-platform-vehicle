"""
/assets — Command Center risk list, Network view, and Asset 360 (POC-07
Screens 1-3).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import AssetDetail, AssetSummary, EventItem, TelemetryPoint

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=list[AssetSummary])
def list_assets(
    classification: str | None = Query(None, description="Filter by health classification, e.g. AT_RISK"),
    risk_category: str | None = Query(None, description="Filter by risk category, e.g. HIGH"),
):
    return repository.list_assets(classification=classification, risk_category=risk_category)


@router.get("/{asset_id}", response_model=AssetDetail)
def get_asset(asset_id: str):
    """QIS dock-level Asset 360.

    §18 requires Asset 360 to change shape by asset type, and each type's
    detail lives on its own router (/vehicles/{id}, /batteries/{id},
    /stations/{id}) because each returns a genuinely different payload. A
    2W EV id reaching this route therefore gets a 404 that NAMES the right
    endpoint rather than a bare "not found" - §17's risk table mixes asset
    types in one list, so a client following a row from it can land here by
    accident, and a silent 404 would look like missing data."""
    detail = repository.get_asset_detail(asset_id)
    if detail is None:
        if repository.resolve_vehicle_id(asset_id) is not None:
            raise HTTPException(
                status_code=404,
                detail=f"{asset_id} is a 2W EV, not a QIS dock - use GET /vehicles/{asset_id}",
            )
        raise HTTPException(status_code=404, detail=f"Asset not found: {asset_id}")
    return detail


@router.get("/{asset_id}/telemetry", response_model=list[TelemetryPoint])
def get_asset_telemetry(asset_id: str, days: int = Query(30, ge=1, le=180)):
    if repository.get_asset_detail(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"Asset not found: {asset_id}")
    return repository.get_asset_telemetry(asset_id, days=days)


@router.get("/{asset_id}/events", response_model=list[EventItem])
def get_asset_events(asset_id: str, limit: int = Query(20, ge=1, le=200)):
    if repository.get_asset_detail(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"Asset not found: {asset_id}")
    return repository.get_asset_events(asset_id, limit=limit)
