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
    detail = repository.get_asset_detail(asset_id)
    if detail is None:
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
