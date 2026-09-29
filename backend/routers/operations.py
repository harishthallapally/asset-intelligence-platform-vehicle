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
    MaintenanceDueItem,
    RecurrenceAlert,
    RegionalConnectivity,
    RiskListItem,
    SeasonalAlert,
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
    limit: int = Query(10, ge=1, le=500, description="Rows to return. Pass a larger value for the full list."),
    asset_type: str | None = Query(None, description="Filter to one type: STATION | CHARGER | DOCK | BATTERY | VEHICLE"),
    mix: str = Query(
        "balanced",
        pattern="^(balanced|strict)$",
        description=(
            "balanced (default) round-robins the worst of each asset type so all are "
            "represented; strict returns the raw global ranking. Only applies to the default "
            "risk/desc sort with no asset_type filter."
        ),
    ),
):
    """Top risks across EVERY asset type - stations, chargers, docks,
    batteries and vehicles - ranked together, not docks alone.

    Ranking uses the telemetry risk_score, the only score all four types
    share. The station-only composite_* overlay (see /stations/{id}) is
    deliberately not applied here - it would let a station outrank a battery
    on evidence a battery has no way to carry.

    Default mix is "balanced" because the fleet has 3,124 batteries against 26
    stations: a strict top-10 comes back 8 batteries deep, which is accurate
    but useless as a fleet overview. Pass mix=strict for the raw ranking, or
    asset_type=BATTERY to drill into one type.
    """
    try:
        return repository.get_risk_list(
            sort_by=sort_by, order=order, limit=limit, asset_type=asset_type, mix=mix
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@router.get("/seasonal-alerts", response_model=list[SeasonalAlert])
def seasonal_alerts(
    min_severity: str = Query(
        "HIGH",
        pattern="^(LOW|MODERATE|HIGH)$",
        description="Minimum severity. Pass LOW for the full list.",
    ),
):
    """Cold-weather risk projection for stations in cities that get cold enough
    to affect charge acceptance.

    Unlike /operations/predictive-warnings, this is NOT derived from telemetry.
    The sample window is May-August and ambient temperature is effectively
    identical across all stations, so winter exposure cannot be observed in the
    data. This endpoint combines a location climate reference with each
    station's OWN observed charge duration to project the impact - every row
    carries basis="seasonal_projection" and a note saying so. See
    ai/engines/seasonal_risk.py.

    Defaults to HIGH so the response is the short "act on these" list; pass
    min_severity=LOW for every affected station.
    """
    return repository.get_seasonal_alerts(min_severity=min_severity)


@router.get("/maintenance-due", response_model=list[MaintenanceDueItem])
def maintenance_due(
    include_ok: bool = Query(False, description="Also return stations that are on schedule."),
):
    """Preventive-maintenance queue, ordered worst-first.

    Calendar-driven, NOT telemetry-driven - which is the point: a station can
    read perfectly healthy on every live signal and still be months past its
    service date, and no other engine here can see that. Every row carries
    basis="service_schedule". See ai/engines/maintenance_due.py.
    """
    return repository.get_maintenance_due(include_ok=include_ok)


@router.get("/recurrence-alerts", response_model=list[RecurrenceAlert])
def recurrence_alerts(
    min_severity: str = Query("LOW", pattern="^(LOW|MODERATE|HIGH)$"),
):
    """Patterns learned from each station's incident history.

    Two patterns, distinguished by the `pattern` field:
      * seasonal_recurrence - the same season broke this station in multiple
        years, and that season is here (or close) again.
      * frequent_failure - a high failure rate, projected forward by
        mean-time-between-failures.

    Neither is derivable from telemetry: the window is 91 days, so it cannot
    span seasons or years (see ai/reference_maintenance.py). Every row carries
    basis="incident_history" plus live_* fields holding the station's CURRENT
    health and risk, so you can see whether live telemetry corroborates the
    history or contradicts it.
    """
    return repository.get_recurrence_alerts(min_severity=min_severity)


@router.get("/regional-connectivity", response_model=list[RegionalConnectivity])
def regional_connectivity(
    min_severity: str = Query("LOW", pattern="^(LOW|MODERATE|HIGH)$"),
    include_healthy: bool = Query(False, description="Also return regions with no connectivity problem."),
):
    """Connectivity rolled up by region instead of by station.

    Answers what a per-station row cannot: when a station drops off the
    network, is it that cabinet or is the whole area degraded? A region-wide
    drop points at shared backhaul/grid rather than field work on one station.
    Derived entirely from live telemetry - basis="live_telemetry".
    """
    return repository.get_regional_connectivity(
        min_severity=min_severity, include_healthy=include_healthy
    )
