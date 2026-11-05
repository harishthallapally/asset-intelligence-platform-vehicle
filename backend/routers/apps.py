"""
/apps - the software asset type (V3.0 addendum).

A separate router from /assets and /vehicles for the same reason those are
separate from each other: this is its own scoring pipeline
(ai/engines/app_*.py) over its own telemetry profile (§7), keyed on its own
asset_ids - cohorts (§5.1), not installs and not releases.

Cross-asset views deliberately do NOT live here. §24's Command Center counts
and §25's mixed risk table are served by /dashboard, where every other asset
type's pooled view already lives. The one exception is /{asset_id}/linkage,
which is cohort-scoped by construction: it answers "which stations is THIS
cohort's Bluetooth failure touching", not "how do the asset types compare".

TWO THINGS THIS ROUTER DOES THAT THE OTHERS DO NOT:

  - It exposes a NOT_SCORED health classification (§19.3). A cohort below the
    exposure floor appears in /apps with null scores and that classification,
    and is absent from /apps/risk/top entirely. Both are deliberate: it must
    stay visible in the inventory and must never be ranked, because an absent
    risk number read as a low one is the failure the floor exists to prevent.

  - Every scored response carries `window_sessions` beside the score. A health
    score computed from 900 sessions and one computed from 90,000 are different
    claims, and §26 requires the exposure to sit next to the score rather than
    behind a drill-down.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import repository
from backend.schemas import (
    AppDetail,
    AppExitBreakdown,
    AppFleetSummary,
    AppLinkage,
    AppSummary,
    AppTrendPoint,
)

router = APIRouter(prefix="/apps", tags=["apps"])


@router.get("", response_model=list[AppSummary])
def list_apps(
    classification: str | None = Query(None, description="Health classification, e.g. AT_RISK or NOT_SCORED"),
    risk_category: str | None = Query(None, description="Risk category, e.g. HIGH"),
    platform: str | None = Query(None, description="ANDROID | IOS"),
    device_class: str | None = Query(None, description="LOWRAM | MID | HIGH"),
    manufacturer: str | None = Query(None, description="Device brand, or MIXED"),
    app_version: str | None = Query(None, description="Current release, e.g. 4.12.0"),
    location: str | None = Query(None, description="Substring match on the cohort's region"),
    priority: str | None = Query(None, description="P1 | P2 | P3 | P4"),
    issue_code: str | None = Query(None, description="likely_issue_code, e.g. anr_blocking"),
    scenario_id: str | None = Query(None, description="APP-01 .. APP-05"),
    scored_only: bool = Query(False, description="Exclude cohorts below the §19.3 exposure floor"),
    insights_only: bool = Query(False, description="Return only assets carrying a curated scenario or incident-derived pattern"),
):
    """§24's filter set at cohort granularity, plus the four filters that only
    mean something for software: platform, device class, device brand and
    release.

    Cohorts below the exposure floor are INCLUDED by default - they are part of
    the fleet whether or not they can be scored, and defaulting them out is how
    they stop being noticed."""
    return repository.list_apps(
        classification=classification,
        risk_category=risk_category,
        platform=platform,
        device_class=device_class,
        manufacturer=manufacturer,
        app_version=app_version,
        location=location,
        priority=priority,
        issue_code=issue_code,
        scenario_id=scenario_id,
        scored_only=scored_only,
        insights_only=insights_only,
    )


@router.get("/summary", response_model=AppFleetSummary)
def app_fleet_summary():
    """NOTE: declared before /{asset_id} - route order matters here, or
    "summary" would be parsed as a cohort id."""
    return repository.get_app_fleet_summary()


@router.get("/risk/top", response_model=list[AppSummary])
def app_risk_list(
    sort_by: str = Query("risk", pattern="^(risk|priority)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(20, ge=1, le=200),
):
    """Risk-ranked cohort list - same shape and sort options as
    /vehicles/risk/top.

    Unscorable cohorts never appear here. See the module docstring.

    NOTE: declared before /{asset_id} - see app_fleet_summary()."""
    return repository.get_app_risk_list(sort_by=sort_by, order=order, limit=limit)


@router.get("/{asset_id}", response_model=AppDetail)
def get_app(asset_id: str):
    """§26/§27's software Asset 360."""
    detail = repository.get_app_detail(asset_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Software cohort not found: {asset_id}")
    return detail


@router.get("/{asset_id}/trend", response_model=list[AppTrendPoint])
def get_app_trend(asset_id: str, days: int = Query(30, ge=1, le=180)):
    """§27's trend panel - the daily series the engines actually scored.

    This is where §13's predictive claim is visible rather than asserted: the
    main-thread block p95 climbs days before the ANR rate follows it."""
    if repository.get_app_detail(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"Software cohort not found: {asset_id}")
    return repository.get_app_trend(asset_id, days=days)


@router.get("/{asset_id}/exits", response_model=AppExitBreakdown)
def get_app_exits(asset_id: str, days: int = Query(7, ge=1, le=90)):
    """§8's labelled termination breakdown - which failure mode, on which
    screen. The one view the rollups cannot produce."""
    breakdown = repository.get_app_exit_breakdown(asset_id, days=days)
    if breakdown is None:
        raise HTTPException(status_code=404, detail=f"No exit events for cohort: {asset_id}")
    return breakdown


@router.get("/{asset_id}/linkage", response_model=AppLinkage)
def get_app_linkage(asset_id: str):
    """§23's cross-asset correlation, software side: the stations this cohort's
    Bluetooth failures were touching, each with its own current score.

    A swap failure at a station whose charger and battery are healthy, beside a
    cohort whose Bluetooth success rate has collapsed, is a software regression
    - and that is only visible to a platform holding both sides of the swap."""
    linkage = repository.get_app_linkage(asset_id)
    if linkage is None:
        raise HTTPException(status_code=404, detail=f"Software cohort not found: {asset_id}")
    return linkage
