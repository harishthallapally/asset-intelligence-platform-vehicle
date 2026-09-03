"""
/demo — step 8, demo scenario orchestration (requirements §14).

For live demos: reset to a clean baseline, or inject one of the four POC-02
failure patterns into a real asset, without touching a terminal. Every other
/assets and /operations endpoint picks the change up on the very next request
- there's no cache to invalidate (see backend/repository.py).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from ai.demo.orchestration import (
    apply_scenario_pack,
    inject_scenario,
    list_datasets,
    list_scenarios,
    reset_demo,
    resolve_dataset_dir,
)
from backend.config import settings
from backend.schemas import (
    DatasetInfo,
    DemoApplyPackRequest,
    DemoApplyPackResponse,
    DemoInjectRequest,
    DemoInjectResponse,
    DemoResetRequest,
    DemoResetResponse,
    DemoScenario,
)

router = APIRouter(prefix="/demo", tags=["demo"])

DEFAULT_SCENARIO_PACK = settings.project_root / "data" / "demo" / "scenario_pack.csv"


@router.get("/scenarios", response_model=list[DemoScenario])
def get_scenarios(kind: str = Query("dock", description="dock (default) | battery | vehicle - labels differ per kind")):
    return list_scenarios(kind=kind)


@router.get("/datasets", response_model=list[DatasetInfo])
def get_datasets():
    """Every named raw-CSV dataset available to reset against - a genuinely
    different source (e.g. two different client sites/time periods), not a
    variant produced by /demo/inject."""
    return list_datasets(settings.datasets_dir)


@router.post("/reset", response_model=DemoResetResponse)
def reset(payload: DemoResetRequest = DemoResetRequest()):
    """
    Rebuilds everything from the raw CSVs of the chosen dataset - back to a
    clean starting state for that dataset. Omit `dataset` to use
    settings.default_dataset. Run this before a demo, and again after, so
    the next person starts from the same repeatable state.
    """
    dataset_name = payload.dataset or settings.default_dataset
    try:
        raw_data_dir = resolve_dataset_dir(settings.datasets_dir, dataset_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return reset_demo(raw_data_dir, settings.processed_data_dir, dataset_name=dataset_name)


@router.post("/inject", response_model=DemoInjectResponse)
def inject(payload: DemoInjectRequest):
    """Perturbs a real asset toward one of the four failure patterns, scaled
    off that asset's own baseline, then re-runs detection -> risk ->
    recommendations against it. Call /demo/reset afterward to undo.

    `kind="dock"` (default) expects `asset_id` to be a dock id (e.g.
    "QIS-001-05"); `kind="battery"` expects a battery_id (e.g. "BAT00994");
    `kind="vehicle"` expects a 2W EV id (e.g. "EV-2W-1028") and takes §7-§10's
    scenarios (battery_thermal | battery_performance | motor_thermal |
    connectivity). Optional `start_date` places the window explicitly (§22) -
    see ai/demo/orchestration.py's inject_scenario()."""
    try:
        return inject_scenario(
            asset_id=payload.asset_id,
            scenario=payload.scenario,
            processed_data_dir=settings.processed_data_dir,
            severity=payload.severity,
            duration_days=payload.duration_days,
            kind=payload.kind,
            start_date=payload.start_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/apply-pack", response_model=DemoApplyPackResponse)
def apply_pack(payload: DemoApplyPackRequest = DemoApplyPackRequest()):
    """
    Applies a whole scenario pack (CSV of asset_id/scenario/severity/
    duration_days rows) in one call - the one-click alternative to N
    individual POST /demo/inject calls. Defaults to the bundled
    data/demo/scenario_pack.csv (5 assets HIGH, 5 MEDIUM, 5 LOW, spread
    across all 4 failure types). A row that fails is reported in `errors`;
    the rest still apply.
    """
    csv_path = Path(payload.csv_path) if payload.csv_path else DEFAULT_SCENARIO_PACK
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario pack CSV not found: {csv_path}")
    try:
        return apply_scenario_pack(csv_path, settings.processed_data_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
