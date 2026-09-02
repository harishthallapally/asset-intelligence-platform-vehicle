"""
/dashboard — thin aggregator endpoints for a screen's first paint. Every
field here is also its own real resource elsewhere (/stations, /chargers,
/batteries/summary, /operations/alerts, /operations/failure-reasons,
/batteries/risk/top) - this bundles them into one response so a dashboard
doesn't have to fire N separate requests just to render, without duplicating
any computation. Individual endpoints remain the source of truth for their
own dedicated screens.
"""

from __future__ import annotations

from fastapi import APIRouter

from backend import repository
from backend.schemas import DashboardCommandCenter

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/command-center", response_model=DashboardCommandCenter)
def command_center():
    return repository.get_dashboard_command_center()
