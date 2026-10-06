"""
FastAPI entrypoint (step 6). Serves the outputs of steps 1-5
(ingestion/features/health/anomaly/risk/recommendations) as read-only APIs,
the step 7 AI Copilot, and step 8's demo reset/inject controls.

Run locally:
    uvicorn backend.main:app --reload
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai.demo.orchestration import run_live_update_cycle
from ai.memory_utils import release_memory_to_os
from backend.config import settings
from backend.routers import (
    apps,
    assets,
    batteries,
    chargers,
    copilot,
    dashboard,
    demo,
    operations,
    stations,
    vehicles,
)

# Own handler (not relying on uvicorn's root logging config, which it sets
# up independently and can otherwise swallow this) so a cycle firing is
# actually visible in the console when DATA_DRIFT_INTERVAL_SECONDS is on -
# there's no other way to observe a background task's ticks going by.
logger = logging.getLogger("aip.live_update")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s [live-update] %(message)s"))
    logger.addHandler(_handler)
    logger.propagate = False

# How often to reclaim memory from ordinary (non-reset) traffic - see
# ai/memory_utils.py for why this matters even between resets: glibc's
# malloc doesn't always return freed pandas/numpy allocations to the OS on
# its own, so resident memory can drift upward over sustained request
# volume even with no real Python-level growth (confirmed: no unbounded
# module-level state anywhere in this codebase). ai/demo/orchestration.py's
# reset_demo() already does this after each pipeline stage; this covers
# the gap between resets, when the app might otherwise run for a long time
# serving GETs with nothing ever triggering a trim.
MEMORY_TRIM_INTERVAL_SECONDS = 300

# Background "live data" updates: on each tick, run_live_update_cycle()
# (ai/demo/orchestration.py) both (a) nudges a small random batch of assets
# with organic +/- noise and (b) advances a scripted degradation campaign -
# a fixed, growing pool of assets pushed further toward CRITICAL each tick,
# then healed back to normal and restarted - so a UI that polls the
# dashboard endpoints sees both believable jitter AND a visible worsening
# story over time, with no client ever calling a POST for any of it. Off by
# default (0) so a plain local run or a fresh Railway deploy behaves exactly
# as before; set DATA_DRIFT_INTERVAL_SECONDS=120 (2 minutes - the interval
# this was built and tuned for) to turn it on.
DATA_DRIFT_INTERVAL_SECONDS = int(os.getenv("DATA_DRIFT_INTERVAL_SECONDS", "0"))


async def _periodic_memory_trim() -> None:
    while True:
        await asyncio.sleep(MEMORY_TRIM_INTERVAL_SECONDS)
        await asyncio.to_thread(release_memory_to_os)


async def _periodic_data_drift() -> None:
    while True:
        await asyncio.sleep(DATA_DRIFT_INTERVAL_SECONDS)
        result = await asyncio.to_thread(run_live_update_cycle, settings.processed_data_dir)
        campaign = result["campaign"]
        noise_counts = {e["kind"]: len(e["touched"]) for e in result["noise"]["by_asset_type"]}
        logger.info(
            "live-update cycle: campaign=%s step=%s/%s released=%s | noise touched=%s",
            campaign["phase"],
            campaign["step"],
            campaign["of"],
            campaign.get("released_counts", campaign.get("touched")),
            noise_counts,
        )


def _log_allocator_config() -> None:
    """Report which allocator PyArrow is using at startup.

    Worth a log line because it is invisible otherwise and it decides whether
    this container leaks: PyArrow's bundled mimalloc pool is outside glibc, so
    malloc_trim()/MALLOC_ARENA_MAX cannot reclaim it (see the Dockerfile's
    ARROW_DEFAULT_MEMORY_POOL note). Expect "system" in a deployed container -
    "mimalloc" means the env var did not take effect and memory will ratchet
    under the live-update task."""
    try:
        import pyarrow as pa

        backend = pa.default_memory_pool().backend_name
    except Exception as exc:  # noqa: BLE001 - diagnostics must never block startup
        logger.warning("could not determine PyArrow allocator: %s", exc)
        return
    logger.info(
        "PyArrow allocator=%s | data-drift %s",
        backend,
        f"every {DATA_DRIFT_INTERVAL_SECONDS}s" if DATA_DRIFT_INTERVAL_SECONDS > 0 else "off",
    )
    if backend != "system":
        logger.warning(
            "PyArrow is using %r, not 'system' - malloc_trim cannot reclaim its pages; "
            "set ARROW_DEFAULT_MEMORY_POOL=system",
            backend,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_allocator_config()
    background_tasks = [asyncio.create_task(_periodic_memory_trim())]
    if DATA_DRIFT_INTERVAL_SECONDS > 0:
        background_tasks.append(asyncio.create_task(_periodic_data_drift()))
    try:
        yield
    finally:
        for task in background_tasks:
            task.cancel()


app = FastAPI(
    title="AI Asset Intelligence Platform API",
    description="Phase 1 POC — asset health, anomaly, predictive risk, recommendation, and copilot-context APIs.",
    version="0.1.0",
    lifespan=lifespan,
)

# Permissive CORS for POC/demo convenience (React/Next dev server per §13.1).
# Tighten before any real deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(assets.router)
app.include_router(batteries.router)
app.include_router(vehicles.router)
app.include_router(apps.router)
app.include_router(stations.router)
app.include_router(chargers.router)
app.include_router(operations.router)
app.include_router(copilot.router)
app.include_router(demo.router)
app.include_router(dashboard.router)


@app.get("/health", tags=["system"])
def health_check():
    return {"status": "ok"}
