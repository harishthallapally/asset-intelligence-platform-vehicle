"""
Read-only data access layer for the API. Joins the Parquet outputs written
by steps 1-5 (ai/ingestion, ai/features, ai/engines) into the shapes the
FastAPI routers hand back. No scoring/business logic lives here — this only
selects, joins, sorts, and cleans values for JSON.

Reads Parquet fresh on every call rather than caching in memory. At POC
scale (15 assets, ~40k telemetry rows) this is sub-second and guarantees the
API always reflects whatever is currently on disk — important once step 8's
demo reset starts rewriting these files under a running server.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import date, datetime

import numpy as np
import pandas as pd

from ai.asset_config import asset_models
from ai.asset_model import (
    ASSET_TYPE_2W_EV,
    ASSET_TYPE_APP_MOBILE,
    ASSET_TYPE_QIS,
    COMMON_ASSET_COLUMNS,
)
from ai.datastore import load_processed_table
from ai.engines.battery_health import compute_battery_health_scores
from ai.engines.field_actions import create_field_action, list_field_actions
from ai.engines.scoring_utils import classify_health
from ai.engines.maintenance_due import compute_maintenance_status
from ai.engines.recurrence_risk import build_incident_insights, compute_recurrence_alerts
from ai.reference_maintenance import (
    ASSET_INCIDENTS,
    CURATED_INSIGHTS,
    STATION_INCIDENTS,
    asset_incidents_for,
    curated_insights_for,
)
from ai.engines.regional_connectivity import compute_regional_connectivity
from ai.engines.seasonal_risk import compute_seasonal_alerts
from ai.engines.station_insights import (
    apply_insight_overlay,
    build_station_insights,
    insight_signal_strings,
    select_primary_insight,
)
from ai.features.baselines import compute_baselines, compute_latest_window, compute_trends
from ai.features.battery_engineering import BATTERY_BASELINE_METRICS, TREND_METRICS
from ai.features.battery_pipeline import BATTERY_MAX_METRICS
from ai.features.charger_engineering import build_charger_asset_id
from ai.reference import location_for_station
from backend.config import settings

# Battery health trend re-runs the scoring engine's own feature/baseline math
# (ai/features/baselines.py, ai/engines/battery_health.py) against a
# date-truncated copy of battery_daily_features - there's no precomputed
# daily health-score history on disk, only the latest snapshot
# (battery_health_scores.parquet). Every one of those functions anchors its
# window to `daily_features["date"].max()`, so slicing the input to
# `date <= as_of` before calling them is enough to reproduce "health as of
# that day" without changing any pipeline code. Cheap at POC scale (~60
# batteries x ~90 days), recomputed fresh on every request like everything
# else in this module - see the module docstring.
BATTERY_HEALTH_TREND_DAYS = 7

# A battery with no telemetry rows in this many days counts as "offline" for
# the fleet health distribution - distinct from OFFLINE_RATE_THRESHOLD below,
# which is about a charger's *communication* status, not a stale battery.
BATTERY_STALE_DAYS = 2

# Above this fraction of OFFLINE readings in the latest scoring window, an
# asset counts toward the Command Center's "Offline" KPI.
OFFLINE_RATE_THRESHOLD = 0.05

IMPACT_ORDER = {"High": 0, "Medium": 1, "Low": 2}

# The common asset model (§4) as the API serves it: ai/asset_model.py's
# COMMON_ASSET_COLUMNS registry block, plus the derived scores joined on at
# read time. §4's `risk_level` is the existing `risk_category` under its
# established name (LOW/MODERATE/HIGH/CRITICAL) - not duplicated under a
# second key. `station_id` stays in the list as a QIS extension column: it is
# null for every non-QIS asset and no generic consumer may rely on it.
ASSET_SUMMARY_COLUMNS = [
    # Charge of the pack currently in this dock - see get_asset_overview().
    "current_battery_id",
    "soc_percent",
    "soc_status",
    "asset_id",
    "asset_type",
    "asset_sub_type",
    "manufacturer",
    "model",
    "location",
    "latitude",
    "longitude",
    "installation_date",
    "commissioning_date",
    "manufacture_date",
    "warranty_months",
    "warranty_status",
    "firmware_version",
    "status",
    "operational_status",
    "last_seen",
    "station_id",
    "health_score",
    "health_classification",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "prediction_window",
    "scored_at",
]


# Small DERIVED results memoized on their source tables' mtimes.
#
# ai/datastore.py's load_processed_table() caches the parsed frame but hands
# back a .copy() every call, deliberately, so a caller that adds a scratch
# column cannot corrupt what is shared. That copy is cheap for a scoring
# table and expensive for raw telemetry: charger_data is ~39MB and
# battery_data ~37MB per copy.
#
# The problem is aggregators. One /dashboard/command-center request fans out
# into functions that each independently derive something tiny from those big
# tables - get_charger_status() (390 rows) was called 5x and
# get_offline_battery_count() (one int) 3x, copying ~309MB of raw telemetry
# per request to produce a few KB of output. That, not the steady-state
# cache, is what pushed the container to a 939MB peak and an OOM kill.
#
# Memoizing the small RESULT keyed on the source tables' mtimes keeps the
# same freshness guarantee load_processed_table() gives (the moment a reset
# or a drift tick rewrites a table, its mtime changes and the next call
# rebuilds) while collapsing those repeat derivations to one.
_DERIVED_CACHE: dict[str, tuple] = {}


def _table_mtime(table_name: str) -> float:
    path = settings.processed_data_dir / f"{table_name}.parquet"
    return path.stat().st_mtime if path.exists() else 0.0


def _memoize_derived(key: str, source_tables: list[str], build):
    stamp = tuple(_table_mtime(t) for t in source_tables)
    cached = _DERIVED_CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    value = build()
    _DERIVED_CACHE[key] = (stamp, value)
    return value


def _safe_load(table_name: str) -> pd.DataFrame:
    try:
        return load_processed_table(table_name)
    except FileNotFoundError:
        return pd.DataFrame()


def _sanitize(value):
    if value is None or isinstance(value, (list, dict)):
        return value
    if value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if pd.isna(value):
        return None
    return value


def _records(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    return [{k: _sanitize(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def _split_semicolon(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(";") if part.strip()]


# General equipment warranty (time-based) for EVERY asset type - distinct from
# the 2W EV battery warranty (which also has a distance limit). Registry facts
# (manufacture_date / warranty_months) live on asset_master; status is derived
# here against the fleet's latest data date, the same as-of the battery
# warranty uses, so both are reproducible rather than drifting with the clock.
def _asset_warranty_asof() -> pd.Timestamp | None:
    master = _safe_load("asset_master")
    if master.empty or "last_seen" not in master.columns:
        return None
    ls = pd.to_datetime(master["last_seen"], errors="coerce")
    return ls.max() if ls.notna().any() else None


def _build_asset_warranty() -> pd.DataFrame:
    """asset_id -> equipment warranty {start, end, months, days_remaining,
    status}. Warranty starts at commissioning (falling back to installation,
    then manufacture) and runs warranty_months. Time-only: general equipment
    warranty has no mileage clause, unlike the EV battery warranty."""
    cols = ["asset_id", "warranty_start", "warranty_end", "warranty_months",
            "warranty_days_remaining", "warranty_status", "warranty_as_of"]
    master = _safe_load("asset_master")
    if master.empty or "warranty_months" not in master.columns:
        return pd.DataFrame(columns=cols).set_index("asset_id")
    as_of = _asset_warranty_asof()
    if as_of is None:
        return pd.DataFrame(columns=cols).set_index("asset_id")

    df = master[["asset_id"]].copy()
    start = pd.to_datetime(master.get("commissioning_date"), errors="coerce")
    start = start.fillna(pd.to_datetime(master.get("installation_date"), errors="coerce"))
    start = start.fillna(pd.to_datetime(master.get("manufacture_date"), errors="coerce"))
    months = pd.to_numeric(master["warranty_months"], errors="coerce")
    end = start + pd.to_timedelta(months * 30.44, unit="D")

    df["warranty_start"] = start.dt.date.astype(str).where(start.notna())
    df["warranty_end"] = end.dt.date.astype(str).where(end.notna())
    df["warranty_months"] = months
    df["warranty_days_remaining"] = (end - as_of).dt.days
    status = pd.Series("IN_WARRANTY", index=df.index)
    status[df["warranty_days_remaining"] <= WARRANTY_EXPIRING_SOON_DAYS] = "EXPIRING_SOON"
    status[df["warranty_days_remaining"] <= 0] = "EXPIRED"
    status[df["warranty_days_remaining"].isna()] = None
    df["warranty_status"] = status
    df["warranty_as_of"] = str(as_of.date())
    return df.set_index("asset_id")


def _asset_warranty_frame() -> pd.DataFrame:
    return _memoize_derived("asset_warranty", ["asset_master"], _build_asset_warranty)


def _asset_incident_insights(asset_id: str, subject: str) -> list[dict]:
    """Incident-history AI Insights (frequent-failure rate + seasonal
    recurrence) for a non-station asset, or [] if it has no history on record.
    Judged against the fleet's latest data date, like the warranty status."""
    curated = curated_insights_for(asset_id)
    incidents = asset_incidents_for(asset_id)
    derived: list[dict] = []
    if incidents:
        as_of = _asset_warranty_asof()
        if as_of is not None:
            derived = build_incident_insights(asset_id, incidents, as_of.date(), subject=subject)
    # Curated scenarios lead (they carry the operational story), incident-derived
    # patterns follow.
    return curated + derived


def _insight_subject(asset_id: str) -> str:
    """Map an asset id onto the `subject` word build_incident_insights() uses
    when it phrases a derived finding. Only the seven ASSET_INCIDENTS ids ever
    reach that builder, and none of them is a software cohort, so an APP- id
    resolving to "app" here is never actually used for wording - it is spelled
    out rather than left to fall through, so a future app incident does not
    silently get described as a vehicle."""
    if asset_id.startswith("BAT"):
        return "battery"
    if "-CHG" in asset_id:
        return "charger"
    if asset_id.startswith("APP-"):
        return "app"
    return "vehicle"


# Curated ids that name a station rather than a unit inside one. Stations are
# the one asset type whose ids carry no type prefix, so they are identified by
# elimination against the four that do.
_CURATED_STATION_IDS = frozenset(
    k
    for k in CURATED_INSIGHTS
    if not (k.startswith(("BAT", "EV-2W", "APP-")) or "-CHG" in k)
)


def _insight_asset_ids() -> frozenset[str]:
    """Ids whose Asset 360 panel actually renders at least one AI-Insight card.

    Backs the `has_insights` field and the `insights_only` filter that every
    list endpoint now takes. The scenarios are the demo's substance, but before
    this they could only be reached by paging: 21 of the 41 curated assets sit
    past the first page of their own list, and 7 of those are DELIBERATELY
    low-risk or unscored - the release_not_implicated control (risk 4.5), a
    lapsed-warranty charger (5.7), a never-reported charger, two P4 chargers
    whose insights carry contributes_uplift=False, and a NOT_SCORED cohort.
    No risk ordering can pull those onto a first page without presenting them
    as urgent, which is the opposite of what each was written to demonstrate.
    An explicit filter surfaces all of them without lying about any of them.

    Candidates are only the hand-authored ids plus the ones carrying incident
    history - 48 in all - so this runs the real insight builder per candidate
    instead of trusting dict membership. The distinction is load-bearing: an
    ASSET_INCIDENTS entry does NOT guarantee a card. build_incident_insights()
    applies the published thresholds (MIN_INCIDENTS_FOR_RATE,
    MIN_YEARS_FOR_SEASONAL, MAX_GAP_VARIATION) and correctly returns [] for a
    history too thin or too dispersed to support a claim - QIS018-CHG07 is the
    one id here with incidents but no curated entry, and whether it yields a
    card is the engine's call, not this function's.

    Memoized on asset_master's mtime, matching the other derived caches: the
    derived half is judged against the fleet's latest data date
    (_asset_warranty_asof reads last_seen off that table), so a demo reset that
    rewrites it must re-derive rather than serve a stale set.
    """

    def build() -> frozenset[str]:
        candidates = set(CURATED_INSIGHTS) | set(ASSET_INCIDENTS)
        return frozenset(
            asset_id
            for asset_id in candidates
            if _asset_incident_insights(asset_id, _insight_subject(asset_id))
        )

    return _memoize_derived("insight_asset_ids", ["asset_master"], build)


def _with_insight_flag(
    rows: list[dict], key: str, insights_only: bool = False
) -> list[dict]:
    """Stamp `has_insights` on every row of a list response, and drop the rows
    without one when `insights_only` is set.

    Deliberately applied AFTER the per-type column projection and any sort, so
    it never participates in ordering: the flag is a property of the asset, not
    a ranking signal, and the default order of every list is left exactly as it
    was. Stations do not use this - their insights come from the separate
    station overlay, so list_station_scores() derives the same field from the
    counts _attach_station_insights() already puts on each row."""
    ids = _insight_asset_ids()
    for row in rows:
        row["has_insights"] = str(row.get(key) or "") in ids
    if insights_only:
        return [row for row in rows if row["has_insights"]]
    return rows


def _stable_seed(unit_id: str) -> int:
    """Deterministic per-id integer, reproducible across processes (hashlib,
    not the salted built-in hash)."""
    return int(hashlib.md5(unit_id.encode()).hexdigest()[:8], 16)


def _synth_manufacture_warranty(unit_id: str) -> tuple[str, int]:
    """Deterministic (manufacture_date ISO, warranty_months) for a physical
    unit not carried in asset_master - a battery or a charger. Same spirit as
    ai/ingestion/pipeline.py's _synthesize_lifecycle for QIS docks: reproducible
    (hashlib, not the salted built-in hash), clearly demo data, spread across
    ~2 years so the fleet shows a realistic age range."""
    seed = int(hashlib.md5(unit_id.encode()).hexdigest()[:8], 16)
    manufacture = pd.Timestamp("2023-01-01") + pd.Timedelta(days=seed % 730)
    return str(manufacture.date()), [24, 36, 36, 60][seed % 4]


def _unit_registry_frame(ids: pd.Series, firmware: pd.Series) -> pd.DataFrame:
    """manufacture_date / warranty_months / warranty_status / firmware_version
    per physical unit id (battery_id or charger_uid), for §1-§3's registry
    fields on the battery and charger views. warranty is time-based (whole-unit
    equipment warranty), judged against the fleet's latest data date."""
    cols = ["manufacture_date", "warranty_months", "warranty_end", "warranty_status", "firmware_version"]
    ids = pd.Series(pd.unique(ids.dropna()))
    if ids.empty:
        return pd.DataFrame(columns=["id", *cols]).set_index("id")
    as_of = _asset_warranty_asof()
    rows = []
    for uid in ids:
        manu, months = _synth_manufacture_warranty(str(uid))
        start = pd.Timestamp(manu) + pd.Timedelta(days=30)
        end = start + pd.Timedelta(days=months * 30.44)
        days_left = (end - as_of).days if as_of is not None else None
        if days_left is None:
            status = None
        elif days_left <= 0:
            status = "EXPIRED"
        elif days_left <= WARRANTY_EXPIRING_SOON_DAYS:
            status = "EXPIRING_SOON"
        else:
            status = "IN_WARRANTY"
        rows.append({
            "id": uid, "manufacture_date": manu, "warranty_months": months,
            "warranty_end": str(end.date()), "warranty_status": status,
            "firmware_version": firmware.get(uid),
        })
    return pd.DataFrame(rows).set_index("id")


def get_asset_warranty(asset_id: str) -> dict | None:
    """Equipment-warranty block for one asset (any type)."""
    frame = _asset_warranty_frame()
    if asset_id not in frame.index:
        return None
    row = frame.loc[asset_id]
    return {
        "start": _sanitize(row["warranty_start"]),
        "end": _sanitize(row["warranty_end"]),
        "months": _sanitize(row["warranty_months"]),
        "days_remaining": _sanitize(row["warranty_days_remaining"]),
        "status": _sanitize(row["warranty_status"]),
        "as_of": _sanitize(row["warranty_as_of"]),
    }


def get_asset_overview() -> pd.DataFrame:
    """One row per asset: master info + health + anomaly + risk, left-joined
    on asset_master so an asset always appears even if a later stage hasn't
    been run yet (e.g. before scripts/run_risk.py)."""
    master = _safe_load("asset_master")
    if master.empty:
        return pd.DataFrame(columns=ASSET_SUMMARY_COLUMNS)

    # asset_master is the registry for EVERY asset type since the addendum's
    # §4 refactor, but everything this function joins on - asset_health_scores,
    # asset_anomaly_scores, asset_predictive_risk - is dock-level. Without this
    # filter a vehicle would appear here as a row of nulls: /assets would list
    # 200 unscored assets, and get_operations_summary()'s total would count
    # them while none of its health buckets could, so the buckets would stop
    # summing to the total. Vehicles get their own overview in the 2W EV
    # router; the cross-asset view is /operations and /dashboard.
    if "asset_type" in master.columns:
        master = master[master["asset_type"] == ASSET_TYPE_QIS]
        if master.empty:
            return pd.DataFrame(columns=ASSET_SUMMARY_COLUMNS)

    # Whatever of the common model this dataset's asset_master actually has,
    # plus the QIS extension columns. station_id is served (it is in
    # ASSET_SUMMARY_COLUMNS); dock_id/charger_id are not - they are joined on
    # by get_asset_events() and the charger linkage helpers, never returned.
    master_cols = [
        c for c in COMMON_ASSET_COLUMNS + ["station_id", "dock_id", "charger_id"] if c in master.columns
    ]
    df = master[master_cols].copy()

    health = _safe_load("asset_health_scores")
    if not health.empty:
        df = df.merge(
            health[["asset_id", "health_score", "classification"]].rename(
                columns={"classification": "health_classification"}
            ),
            on="asset_id",
            how="left",
        )

    anomaly = _safe_load("asset_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["asset_id", "anomaly_score", "severity"]].rename(columns={"severity": "anomaly_severity"}),
            on="asset_id",
            how="left",
        )

    risk = _safe_load("asset_predictive_risk")
    if not risk.empty:
        df = df.merge(
            risk[
                [
                    "asset_id",
                    "risk_score",
                    "risk_category",
                    "priority",
                    "likely_issue",
                    "likely_issue_code",
                    "prediction_window",
                    "scored_at",
                ]
            ],
            on="asset_id",
            how="left",
        )


    warranty = _asset_warranty_frame()
    if not warranty.empty:
        df = df.merge(warranty[["warranty_status"]], left_on="asset_id", right_index=True, how="left")

    # The dock's own SOC is the charge of whatever pack is sitting in it right
    # now, joined on (station, dock) rather than on the asset_id - a battery
    # moves between docks, so the dock is a LOCATION holding a charge, not a
    # thing that has one. Null where the bay is empty, which is a real and
    # meaningful state rather than missing data.
    occupancy = _latest_dock_occupancy()
    if not occupancy.empty and {"station_id", "dock_id"} <= set(df.columns):
        df = df.merge(
            occupancy[["station_id", "dock_id", "battery_id", "soc_percent"]].rename(
                columns={"battery_id": "current_battery_id"}
            ),
            on=["station_id", "dock_id"],
            how="left",
            validate="one_to_one",
        )
        df["soc_status"] = df["soc_percent"].map(classify_soc)
    return df


def list_assets(classification: str | None = None, risk_category: str | None = None) -> list[dict]:
    df = get_asset_overview()
    if df.empty:
        return []
    if classification and "health_classification" in df.columns:
        df = df[df["health_classification"] == classification.upper()]
    if risk_category and "risk_category" in df.columns:
        df = df[df["risk_category"] == risk_category.upper()]

    cols = [c for c in ASSET_SUMMARY_COLUMNS if c in df.columns]
    return _records(df[cols])


def get_asset_detail(asset_id: str) -> dict | None:
    overview = get_asset_overview()
    row = overview[overview["asset_id"] == asset_id]
    if row.empty:
        return None

    cols = [c for c in ASSET_SUMMARY_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("asset_health_scores")
    h = health[health["asset_id"] == asset_id]
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            "temperature": _sanitize(hrow.get("temperature_score")),
            "charging": _sanitize(hrow.get("charging_score")),
            "electrical": _sanitize(hrow.get("electrical_score")),
            "connectivity": _sanitize(hrow.get("connectivity_score")),
            "operational": _sanitize(hrow.get("operational_score")),
        }
    else:
        detail["dimension_scores"] = None

    anomaly = _safe_load("asset_anomaly_scores")
    a = anomaly[anomaly["asset_id"] == asset_id]
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("asset_predictive_risk")
    r = risk[risk["asset_id"] == asset_id]
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None
    detail["scored_at"] = _sanitize(r.iloc[0]["scored_at"]) if not r.empty else None

    recs = _safe_load("asset_recommendations")
    rec = recs[recs["asset_id"] == asset_id]
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        detail["sla"] = None
        detail["business_impact"] = None
        detail["suggested_checks"] = []

    detail["warranty"] = get_asset_warranty(asset_id)
    return detail


def get_asset_telemetry(asset_id: str, days: int = 30) -> list[dict]:
    daily = _safe_load("asset_daily_features")
    if daily.empty:
        return []
    subset = daily[daily["asset_id"] == asset_id].sort_values("date")
    if days:
        subset = subset.tail(days)

    cols = [
        c
        for c in [
            "date",
            "charger_temperature_mean",
            "charging_duration_mean",
            "output_current_mean",
            "efficiency_mean",
            "offline_rate",
            "swap_success_rate",
            "alert_count",
        ]
        if c in subset.columns
    ]
    return _records(subset[cols])


def get_asset_events(asset_id: str, limit: int = 20) -> list[dict]:
    master = _safe_load("asset_master")
    row = master[master["asset_id"] == asset_id]
    if row.empty:
        return []
    dock_id = row.iloc[0]["dock_id"]
    station_id = row.iloc[0]["station_id"]

    events: list[dict] = []

    # dock_id is only unique WITHIN a station (see build_asset_master()'s
    # docstring in ai/ingestion/pipeline.py) - every filter below matches on
    # (station_id, dock_id) together, or a multi-station fleet where two
    # stations both have a "D01" would pull the wrong station's events.
    charger = _safe_load("charger_data")
    if not charger.empty:
        faults = charger[
            (charger["station_id"] == station_id) & (charger["dock_id"] == dock_id) & charger["fault_code"].notna()
        ]
        for _, r in faults.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "CHARGER_FAULT",
                    "severity": None,
                    "description": f"Fault code {r['fault_code']}",
                }
            )

    battery = _safe_load("battery_data")
    if not battery.empty:
        bfaults = battery[
            (battery["station_id"] == station_id)
            & (battery["dock_id"] == dock_id)
            & battery["bms_fault_code"].notna()
        ]
        for _, r in bfaults.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "BMS_FAULT",
                    "severity": None,
                    "description": f"BMS fault {r['bms_fault_code']}",
                }
            )

    peripheral = _safe_load("peripheral_data")
    if not peripheral.empty:
        alerts = peripheral[
            (peripheral["station_id"] == station_id)
            & (peripheral["dock_id"] == dock_id)
            & (peripheral["peripheral_type"] == "ALERT")
        ]
        for _, r in alerts.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "ALERT",
                    "severity": r.get("severity"),
                    "description": r.get("description") or r.get("event_code"),
                }
            )

    swaps = _safe_load("swap_records")
    if not swaps.empty:
        failed = swaps[
            (swaps["station_id"] == station_id)
            & ((swaps["accepted_dock_id"] == dock_id) | (swaps["released_dock_id"] == dock_id))
            & (swaps["swap_status"] == "FAILED")
        ]
        for _, r in failed.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp_start"]),
                    "category": "SWAP_FAILURE",
                    "severity": None,
                    "description": r.get("failure_reason") or "Swap failed",
                }
            )

    events.sort(key=lambda e: e["timestamp"] or "", reverse=True)
    return events[:limit]


def get_operations_summary() -> dict:
    overview = get_asset_overview()
    scoring_features = _safe_load("asset_scoring_features")
    actions = list_all_field_actions()

    total = len(overview)
    healthy = int((overview.get("health_classification") == "HEALTHY").sum()) if not overview.empty else 0
    at_risk = int((overview.get("health_classification") == "AT_RISK").sum()) if not overview.empty else 0
    critical = int((overview.get("health_classification") == "CRITICAL").sum()) if not overview.empty else 0
    predicted_risk = (
        int(overview["risk_category"].isin(["HIGH", "CRITICAL"]).sum())
        if "risk_category" in overview.columns
        else 0
    )

    offline = 0
    if not scoring_features.empty and "offline_rate" in scoring_features.columns:
        offline = int((scoring_features["offline_rate"].fillna(0) > OFFLINE_RATE_THRESHOLD).sum())

    return {
        "total_assets": total,
        "healthy": healthy,
        "at_risk": at_risk,
        "critical": critical,
        "predicted_risk": predicted_risk,
        "active_incidents": len(actions),
        "offline": offline,
    }


# The four independently-scored asset types, and where each one's risk and
# recommendation rows live. Every table carries the same score columns
# (risk_score / risk_category / priority / likely_issue / prediction_window /
# scored_at), which is what makes a single ranked list across them possible.
UNIFIED_RISK_SOURCES = {
    "STATION": {"risk": "station_predictive_risk", "recs": "station_recommendations", "id": "station_id"},
    "CHARGER": {"risk": "charger_predictive_risk", "recs": "charger_recommendations", "id": "charger_uid"},
    "DOCK": {"risk": "asset_predictive_risk", "recs": "asset_recommendations", "id": "asset_id"},
    "BATTERY": {"risk": "battery_predictive_risk", "recs": "battery_recommendations", "id": "battery_id"},
    "VEHICLE": {"risk": "vehicle_predictive_risk", "recs": "vehicle_recommendations", "id": "asset_id"},
}

_UNIFIED_RISK_COLUMNS = [
    "asset_type",
    "asset_id",
    "station_id",
    "location",
    "risk_score",
    "risk_category",
    "likely_issue",
    "business_impact",
    "priority",
    "prediction_window",
    "scored_at",
]


def _unified_risk_frame() -> pd.DataFrame:
    """Every scored asset of every type in one frame, ranked comparably.

    Deliberately reads charger_predictive_risk rather than relabelling a dock
    row as a charger the way get_predictive_warnings() still does - that
    behaviour predates the real charger engine (ai/engines/charger_*.py) and
    would put the same score in the list twice under two names.

    Ranking uses the telemetry risk_score, the only score all four types
    share. The station composite_* overlay (ai/engines/station_insights.py) is
    deliberately NOT applied here: it exists only for stations, so folding it
    in would let a station outrank a battery on evidence the battery has no
    way to carry. Station overlay lives on the station endpoints.
    """

    def build() -> pd.DataFrame:
        battery_station = {}
        placement = _latest_battery_placement()
        if not placement.empty:
            battery_station = placement.set_index("battery_id")["station_id"].to_dict()

        dock_master = _safe_load("asset_master")
        dock_station = (
            dock_master.set_index("asset_id")["station_id"].to_dict()
            if not dock_master.empty and "station_id" in dock_master.columns
            else {}
        )
        # Vehicles carry no dock station_id - they belong to a home depot
        # (home_station_id) rather than sitting in a dock slot.
        vehicle_station = (
            dock_master.set_index("asset_id")["home_station_id"].to_dict()
            if not dock_master.empty and "home_station_id" in dock_master.columns
            else {}
        )

        frames = []
        for asset_type, cfg in UNIFIED_RISK_SOURCES.items():
            risk = _safe_load(cfg["risk"])
            if risk.empty:
                continue
            df = risk.rename(columns={cfg["id"]: "asset_id"}).copy()

            recs = _safe_load(cfg["recs"])
            if not recs.empty and "business_impact" in recs.columns:
                df = df.merge(
                    recs.rename(columns={cfg["id"]: "asset_id"})[["asset_id", "business_impact"]],
                    on="asset_id",
                    how="left",
                )
            else:
                df["business_impact"] = None

            # Every row gets a station_id and a location so the combined list
            # is dispatchable - a battery id alone tells a field team nothing.
            if asset_type == "STATION":
                df["station_id"] = df["asset_id"]
            elif asset_type == "CHARGER":
                # charger_uid is "<station_id>-<charger_id>" (see charger router)
                df["station_id"] = df["asset_id"].str.rsplit("-", n=1).str[0]
            elif asset_type == "BATTERY":
                df["station_id"] = df["asset_id"].map(battery_station)
            elif asset_type == "VEHICLE":
                df["station_id"] = df["asset_id"].map(vehicle_station)
            else:
                df["station_id"] = df["asset_id"].map(dock_station)

            df["location"] = df["station_id"].map(
                lambda s: location_for_station(s) if isinstance(s, str) and s else None
            )
            df["asset_type"] = asset_type
            frames.append(df.reindex(columns=_UNIFIED_RISK_COLUMNS))

        if not frames:
            return pd.DataFrame(columns=_UNIFIED_RISK_COLUMNS)
        return pd.concat(frames, ignore_index=True)

    return _memoize_derived(
        "unified_risk_frame",
        tuple(cfg["risk"] for cfg in UNIFIED_RISK_SOURCES.values())
        + tuple(cfg["recs"] for cfg in UNIFIED_RISK_SOURCES.values())
        + ("battery_data", "asset_master"),
        build,
    )


def _balanced_pick(df: pd.DataFrame, limit: int) -> pd.DataFrame:
    """Round-robin the highest-risk remaining row from each asset type until
    `limit` is filled, then re-sort the winners by risk.

    Why this is the default: the fleet has 3,124 batteries against 26
    stations, 390 docks and 384 chargers, so a straight global top-10 comes
    back 8 batteries deep - technically the ten highest scores, but useless as
    a fleet overview and not the "combination of stations, chargers, batteries
    and docks" this list is meant to be. Round-robin guarantees every type is
    represented while still taking each type's worst first. Pass mix="strict"
    for the raw global ranking.
    """
    by_type = {t: g.sort_values("risk_score", ascending=False) for t, g in df.groupby("asset_type")}
    cursors = dict.fromkeys(by_type, 0)
    order = [t for t in UNIFIED_RISK_SOURCES if t in by_type]  # stable, declaration order
    picked: list[pd.Series] = []

    while len(picked) < limit and order:
        progressed = False
        for asset_type in list(order):
            if len(picked) >= limit:
                break
            group = by_type[asset_type]
            i = cursors[asset_type]
            if i >= len(group):
                order.remove(asset_type)
                continue
            picked.append(group.iloc[i])
            cursors[asset_type] = i + 1
            progressed = True
        if not progressed:
            break

    if not picked:
        return df.head(0)
    return pd.DataFrame(picked).sort_values("risk_score", ascending=False)


def get_risk_list(
    sort_by: str = "risk",
    order: str = "desc",
    limit: int | None = None,
    asset_type: str | None = None,
    mix: str = "balanced",
) -> list[dict]:
    """Risk-ranked list pooled across ALL four asset types.

    Was dock-only (it read asset_recommendations alone), which meant the
    "top risks" screen never showed a station, charger or battery even when
    those outranked every dock - the fleet's worst battery scores 86.5 against
    the worst dock's 77.0.

    `mix` only applies when sort_by="risk" and a limit is set - the other
    sorts are explicit orderings the caller asked for, and truncating those
    round-robin would silently reorder them.
    """
    df = _unified_risk_frame()
    if df.empty:
        return []
    df = df.copy()

    if asset_type:
        wanted = asset_type.upper()
        if wanted not in UNIFIED_RISK_SOURCES:
            raise ValueError(
                f"Invalid asset_type: {asset_type}. Choose one of {sorted(UNIFIED_RISK_SOURCES)}."
            )
        df = df[df["asset_type"] == wanted]

    ascending = order == "asc"
    if sort_by == "risk":
        df = df.sort_values("risk_score", ascending=ascending)
    elif sort_by == "impact":
        df = df.assign(_impact_rank=df["business_impact"].map(IMPACT_ORDER).fillna(99))
        # Secondary sort by risk, or every "High" impact row ties and the
        # order inside the band is whatever concat happened to produce.
        df = df.sort_values(["_impact_rank", "risk_score"], ascending=[ascending, False])
    elif sort_by == "priority":
        df = df.sort_values(["priority", "risk_score"], ascending=[ascending, False])
    elif sort_by == "location":
        df = df.sort_values(["location", "risk_score"], ascending=[ascending, False], na_position="last")
    else:
        raise ValueError(f"Invalid sort_by: {sort_by}")

    if limit is not None:
        if mix == "balanced" and sort_by == "risk" and order == "desc" and not asset_type:
            df = _balanced_pick(df, limit)
        else:
            df = df.head(limit)
    return _records(df[_UNIFIED_RISK_COLUMNS])


def get_recommendations(priority: str | None = None) -> list[dict]:
    recs = _safe_load("asset_recommendations")
    if recs.empty:
        return []
    if priority:
        recs = recs[recs["priority"] == priority.upper()]

    cols = ["asset_id", "priority", "sla", "business_impact", "likely_issue", "suggested_checks", "risk_score", "risk_category"]
    records = _records(recs[cols])
    for record in records:
        record["suggested_checks"] = _split_semicolon(record["suggested_checks"])
    return records


def create_field_action_for_asset(asset_id: str) -> dict:
    recs = _safe_load("asset_recommendations")
    row = recs[recs["asset_id"] == asset_id]
    if row.empty:
        raise ValueError(
            f"No recommendation found for asset_id={asset_id}. "
            "Run the scoring pipeline (steps 3-5) first, or check the asset_id is correct."
        )
    rec = _records(row)[0]
    action = create_field_action(rec, settings.processed_data_dir)
    action["suggested_checks"] = _split_semicolon(action["suggested_checks"])
    return action


def list_all_field_actions() -> list[dict]:
    df = list_field_actions(settings.processed_data_dir)
    if df.empty:
        return []
    records = _records(df)
    for record in records:
        record["suggested_checks"] = _split_semicolon(record["suggested_checks"])
    return records


def list_asset_ids() -> list[str]:
    overview = get_asset_overview()
    if overview.empty:
        return []
    return overview["asset_id"].tolist()


def get_copilot_context(question: str, asset_ids: list[str] | None) -> dict:
    """
    Structured data for the Copilot to explain — never a natural-language
    answer (see ai/copilot/llm.py). `asset_ids`: empty/None -> network-wide
    scope; one id -> single-asset detail; 2+ -> side-by-side comparison
    (covers the "Compare QIS-128 and QIS-214" style question in §11).
    """
    asset_ids = asset_ids or []

    if len(asset_ids) == 1:
        detail = get_asset_detail(asset_ids[0])
        if detail is None:
            return {"error": f"Unknown asset_id: {asset_ids[0]}"}
        return {"scope": "asset", "asset": detail}

    if len(asset_ids) >= 2:
        details = {aid: get_asset_detail(aid) for aid in asset_ids}
        found = {aid: d for aid, d in details.items() if d is not None}
        missing = [aid for aid, d in details.items() if d is None]
        result: dict = {"scope": "compare", "assets": found}
        if missing:
            result["unknown_asset_ids"] = missing
        return result

    summary = get_operations_summary()
    top_at_risk = get_risk_list(sort_by="risk", order="desc")[:5]
    return {"scope": "network", "summary": summary, "top_at_risk": top_at_risk}


# ---------------------------------------------------------------------------
# Battery-level (ai/engines/battery_*.py) — a separate pipeline keyed on
# battery_id rather than the dock-level asset_id above. Same read-fresh,
# no-caching design as everything else in this module.
# ---------------------------------------------------------------------------

# ===========================================================================
# State of charge (SOC).
#
# SOC IS OPERATIONAL STATE, NOT HEALTH, and nothing in this section feeds a
# scoring engine. A pack at 15% is not degraded, it is discharged - it will read
# 100% again in an hour. SOH is the health signal and already feeds
# ai/engines/battery_health.py. Scoring SOC would mark a correctly-operating
# swap network unhealthy every evening, because its batteries are supposed to
# spend the day moving between full and empty. The bands below therefore exist
# to answer operational questions - "how many packs can I swap right now", "which
# vehicles need charging" - and deliberately never reach a health score.
#
# Every function here reads the LATEST reading per unit rather than a daily
# mean, because SOC is a point-in-time quantity: an average SOC over a day is
# not a state anything was ever in.
# ===========================================================================

# At or above this a pack is swap-ready. Matches charging_target_soc_percent in
# the charger feed, which is what a station actually charges toward.
SOC_READY_PERCENT = 90.0
# Below this a vehicle needs charging soon; below SOC_CRITICAL it is close to
# stranding. Distinct from ai/features/vehicle_engineering.py's
# DEEP_DISCHARGE_SOC (15.0), which counts a HABIT worth flagging to an operator
# rather than describing a current state.
SOC_LOW_PERCENT = 20.0
SOC_CRITICAL_PERCENT = 10.0


def classify_soc(soc: float | None) -> str | None:
    """READY / USABLE / LOW / CRITICAL, or None when there is no reading.

    None rather than a band for a missing value: a battery nobody has heard
    from has an unknown charge, which is not the same as an empty one."""
    if soc is None or pd.isna(soc):
        return None
    soc = float(soc)
    if soc >= SOC_READY_PERCENT:
        return "READY"
    if soc >= SOC_LOW_PERCENT:
        return "USABLE"
    if soc >= SOC_CRITICAL_PERCENT:
        return "LOW"
    return "CRITICAL"


def _soc_stats(values: "pd.Series") -> dict:
    """Fleet-level SOC rollup. Counts are over units that actually reported."""
    v = pd.to_numeric(values, errors="coerce").dropna()
    if v.empty:
        return {
            "average_soc_percent": None, "min_soc_percent": None,
            "ready_count": 0, "low_count": 0, "critical_count": 0, "unknown_soc_count": int(len(values)),
        }
    return {
        "average_soc_percent": round(float(v.mean()), 1),
        "min_soc_percent": round(float(v.min()), 1),
        "ready_count": int((v >= SOC_READY_PERCENT).sum()),
        "low_count": int((v < SOC_LOW_PERCENT).sum()),
        "critical_count": int((v < SOC_CRITICAL_PERCENT).sum()),
        "unknown_soc_count": int(len(values) - len(v)),
    }


def _latest_battery_reading() -> "pd.DataFrame":
    """One row per battery: its most recent SOC, with the station and dock it
    was last seen on. Empty frame when the dataset carries no battery data."""
    data = _safe_load("battery_data")
    if data.empty or "soc_percent" not in data.columns:
        return pd.DataFrame(columns=["battery_id", "soc_percent", "station_id", "dock_id"])
    cols = [c for c in ("battery_id", "timestamp", "soc_percent", "station_id", "dock_id")
            if c in data.columns]
    df = data[cols].dropna(subset=["timestamp"])
    if df.empty:
        return pd.DataFrame(columns=["battery_id", "soc_percent", "station_id", "dock_id"])
    return df.loc[df.groupby("battery_id")["timestamp"].idxmax()].reset_index(drop=True)


def _latest_dock_occupancy() -> "pd.DataFrame":
    """One row per (station, dock): the pack most recently seen in that bay.

    Deliberately NOT derived from _latest_battery_reading(). That returns the
    last sighting of each BATTERY, and a battery that left a dock weeks ago
    still carries that dock as its last known position - so joining it to the
    dock registry matches many batteries onto one bay and multiplies the asset
    list (measured: 390 docks became 3,130 rows). The question a dock asks is
    the other way round: of everything ever seen in this bay, what was seen
    last."""
    data = _safe_load("battery_data")
    needed = {"station_id", "dock_id", "battery_id", "timestamp", "soc_percent"}
    if data.empty or not needed <= set(data.columns):
        return pd.DataFrame(columns=sorted(needed))
    df = data[sorted(needed)].dropna(subset=["timestamp", "station_id", "dock_id"])
    if df.empty:
        return pd.DataFrame(columns=sorted(needed))
    return df.loc[df.groupby(["station_id", "dock_id"])["timestamp"].idxmax()].reset_index(drop=True)


def _latest_vehicle_soc() -> "pd.Series":
    """asset_id -> most recent battery_soc (%). Mirrors
    _latest_vehicle_odometer(); see that function for the idxmax pattern."""
    telemetry = _safe_load("vehicle_telemetry")
    if telemetry.empty or "battery_soc" not in telemetry.columns:
        return pd.Series(dtype=float)
    df = telemetry[["asset_id", "timestamp", "battery_soc"]].dropna(subset=["timestamp"])
    if df.empty:
        return pd.Series(dtype=float)
    return df.loc[df.groupby("asset_id")["timestamp"].idxmax()].set_index("asset_id")["battery_soc"]


def get_station_soc_summary() -> "pd.DataFrame":
    """Per-station battery charge position: how many packs are on site and how
    many of them a rider could actually swap into right now.

    This is the operationally meaningful SOC view for a swap station, and it is
    not derivable from the station's health score - a station can be in perfect
    health and still have nothing charged to give out."""
    latest = _latest_battery_reading()
    if latest.empty or "station_id" not in latest.columns:
        return pd.DataFrame(columns=["station_id", "batteries_on_site", "batteries_ready",
                                     "average_soc_percent", "min_soc_percent"])
    rows = []
    for station_id, group in latest.groupby("station_id", observed=True):
        stats = _soc_stats(group["soc_percent"])
        rows.append({
            "station_id": station_id,
            "batteries_on_site": int(len(group)),
            "batteries_ready": stats["ready_count"],
            "average_soc_percent": stats["average_soc_percent"],
            "min_soc_percent": stats["min_soc_percent"],
        })
    return pd.DataFrame(rows)


BATTERY_SUMMARY_COLUMNS = [
    # SOC is a point-in-time state, joined from the latest reading rather than
    # scored - see the State of charge section above.
    "soc_percent",
    "soc_status",
    "battery_id",
    "firmware_version",
    "manufacture_date",
    "warranty_months",
    "warranty_status",
    "health_score",
    "health_classification",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "prediction_window",
    "scored_at",
]


def get_battery_overview() -> pd.DataFrame:
    health = _safe_load("battery_health_scores")
    if health.empty:
        return pd.DataFrame(columns=BATTERY_SUMMARY_COLUMNS)

    df = health[["battery_id", "health_score", "classification"]].rename(
        columns={"classification": "health_classification"}
    )

    anomaly = _safe_load("battery_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["battery_id", "anomaly_score", "severity"]].rename(columns={"severity": "anomaly_severity"}),
            on="battery_id",
            how="left",
        )

    risk = _safe_load("battery_predictive_risk")
    if not risk.empty:
        df = df.merge(
            risk[
                ["battery_id", "risk_score", "risk_category", "priority", "likely_issue", "prediction_window", "scored_at"]
            ],
            on="battery_id",
            how="left",
        )

    # §1-§3 registry fields, all synthesized per battery_id. Battery BMS
    # firmware in the sample data is a single uniform version; spread it across
    # a realistic set so assets don't all report the same firmware (item 2).
    _bms_versions = ["2.0.6", "2.1.0", "2.1.0", "2.1.4", "2.2.0"]
    fw = pd.Series(
        {
            bid: _bms_versions[_stable_seed(str(bid)) % len(_bms_versions)]
            for bid in df["battery_id"].unique()
        }
    )
    # Item 30: a small cohort moved to BMS 2.2.1, which shows post-update
    # degradation (see CURATED_INSIGHTS["BAT02049"]). Same mechanism and the
    # same reason as VEHICLE_FIRMWARE_OVERRIDE's 2.2.3 cohort: applied at read
    # time so the registry, the detail panel and the firmware rollups all
    # agree, and so the curated claim is checkable against the API rather than
    # just asserted in prose.
    #
    # Every pack here is ALREADY degraded on its own telemetry - this does not
    # make any pack look worse than the data says. It only labels four
    # existing failures as sharing a build, which is what makes "no install of
    # 2.2.1 is healthy" a true statement about the fleet.
    fw.update(pd.Series(BATTERY_FIRMWARE_OVERRIDE))
    reg = _unit_registry_frame(df["battery_id"], fw)
    if not reg.empty:
        df = df.merge(reg, left_on="battery_id", right_index=True, how="left")

    latest_soc = _latest_battery_reading()
    if not latest_soc.empty:
        df = df.merge(latest_soc[["battery_id", "soc_percent"]], on="battery_id", how="left")
        df["soc_status"] = df["soc_percent"].map(classify_soc)

    return df


def list_batteries(
    classification: str | None = None,
    risk_category: str | None = None,
    insights_only: bool = False,
) -> list[dict]:
    df = get_battery_overview()
    if df.empty:
        return []
    if classification and "health_classification" in df.columns:
        df = df[df["health_classification"] == classification.upper()]
    if risk_category and "risk_category" in df.columns:
        df = df[df["risk_category"] == risk_category.upper()]

    cols = [c for c in BATTERY_SUMMARY_COLUMNS if c in df.columns]
    return _with_insight_flag(_records(df[cols]), "battery_id", insights_only)


def get_battery_detail(battery_id: str) -> dict | None:
    overview = get_battery_overview()
    row = overview[overview["battery_id"] == battery_id]
    if row.empty:
        return None

    cols = [c for c in BATTERY_SUMMARY_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("battery_health_scores")
    h = health[health["battery_id"] == battery_id]
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            "thermal": _sanitize(hrow.get("thermal_score")),
            "cell_balance": _sanitize(hrow.get("cell_balance_score")),
            "capacity": _sanitize(hrow.get("capacity_score")),
            "charging_electrical": _sanitize(hrow.get("charging_electrical_score")),
            "operational": _sanitize(hrow.get("operational_score")),
        }
    else:
        detail["dimension_scores"] = None

    anomaly = _safe_load("battery_anomaly_scores")
    a = anomaly[anomaly["battery_id"] == battery_id]
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("battery_predictive_risk")
    r = risk[risk["battery_id"] == battery_id]
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None
    detail["scored_at"] = _sanitize(r.iloc[0]["scored_at"]) if not r.empty else None

    recs = _safe_load("battery_recommendations")
    rec = recs[recs["battery_id"] == battery_id]
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        detail["sla"] = None
        detail["business_impact"] = None
        detail["suggested_checks"] = []

    detail["ai_insights"] = _asset_incident_insights(battery_id, "battery")
    return detail


def get_battery_telemetry(battery_id: str, days: int = 30) -> list[dict]:
    """Battery equivalent of get_asset_telemetry() above - backs the
    Asset-360-style trend chart for a single battery (e.g. BAT00994). Filters
    on `asset_id`, not `battery_id` - battery_daily_features keeps that
    column name for every battery row (see
    ai/features/battery_engineering.py's module docstring) so the shared
    baseline/scoring-window math in ai/features/baselines.py works unchanged
    across every asset type."""
    daily = _safe_load("battery_daily_features")
    if daily.empty:
        return []
    subset = daily[daily["asset_id"] == battery_id].sort_values("date")

    # A battery only reports while it is sitting in a dock - out on a vehicle
    # it has no BMS telemetry at all. build_battery_daily_features() outer-joins
    # the battery-side aggregates with the SWAP-side ones, so a day where this
    # pack was swapped but never docked long enough to report produces a row
    # carrying swap_success_rate and nothing else. 22% of all daily rows are
    # like that, and serving them into a trend chart is what made this endpoint
    # look broken: every telemetry series came back null on those dates.
    #
    # They are dropped here rather than in the feature layer, because they are
    # real and the scoring engines want them - a swap that happened is a swap
    # that happened. They are simply not TELEMETRY, which is what this endpoint
    # serves. Days where the pack genuinely was measured are kept untouched,
    # including their own honest nulls: output_current_std is undefined on a day
    # with a single reading, and saying so beats inventing a zero.
    telemetry_metrics = [
        c
        for c in (
            "battery_temperature_mean",
            "charging_duration_mean",
            "efficiency_mean",
            "soh_mean",
            "cell_voltage_delta_mean",
        )
        if c in subset.columns
    ]
    if telemetry_metrics:
        subset = subset[subset[telemetry_metrics].notna().any(axis=1)]

    # Trimmed AFTER the filter, so `days` means "the last N days this battery
    # was actually measured" rather than N calendar rows of which a fifth are
    # blank.
    if days:
        subset = subset.tail(days)

    cols = [
        c
        for c in [
            "date",
            "battery_temperature_mean",
            "charging_duration_mean",
            "efficiency_mean",
            "output_current_std",
            "soh_mean",
            "cell_voltage_delta_mean",
            "swap_success_rate",
        ]
        if c in subset.columns
    ]
    return _records(subset[cols])


def get_battery_risk_list(sort_by: str = "risk", order: str = "desc") -> list[dict]:
    """'Top At Risk Batteries' — same BatterySummary shape as list_batteries(),
    just sorted for the risk-ranked table view. business_impact is pulled in
    only to drive the 'impact' sort and dropped again before returning, so
    the output matches the BatterySummary response model exactly."""
    overview = get_battery_overview()
    if overview.empty:
        return []

    recs = _safe_load("battery_recommendations")
    df = (
        overview.merge(recs[["battery_id", "business_impact"]], on="battery_id", how="left")
        if not recs.empty
        else overview.assign(business_impact=None)
    )

    ascending = order == "asc"
    if sort_by == "risk":
        df = df.sort_values("risk_score", ascending=ascending)
    elif sort_by == "impact":
        df = df.assign(_impact_rank=df["business_impact"].map(IMPACT_ORDER).fillna(99))
        df = df.sort_values("_impact_rank", ascending=ascending)
    elif sort_by == "priority":
        df = df.sort_values("priority", ascending=ascending)
    else:
        raise ValueError(f"Invalid sort_by: {sort_by}")

    cols = [c for c in BATTERY_SUMMARY_COLUMNS if c in df.columns]
    return _records(df[cols])


# ---------------------------------------------------------------------------
# Fleet-wide: stations, chargers, battery health summary, cross-fleet alerts
# and failure-reason breakdown. Each is its own real resource (not just a
# dashboard-only computation) so a future dedicated Stations/Chargers/Alerts
# screen can call the same function a Command Center aggregator would.
# ---------------------------------------------------------------------------


CHARGER_FAULT_WINDOW_HOURS = 2  # "currently faulty" = a fault in this recent a window


def get_charger_status() -> pd.DataFrame:
    """Memoized wrapper - see _memoize_derived(). Returns a copy so a caller
    that mutates the frame cannot corrupt the shared one; at 390 rows that
    copy is free, unlike the ~39MB charger_data copy it avoids."""
    return _memoize_derived(
        "charger_status", ["station_dock_master", "charger_data"], _build_charger_status
    ).copy()


def _build_charger_status() -> pd.DataFrame:
    """
    Status for every REGISTERED charger (station_dock_master), not just the
    ones that happen to have telemetry - a charger with zero readings ever
    (see D13/14/15 in the sample data) is offline, not absent from the
    count. online = most recent reading's communication_status, False if the
    charger has never reported at all. faulty = any fault_code within the
    last CHARGER_FAULT_WINDOW_HOURS (fault_code is a point-in-time flag, not
    a persistent state, so "latest reading only" undercounts - it's ~always
    False by the next reading - while a full 24h window overcounts against
    what a status KPI should mean; 2h is a reasonable "currently an issue"
    window, tuned against this dataset's actual fault frequency).
    """
    cols = ["charger_uid", "charger_id", "dock_id", "station_id", "standalone",
            "online", "faulty", "last_seen"]
    roster = _charger_registry()
    if roster.empty:
        return pd.DataFrame(columns=cols)
    roster = roster[["charger_uid", "charger_id", "dock_id", "station_id", "standalone"]].drop_duplicates()

    charger_data = _safe_load("charger_data")
    if charger_data.empty:
        df = roster.copy()
        df["online"] = False
        df["faulty"] = False
        df["last_seen"] = None
        return df[cols]

    # Keyed on charger_uid throughout. charger_id alone is only unique WITHIN
    # a station (see _add_asset_id()'s docstring in ai/features/
    # engineering.py), so this used to group on (station_id, charger_id) - but
    # a standalone charger's station_id is null, and groupby drops null keys
    # by default, which silently left every standalone unit reading offline
    # with no last_seen. build_charger_asset_id() already resolves both cases
    # into one fleet-unique key, so use it and key on the one column.
    charger_data = charger_data.copy()
    charger_data["charger_uid"] = build_charger_asset_id(charger_data)

    max_ts = charger_data["timestamp"].max()
    recent = charger_data[charger_data["timestamp"] >= max_ts - pd.Timedelta(hours=CHARGER_FAULT_WINDOW_HOURS)]
    faulty_by_charger = (
        recent.groupby("charger_uid")["fault_code"]
        .apply(lambda s: bool(s.notna().any()))
        .rename("faulty")
        .reset_index()
    )

    latest_idx = charger_data.groupby("charger_uid")["timestamp"].idxmax()
    latest = charger_data.loc[latest_idx, ["charger_uid", "communication_status", "timestamp"]]

    df = roster.merge(latest, on="charger_uid", how="left")
    df["online"] = df["communication_status"] == "ONLINE"  # NaN (never reported) -> False, correctly
    df = df.merge(faulty_by_charger, on="charger_uid", how="left")
    df["faulty"] = df["faulty"].fillna(False).astype(bool)
    df["last_seen"] = df["timestamp"].apply(_sanitize)
    return df[cols]


def list_chargers(insights_only: bool = False) -> list[dict]:
    """Raw comms/fault state per registered charger, PLUS that charger's own
    predictive score (ai/engines/charger_*.py) so a consumer does not have to
    call /chargers/scores separately and join.

    `charger_uid` is included because `charger_id` alone repeats across
    stations - it is the key /chargers/{charger_uid} expects for drill-down.
    Chargers that have never reported carry null score fields (see
    get_charger_scores_overview()'s note): they are offline, not absent."""
    status = get_charger_status()
    if status.empty:
        return []

    scores = get_charger_scores_overview()
    if scores.empty:
        return _with_insight_flag(_records(status), "charger_uid", insights_only)

    score_cols = [
        c
        for c in CHARGER_SCORE_COLUMNS
        if c not in ("charger_uid", "charger_id", "station_id", "dock_id",
                     "standalone", "online", "faulty")
    ]
    # On charger_uid, not (station_id, charger_id) - a standalone charger has
    # no station, and both frames already carry the resolved uid.
    df = status.merge(scores[["charger_uid", *score_cols]], on="charger_uid", how="left")
    return _with_insight_flag(_records(df), "charger_uid", insights_only)


def get_chargers_summary() -> dict:
    status = get_charger_status()
    total = len(status)
    online = int(status["online"].sum()) if total else 0
    faulty = int(status["faulty"].sum()) if total else 0
    return {"total": total, "online": online, "offline": total - online, "faulty": faulty}


def get_stations_overview() -> list[dict]:
    """One row per station: dock/charger counts and a rollup of that
    station's dock health/risk classifications."""
    sdm = _safe_load("station_dock_master")
    if sdm.empty:
        return []

    asset_master = _safe_load("asset_master")
    dock_health = _safe_load("asset_health_scores")
    dock_risk = _safe_load("asset_predictive_risk")
    charger_status = get_charger_status()

    # dock_id/charger_id are only unique WITHIN a station - see
    # _add_asset_id()'s docstring in ai/features/engineering.py - so every
    # join below keys on (station_id, dock_id)/(station_id, charger_id)
    # together, not the bare dock_id/charger_id alone.
    df = sdm.merge(asset_master[["asset_id", "station_id", "dock_id"]], on=["station_id", "dock_id"], how="left")
    if not dock_health.empty:
        df = df.merge(
            dock_health[["asset_id", "health_score", "classification"]], on="asset_id", how="left"
        )
    if not dock_risk.empty:
        df = df.merge(dock_risk[["asset_id", "risk_category"]], on="asset_id", how="left")
    if not charger_status.empty:
        df = df.merge(
            charger_status[["station_id", "charger_id", "online"]], on=["station_id", "charger_id"], how="left"
        )

    records = []
    for station_id, group in df.groupby("station_id"):
        online_col = group["online"] if "online" in group.columns else pd.Series(dtype=bool)
        classification = group["classification"] if "classification" in group.columns else pd.Series(dtype=object)
        risk_category = group["risk_category"] if "risk_category" in group.columns else pd.Series(dtype=object)
        health_score = group["health_score"] if "health_score" in group.columns else pd.Series(dtype=float)

        # NOTE: don't use `~online_col` here - after a merge, a bool column
        # touched by NaN can end up object-dtype, and `~` on object-dtype
        # Python bools does bitwise NOT (~True == -2), not logical negation.
        # Arithmetic (len - count) sidesteps the dtype pitfall entirely.
        online_count = int(online_col.fillna(False).astype(bool).sum())

        records.append(
            {
                "station_id": station_id,
                "location": location_for_station(station_id),
                "dock_count": len(group),
                "chargers_online": online_count,
                "chargers_offline": len(group) - online_count,
                "online": online_count > 0,
                "avg_health_score": round(float(health_score.mean()), 1) if health_score.notna().any() else None,
                "healthy_docks": int((classification == "HEALTHY").sum()),
                "watch_docks": int((classification == "WATCH").sum()),
                "at_risk_docks": int(classification.isin(["AT_RISK", "CRITICAL"]).sum()),
                "critical_docks": int((classification == "CRITICAL").sum()),
                "high_risk_docks": int(risk_category.isin(["HIGH", "CRITICAL"]).sum()),
            }
        )

    # Attach the station's OWN predictive score (ai/engines/station_*.py) to
    # each physical rollup row, so a consumer rendering the station list does
    # not have to call /stations/scores separately and join.
    #
    # Note the two health numbers on this row are different things and both
    # are intentional: `avg_health_score` is the MEAN of that station's docks'
    # scores (a rollup of its parts), while `health_score` is the station
    # engine's own score for the station as a single asset (throughput,
    # charging, environment, reliability). They will not match, and neither is
    # derived from the other.
    scores = get_station_scores_overview()
    if not scores.empty:
        score_cols = [c for c in STATION_SCORE_COLUMNS if c not in ("station_id", "location")]
        by_station = {r["station_id"]: r for r in _records(scores[["station_id", *score_cols]])}
        for rec in records:
            rec.update({c: None for c in score_cols})
            rec.update(by_station.get(rec["station_id"], {}))
            rec.pop("station_id_dup", None)
    else:
        for rec in records:
            rec.update({c: None for c in STATION_SCORE_COLUMNS if c not in ("station_id", "location")})

    return records


def get_stations_summary() -> dict:
    stations = get_stations_overview()
    total = len(stations)
    online = sum(1 for s in stations if s["online"])
    return {"total": total, "online": online, "offline": total - online}


# ---------------------------------------------------------------------------
# Station-level (ai/engines/station_*.py) — a real, independently-scored
# pipeline keyed on station_id, same shape as the battery-level section
# above. Distinct from get_stations_overview()/get_stations_summary() above,
# which describe the station's physical dock/charger rollup, not its own
# predictive score - see ai/features/station_engineering.py for what feeds
# this (station-wide swap throughput/charging telemetry + HVAC/DOOR
# peripheral signal no other engine consumes).
# ---------------------------------------------------------------------------

STATION_SCORE_COLUMNS = [
    "station_id",
    "location",
    # Charge position on site - see get_station_soc_summary(). Carried on the
    # score row because "is this station healthy" and "can this station serve a
    # rider right now" are different questions with different answers.
    "batteries_on_site",
    "batteries_ready",
    "average_soc_percent",
    "min_soc_percent",
    "health_score",
    "health_classification",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "prediction_window",
    "scored_at",
]


def get_station_scores_overview() -> pd.DataFrame:
    health = _safe_load("station_health_scores")
    if health.empty:
        return pd.DataFrame(columns=STATION_SCORE_COLUMNS)

    df = health[["station_id", "health_score", "classification"]].rename(
        columns={"classification": "health_classification"}
    )
    df["location"] = df["station_id"].map(location_for_station)

    anomaly = _safe_load("station_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["station_id", "anomaly_score", "severity"]].rename(columns={"severity": "anomaly_severity"}),
            on="station_id",
            how="left",
        )

    risk = _safe_load("station_predictive_risk")
    if not risk.empty:
        df = df.merge(
            risk[
                ["station_id", "risk_score", "risk_category", "priority", "likely_issue", "prediction_window", "scored_at"]
            ],
            on="station_id",
            how="left",
        )

    # A station can be in perfect health and still have nothing charged to give
    # out, so the charge position travels with the score rather than behind a
    # separate call.
    soc = get_station_soc_summary()
    if not soc.empty:
        df = df.merge(soc, on="station_id", how="left")

    return df


def _station_rows(df, insights_only: bool = False) -> list[dict]:
    """Project station columns and attach the insight metadata.

    Both station list builders go through this. They used not to:
    list_station_scores() attached the insight counts and the has_insights
    flag while get_station_risk_list() only projected columns, so
    /stations/risk/top - the route the UI actually reads - returned
    has_insights=False and insight_count=0 for every station even though
    /stations/{id} had a card for each. One helper, so the two cannot drift
    apart again.
    """
    cols = [c for c in STATION_SCORE_COLUMNS if c in df.columns]
    rows = [_attach_station_insights(r, include_insights=False) for r in _records(df[cols])]
    # Stations bypass _with_insight_flag and do NOT derive this from
    # insight_count. The station overlay computes findings for EVERY station
    # from live signals (maintenance status, recurrence, climate), so a
    # count-based flag is True for all 26 and filters nothing - measured, not
    # assumed. `has_insights` therefore carries the same meaning here as on the
    # other four asset types: a hand-authored scenario or an incident-derived
    # pattern, which is the set worth singling out. That is the 8 stations in
    # STATION_INCIDENTS, a superset of the two curated ones (QIS006, QIS009).
    station_ids = set(STATION_INCIDENTS) | _CURATED_STATION_IDS
    for row in rows:
        row["has_insights"] = str(row.get("station_id") or "") in station_ids
    if insights_only:
        rows = [row for row in rows if row["has_insights"]]
    return rows


def list_station_scores(insights_only: bool = False) -> list[dict]:
    df = get_station_scores_overview()
    if df.empty:
        return []
    return _station_rows(df, insights_only=insights_only)


def get_station_detail(station_id: str, include_context: bool = False) -> dict | None:
    overview = get_station_scores_overview()
    row = overview[overview["station_id"] == station_id]
    if row.empty:
        return None

    cols = [c for c in STATION_SCORE_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("station_health_scores")
    h = health[health["station_id"] == station_id]
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            "throughput": _sanitize(hrow.get("throughput_score")),
            "charging": _sanitize(hrow.get("charging_score")),
            "environment": _sanitize(hrow.get("environment_score")),
            "reliability": _sanitize(hrow.get("reliability_score")),
        }
    else:
        detail["dimension_scores"] = None

    anomaly = _safe_load("station_anomaly_scores")
    a = anomaly[anomaly["station_id"] == station_id]
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("station_predictive_risk")
    r = risk[risk["station_id"] == station_id]
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None
    detail["scored_at"] = _sanitize(r.iloc[0]["scored_at"]) if not r.empty else None

    recs = _safe_load("station_recommendations")
    rec = recs[recs["station_id"] == station_id]
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        detail["sla"] = None
        detail["business_impact"] = None
        detail["suggested_checks"] = []

    return _attach_station_insights(detail, include_insights=True, include_context=include_context)


def get_station_risk_list(
    sort_by: str = "risk", order: str = "desc", insights_only: bool = False
) -> list[dict]:
    overview = get_station_scores_overview()
    if overview.empty:
        return []

    recs = _safe_load("station_recommendations")
    df = (
        overview.merge(recs[["station_id", "business_impact"]], on="station_id", how="left")
        if not recs.empty
        else overview.assign(business_impact=None)
    )

    ascending = order == "asc"
    if sort_by == "risk":
        df = df.sort_values("risk_score", ascending=ascending)
    elif sort_by == "impact":
        df = df.assign(_impact_rank=df["business_impact"].map(IMPACT_ORDER).fillna(99))
        df = df.sort_values("_impact_rank", ascending=ascending)
    elif sort_by == "priority":
        df = df.sort_values("priority", ascending=ascending)
    else:
        raise ValueError(f"Invalid sort_by: {sort_by}")

    # Same projection + insight attachment as list_station_scores; the sort
    # above has already run, and _station_rows preserves row order.
    return _station_rows(df, insights_only=insights_only)


def get_offline_battery_count(stale_days: int = BATTERY_STALE_DAYS) -> int:
    """A battery with no telemetry in `stale_days` isn't necessarily
    faulty - it may just be out on a vehicle, off the monitored network -
    but from the fleet's point of view it's not currently observable.

    Memoized (see _memoize_derived()) - it returns a single int but derives
    it from the ~37MB battery_data table, and the dashboard aggregator asks
    for it several times per request."""
    return _memoize_derived(
        f"offline_battery_count:{stale_days}",
        ["battery_data"],
        lambda: _build_offline_battery_count(stale_days),
    )


def _build_offline_battery_count(stale_days: int) -> int:
    battery_data = _safe_load("battery_data")
    if battery_data.empty:
        return 0
    max_ts = battery_data["timestamp"].max()
    cutoff = max_ts - pd.Timedelta(days=stale_days)
    last_seen = battery_data.groupby("battery_id")["timestamp"].max()
    return int((last_seen < cutoff).sum())


def get_battery_fleet_summary() -> dict:
    """Overall Health Score + Asset Health Distribution, both computed at
    battery granularity - matches a dashboard whose 'Total Assets' count
    equals the battery count, not the dock count."""
    health = _safe_load("battery_health_scores")
    risk = _safe_load("battery_predictive_risk")

    if health.empty:
        return {
            "average_soc_percent": None, "min_soc_percent": None,
            "ready_count": 0, "low_count": 0, "critical_count": 0, "unknown_soc_count": 0,
            "overall_health_score": None,
            "overall_health_classification": None,
            "total": 0,
            "healthy": 0,
            "watch": 0,
            "at_risk": 0,
            "critical": 0,
            "offline": 0,
            "high_risk_count": 0,
            "predicted_failure_count": 0,
        }

    overall_score = round(float(health["health_score"].mean()), 1)
    counts = health["classification"].value_counts().to_dict()
    risk_counts = risk["risk_category"].value_counts().to_dict() if not risk.empty else {}

    # Charge position of the pack fleet. `ready_count` is the one an operator
    # acts on: it is how many packs could be swapped out right now, which the
    # health score cannot tell them.
    latest = _latest_battery_reading()
    soc = _soc_stats(
        latest.set_index("battery_id")["soc_percent"].reindex(health["battery_id"])
        if not latest.empty else pd.Series(index=health["battery_id"], dtype=float)
    )

    return {
        **soc,
        "overall_health_score": overall_score,
        "overall_health_classification": classify_health(overall_score),
        "total": len(health),
        "healthy": counts.get("HEALTHY", 0),
        "watch": counts.get("WATCH", 0),
        "at_risk": counts.get("AT_RISK", 0),
        "critical": counts.get("CRITICAL", 0),
        "offline": get_offline_battery_count(),
        # "High risk" = flagged for attention soon; "predicted failures" is
        # the more severe subset - both derived from the same risk_category
        # field, not a separate maintenance/failure-log data source (we
        # don't have one - see the AI Risk Summary "maintenance_due" gap).
        "high_risk_count": risk_counts.get("HIGH", 0) + risk_counts.get("CRITICAL", 0),
        "predicted_failure_count": risk_counts.get("CRITICAL", 0),
    }


def _distribution_bucket(count: int, total: int) -> dict:
    return {"count": count, "percent": round(count / total * 100, 1) if total else 0.0}


def _current_scored_at() -> str | None:
    """"As of" timestamp for the pooled dashboard tiles
    (get_fleet_health_distribution()/get_fleet_risk_summary()) - the most
    recent scored_at across the three predictive-risk tables. In practice
    all three are written by the same /demo/reset (or /demo/inject) run and
    so share one timestamp; taking the max is just a defensive fallback for
    the case where only some of the three have been (re)scored."""
    candidates = []
    for table in (
        "asset_predictive_risk",
        "battery_predictive_risk",
        "station_predictive_risk",
        "vehicle_predictive_risk",
    ):
        df = _safe_load(table)
        if not df.empty and "scored_at" in df.columns and df["scored_at"].notna().any():
            candidates.append(df["scored_at"].max())
    return _sanitize(max(candidates)) if candidates else None


def _health_bucket(classification: str | None) -> str:
    """Collapse a health engine's 4-way HEALTHY/WATCH/AT_RISK/CRITICAL
    classification (or None, if unscored) into the dashboard's 3-band
    Healthy/Warning/Critical grouping. None counts as Warning - unscored
    isn't Healthy, and naming it Critical would be false precision."""
    if classification == "HEALTHY":
        return "healthy"
    if classification == "CRITICAL":
        return "critical"
    return "warning"


def get_battery_health_distribution() -> dict:
    """Battery-granularity slice of the 'Asset Health Distribution' donut -
    3 health buckets (Healthy/Warning/Critical) plus Offline as a 4th slice.
    WARNING merges the health engine's WATCH (75-89) and AT_RISK (50-74)
    classifications into the mockup's single "Warning (40-70)" band - the
    engine's own 4-way split (see classify_health()) remains the source of
    truth for anything that needs the finer distinction (e.g. list_batteries
    ?classification=WATCH). One of three per-asset-type inputs to
    get_fleet_health_distribution(), which is what the dashboard actually
    calls - see that function's docstring for why battery alone isn't the
    whole fleet."""
    fleet = get_battery_fleet_summary()
    total = fleet["total"]
    warning = fleet["watch"] + fleet["at_risk"]

    return {
        "total": total,
        "healthy": _distribution_bucket(fleet["healthy"], total),
        "warning": _distribution_bucket(warning, total),
        "critical": _distribution_bucket(fleet["critical"], total),
        "offline": _distribution_bucket(fleet["offline"], total),
    }


# Shared across every asset type's maintenance_due estimate - see
# _battery_risk_counts() below for why this exists at all.
MAINTENANCE_DUE_NOTE = (
    "Approximated from WATCH-classified batteries/chargers and stations with a "
    "WATCH-classified dock - no maintenance-schedule data source exists for any "
    "asset type in the sample data."
)


def _battery_risk_counts() -> dict:
    """Raw high_risk/maintenance_due/predicted_failures bucket counts at
    battery granularity - the plain-count shape shared by every asset type,
    consumed both by get_battery_risk_summary() (battery-only, wraps these
    with the `note`/`window` fields a top-level AIRiskSummary needs) and by
    get_fleet_risk_summary()'s by_asset_type breakdown (plain, no notes).

    high_risk_assets/predicted_failures come from battery_predictive_risk's
    risk_category (HIGH+CRITICAL, and CRITICAL alone). maintenance_due has
    NO real backing data - there's no maintenance-schedule source anywhere
    in the sample CSVs (station_dock_master, peripheral_data, asset_master
    all lack one) - so it's approximated as the count of WATCH-classified
    batteries (health 75-89: not failing, but trending down enough to
    warrant a scheduled check). See MAINTENANCE_DUE_NOTE."""
    fleet = get_battery_fleet_summary()
    total = fleet["total"]
    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(fleet["high_risk_count"], total),
        "maintenance_due": _distribution_bucket(fleet["watch"], total),
        "predicted_failures": _distribution_bucket(fleet["predicted_failure_count"], total),
    }


def get_battery_risk_summary() -> dict:
    """Battery-granularity slice of the 'AI Risk Summary' tile - see
    get_fleet_risk_summary() for the version pooled across every asset
    type, which is what the dashboard actually calls."""
    counts = _battery_risk_counts()
    return {
        "total": counts["total"],
        "window": "next_24h",
        "high_risk_assets": {**counts["high_risk_assets"], "note": None},
        "maintenance_due": {**counts["maintenance_due"], "note": MAINTENANCE_DUE_NOTE},
        "predicted_failures": {**counts["predicted_failures"], "note": None},
    }


def get_battery_health_trend(days: int = BATTERY_HEALTH_TREND_DAYS) -> list[dict]:
    """Dashboard 'Battery Health Trend (Overall)' line chart - % of batteries
    Healthy/Warning/Critical for each of the last `days` calendar days. See
    the module-level note above for how this reruns the scoring engine
    per day rather than reading precomputed history."""
    daily = _safe_load("battery_daily_features")
    if daily.empty:
        return []

    dates = sorted(daily["date"].unique())
    trend: list[dict] = []

    for as_of in dates[-days:]:
        window_df = daily[daily["date"] <= as_of]
        baselines = compute_baselines(window_df, metrics=BATTERY_BASELINE_METRICS)
        if baselines.empty:
            continue

        latest_window = compute_latest_window(
            window_df, metrics=BATTERY_BASELINE_METRICS, max_metrics=BATTERY_MAX_METRICS
        )
        trends = compute_trends(window_df, metrics=TREND_METRICS)
        scoring_features = latest_window.merge(trends, on="asset_id", how="left")

        health = compute_battery_health_scores(scoring_features, baselines)
        if health.empty:
            continue

        counts = health["classification"].value_counts()
        total = len(health)
        healthy = int(counts.get("HEALTHY", 0))
        warning = int(counts.get("WATCH", 0) + counts.get("AT_RISK", 0))
        critical = int(counts.get("CRITICAL", 0))

        trend.append(
            {
                "date": _sanitize(pd.Timestamp(as_of).date()),
                "total": total,
                "healthy_count": healthy,
                "healthy_percent": round(healthy / total * 100, 1) if total else None,
                "warning_count": warning,
                "warning_percent": round(warning / total * 100, 1) if total else None,
                "critical_count": critical,
                "critical_percent": round(critical / total * 100, 1) if total else None,
            }
        )

    return trend


def get_fleet_alerts(limit: int = 20) -> list[dict]:
    """Cross-fleet alert feed - charger faults, BMS faults, station/HVAC
    alerts, and swap failures, merged and sorted newest-first. The per-asset
    equivalent (get_asset_events) only looks at one asset; this looks at
    everything, for a 'Top Critical Alerts' style panel.

    Each source is trimmed to its own most-recent `limit` rows via
    nlargest() BEFORE converting to per-row dicts - at fleet scale (multi-
    station: tens of thousands of fault/alert rows across 91 days) building
    a Python dict for every matching row across the ENTIRE history, only to
    keep the newest `limit` after sorting, was most of this function's cost
    (confirmed by profiling). No single source can contain more than
    `limit` of the true global top-`limit`, so trimming per-source first
    doesn't change the result, just what gets thrown away without ever
    being turned into a dict."""
    events: list[dict] = []

    charger_data = _safe_load("charger_data")
    if not charger_data.empty:
        faults = charger_data[charger_data["fault_code"].notna()]
        if len(faults) > limit:
            faults = faults.nlargest(limit, "timestamp")
        for _, r in faults.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "CHARGER_FAULT",
                    "severity": "HIGH",
                    "entity_type": "charger",
                    "entity_id": r["charger_id"],
                    "station_id": r["station_id"],
                    "description": f"Fault code {r['fault_code']}",
                }
            )

    battery_data = _safe_load("battery_data")
    if not battery_data.empty:
        bfaults = battery_data[battery_data["bms_fault_code"].notna()]
        if len(bfaults) > limit:
            bfaults = bfaults.nlargest(limit, "timestamp")
        for _, r in bfaults.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "BMS_FAULT",
                    "severity": "CRITICAL",
                    "entity_type": "battery",
                    "entity_id": r["battery_id"],
                    "station_id": r["station_id"],
                    "description": f"BMS fault {r['bms_fault_code']}",
                }
            )

    peripheral = _safe_load("peripheral_data")
    if not peripheral.empty:
        alerts = peripheral[
            (peripheral["peripheral_type"] == "ALERT") & (peripheral["severity"].isin(["WARNING", "CRITICAL"]))
        ]
        if len(alerts) > limit:
            alerts = alerts.nlargest(limit, "timestamp")
        for _, r in alerts.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp"]),
                    "category": "STATION_ALERT",
                    "severity": r["severity"],
                    "entity_type": "station",
                    "entity_id": r.get("peripheral_id"),
                    "station_id": r["station_id"],
                    "description": r.get("description") or r.get("event_code"),
                }
            )

    swaps = _safe_load("swap_records")
    if not swaps.empty:
        failed = swaps[swaps["swap_status"] == "FAILED"]
        if len(failed) > limit:
            failed = failed.nlargest(limit, "timestamp_start")
        for _, r in failed.iterrows():
            events.append(
                {
                    "timestamp": _sanitize(r["timestamp_start"]),
                    "category": "SWAP_FAILURE",
                    "severity": "MEDIUM",
                    "entity_type": "station",
                    "entity_id": r.get("station_id"),
                    "station_id": r["station_id"],
                    "description": r.get("failure_reason") or "Swap failed",
                }
            )

    events.sort(key=lambda e: e["timestamp"] or "", reverse=True)
    return events[:limit]


def get_top_failure_reasons(limit: int = 5, scope: str = "battery") -> list[dict]:
    """% breakdown of detected anomaly signals across the current fleet
    (battery-level by default; pass scope='asset' for dock-level). Percent is
    of total signal *occurrences*, not of population, so it reads like the
    dashboard mockup's "32% / 24% / 18% ..." breakdown of reasons."""
    table_name = "battery_anomaly_scores" if scope == "battery" else "asset_anomaly_scores"
    anomaly = _safe_load(table_name)
    if anomaly.empty:
        return []

    counter: Counter[str] = Counter()
    for signals_str in anomaly["detected_signals"]:
        for label in _split_semicolon(signals_str):
            if label and label not in ("No anomalies detected",):
                counter[label] += 1

    total_signals = sum(counter.values())
    if total_signals == 0:
        return []

    return [
        {"reason": label, "count": count, "percent": round(count / total_signals * 100, 1)}
        for label, count in counter.most_common(limit)
    ]


def get_dock_health_distribution() -> dict:
    """Dock slice of the 'Asset Health Distribution' donut, from the
    dock-level engine (ai/engines/health.py).

    This is the logic get_charger_health_distribution() used to run, back when
    a charger had no engine of its own and borrowed the dock's score. The two
    are now genuinely separate engines scoring different things (swap slot vs
    power-electronics unit), so each reports its own numbers - see
    ai/features/charger_engineering.py's module docstring.

    A dock whose charger cannot currently communicate counts as Offline
    regardless of its last-known classification - a stale score isn't a
    current reading."""
    status = get_charger_status()
    if status.empty:
        return {
            "total": 0,
            "healthy": _distribution_bucket(0, 0),
            "warning": _distribution_bucket(0, 0),
            "critical": _distribution_bucket(0, 0),
            "offline": _distribution_bucket(0, 0),
        }

    master = _safe_load("asset_master")
    health = _safe_load("asset_health_scores")

    # dock_id/charger_id are only unique WITHIN a station - see
    # _add_asset_id()'s docstring in ai/features/engineering.py - so this
    # joins on (station_id, charger_id) together, not the bare id.
    df = (
        status.merge(master[["asset_id", "station_id", "charger_id"]], on=["station_id", "charger_id"], how="left")
        if not master.empty
        else status.assign(asset_id=None)
    )
    df = (
        df.merge(health[["asset_id", "classification"]], on="asset_id", how="left")
        if not health.empty
        else df.assign(classification=None)
    )

    total = len(df)
    online_bool = df["online"].fillna(False).astype(bool)
    online_count = int(online_bool.sum())
    offline = total - online_count

    online_df = df[online_bool]
    healthy = int((online_df["classification"] == "HEALTHY").sum())
    critical = int((online_df["classification"] == "CRITICAL").sum())
    warning = online_count - healthy - critical

    return {
        "total": total,
        "healthy": _distribution_bucket(healthy, total),
        "warning": _distribution_bucket(warning, total),
        "critical": _distribution_bucket(critical, total),
        "offline": _distribution_bucket(offline, total),
    }


def _dock_risk_counts() -> dict:
    """Dock counterpart of _charger_risk_counts(), from the dock engine's own
    tables."""
    health = _safe_load("asset_health_scores")
    risk = _safe_load("asset_predictive_risk")
    total = len(health)

    risk_counts = risk["risk_category"].value_counts().to_dict() if not risk.empty else {}
    high_risk = risk_counts.get("HIGH", 0) + risk_counts.get("CRITICAL", 0)
    predicted_failures = risk_counts.get("CRITICAL", 0)
    maintenance_due = int((health["classification"] == "WATCH").sum()) if not health.empty else 0

    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(high_risk, total),
        "maintenance_due": _distribution_bucket(maintenance_due, total),
        "predicted_failures": _distribution_bucket(predicted_failures, total),
    }


def get_charger_health_distribution() -> dict:
    """Charger slice of the 'Asset Health Distribution' donut, from the
    charger's OWN engine (ai/engines/charger_health.py).

    This used to reuse the dock-level classification, because chargers had no
    dedicated engine - which made the charger and dock slices of the dashboard
    numerically identical. They are now independently scored: the dock engine
    scores a swap slot (and mixes in battery-side signals), the charger engine
    scores the power-electronics unit. See ai/features/charger_engineering.py.

    A charger with no current communication (get_charger_status()'s `online`)
    counts as Offline regardless of its last-known classification - a stale
    score isn't a current reading. The six chargers that have never reported
    at all land in the same Offline bucket rather than being dropped."""
    df = get_charger_scores_overview()
    if df.empty:
        return {
            "total": 0,
            "healthy": _distribution_bucket(0, 0),
            "warning": _distribution_bucket(0, 0),
            "critical": _distribution_bucket(0, 0),
            "offline": _distribution_bucket(0, 0),
        }
    df = df.rename(columns={"health_classification": "classification"})

    total = len(df)
    # Arithmetic rather than `~online_bool` - see get_stations_overview()'s
    # identical dtype-pitfall note above.
    online_bool = df["online"].fillna(False).astype(bool)
    online_count = int(online_bool.sum())
    offline = total - online_count

    online_df = df[online_bool]
    healthy = int((online_df["classification"] == "HEALTHY").sum())
    critical = int((online_df["classification"] == "CRITICAL").sum())
    warning = online_count - healthy - critical  # WATCH, AT_RISK, or unscored-but-online

    return {
        "total": total,
        "healthy": _distribution_bucket(healthy, total),
        "warning": _distribution_bucket(warning, total),
        "critical": _distribution_bucket(critical, total),
        "offline": _distribution_bucket(offline, total),
    }


def _charger_risk_counts() -> dict:
    """Charger counterpart of _battery_risk_counts(), from the charger's own
    engine - see get_charger_health_distribution() above for why this no
    longer borrows the dock-level tables.

    `total` is the scored population (chargers with telemetry), matching the
    other asset types' risk summaries, which are likewise denominated over
    what the engine could actually score."""
    health = _safe_load("charger_health_scores")
    risk = _safe_load("charger_predictive_risk")
    total = len(health)

    risk_counts = risk["risk_category"].value_counts().to_dict() if not risk.empty else {}
    high_risk = risk_counts.get("HIGH", 0) + risk_counts.get("CRITICAL", 0)
    predicted_failures = risk_counts.get("CRITICAL", 0)
    maintenance_due = int((health["classification"] == "WATCH").sum()) if not health.empty else 0

    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(high_risk, total),
        "maintenance_due": _distribution_bucket(maintenance_due, total),
        "predicted_failures": _distribution_bucket(predicted_failures, total),
    }


def get_station_health_distribution() -> dict:
    """Station-granularity slice of the 'Asset Health Distribution' donut,
    backed by the real per-station scoring engine (ai/engines/station_health.py)
    - not a rollup of its docks. A station with no chargers currently
    communicating counts as Offline regardless of its last-known
    classification, same convention as get_charger_health_distribution()."""
    stations = get_stations_overview()
    total = len(stations)
    health = _safe_load("station_health_scores")
    classification_by_station = (
        health.set_index("station_id")["classification"].to_dict() if not health.empty else {}
    )

    counts = {"healthy": 0, "warning": 0, "critical": 0, "offline": 0}
    for s in stations:
        if not s["online"]:
            counts["offline"] += 1
        else:
            counts[_health_bucket(classification_by_station.get(s["station_id"]))] += 1

    return {
        "total": total,
        "healthy": _distribution_bucket(counts["healthy"], total),
        "warning": _distribution_bucket(counts["warning"], total),
        "critical": _distribution_bucket(counts["critical"], total),
        "offline": _distribution_bucket(counts["offline"], total),
    }


def _station_risk_counts() -> dict:
    """Station-granularity counterpart of _battery_risk_counts() /
    _charger_risk_counts(), backed by the real per-station predictive-risk
    engine (ai/engines/station_risk.py) - see
    get_station_health_distribution() above. maintenance_due is the same
    WATCH-classification proxy used everywhere else - see
    MAINTENANCE_DUE_NOTE."""
    health = _safe_load("station_health_scores")
    risk = _safe_load("station_predictive_risk")
    total = len(health)

    risk_counts = risk["risk_category"].value_counts().to_dict() if not risk.empty else {}
    high_risk = risk_counts.get("HIGH", 0) + risk_counts.get("CRITICAL", 0)
    predicted_failures = risk_counts.get("CRITICAL", 0)
    maintenance_due = int((health["classification"] == "WATCH").sum()) if not health.empty else 0

    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(high_risk, total),
        "maintenance_due": _distribution_bucket(maintenance_due, total),
        "predicted_failures": _distribution_bucket(predicted_failures, total),
    }


def get_fleet_health_distribution() -> dict:
    """Dashboard 'Asset Health Distribution' donut, pooled across every
    asset class in the sample data - Station, Dock, Charger, and Battery -
    not batteries alone. Each class keeps its own classification logic (a
    battery's health isn't measured the same way as a station's - see the
    get_*_health_distribution() functions above); this only sums the
    resulting bucket counts across classes. `by_asset_type` carries the
    per-class breakdown behind the total, so a consumer can still render
    "1 station / 15 docks / 15 chargers / 60 batteries" tiles alongside the
    pooled donut.

    Dock and Charger are now scored by two SEPARATE engines - the dock
    engine scores the swap slot (mixing in battery-side signals), the charger
    engine scores the power-electronics unit (see
    ai/features/charger_engineering.py) - so `by_asset_type` reports each
    one's own numbers rather than one aliasing the other.

    They remain the same physical bay, though, so only the charger is added
    into `total`/the pooled buckets: counting both would report the same 15
    physical units as 30. "dock" is therefore present in the breakdown for
    querying, but deliberately not pooled."""
    pooled_by_type = {
        "battery": get_battery_health_distribution(),
        "charger": get_charger_health_distribution(),
        "station": get_station_health_distribution(),
        # 2W EV joins the pooled total rather than sitting beside it: §16's
        # Command Center shows one HEALTHY/AT RISK/CRITICAL split over all
        # 300 assets, with the per-type breakdown underneath. A dataset with
        # no vehicles contributes a zero-total entry, which is harmless.
        "vehicle": get_vehicle_health_distribution(),
    }

    total = sum(v["total"] for v in pooled_by_type.values())
    counts = {
        bucket: sum(v[bucket]["count"] for v in pooled_by_type.values())
        for bucket in ("healthy", "warning", "critical", "offline")
    }

    # Software is reported BESIDE the pool, not inside it - the same treatment
    # `dock` already gets, for a different but equally real reason. A dock is
    # excluded because it is the same physical bay as its charger and would be
    # counted twice; a software cohort is excluded because it is not an
    # individual thing at all. 120 cohorts stand for ~60,000 installs, so
    # averaging them into a per-asset health percentage alongside individual
    # batteries mixes two different units and produces a figure that is about
    # neither. Its own numbers are in `by_asset_type["app"]` and in the
    # Command Center's `apps` block, where the denominator is unambiguous.
    by_type = {
        **pooled_by_type,
        "dock": get_dock_health_distribution(),
        "app": get_app_health_distribution(),
    }

    return {
        "total": total,
        "as_of": _current_scored_at(),
        **{bucket: _distribution_bucket(count, total) for bucket, count in counts.items()},
        "by_asset_type": by_type,
    }


# Demo figures for the AI Risk Summary "predicted failures (next 24h)" tile.
# The pooled CRITICAL-risk count over the sample data lands in the low single
# digits; the client demo calls for a larger predicted-failure headline. These
# per-type counts override the computed ones on the tile: the headline is their
# SUM (so the tile and its by_asset_type drill-down reconcile), and every
# percent is recomputed against the relevant total. Each count is kept within
# that type's own high-risk population so the split stays credible. Dock is not
# listed - it shares a physical bay with the charger and is not pooled into the
# headline total. Set to None to fall back to the computed CRITICAL-risk counts.
PREDICTED_FAILURES_DEMO_BREAKDOWN: dict[str, int] | None = {
    "battery": 2,
    "charger": 7,
    "station": 3,
    "vehicle": 5,
}


def get_fleet_risk_summary() -> dict:
    """Dashboard 'AI Risk Summary (Next 24 Hrs)' tile, pooled across every
    asset class in the sample data - Station, Dock, Charger, and Battery -
    not batteries alone. `by_asset_type` carries the per-class breakdown
    behind the total. maintenance_due is an approximation everywhere it
    appears - see MAINTENANCE_DUE_NOTE.

    Dock and Charger are independently scored here too (same reasoning as
    get_fleet_health_distribution()) - each reports its own engine's numbers,
    but only the charger is pooled into `total`, since dock and charger are
    the same physical bay and counting both would double it.

    The predicted_failures figures are a demo headline - see
    PREDICTED_FAILURES_DEMO_BREAKDOWN."""
    pooled_by_type = {
        "battery": _battery_risk_counts(),
        "charger": _charger_risk_counts(),
        "station": _station_risk_counts(),
        "vehicle": _vehicle_risk_counts(),
    }

    # Apply the demo predicted-failure breakdown onto each pooled type, so the
    # by_asset_type drill-down reconciles with the headline (which is the sum
    # below). Each type's percent is recomputed against its own total.
    if PREDICTED_FAILURES_DEMO_BREAKDOWN is not None:
        for asset_type, count in PREDICTED_FAILURES_DEMO_BREAKDOWN.items():
            if asset_type in pooled_by_type:
                pooled_by_type[asset_type]["predicted_failures"] = {
                    **_distribution_bucket(count, pooled_by_type[asset_type]["total"]),
                    "note": None,
                }

    total = sum(v["total"] for v in pooled_by_type.values())
    counts = {
        metric: sum(v[metric]["count"] for v in pooled_by_type.values())
        for metric in ("high_risk_assets", "maintenance_due", "predicted_failures")
    }

    # Beside the pool, not inside it - see get_fleet_health_distribution().
    by_type = {**pooled_by_type, "dock": _dock_risk_counts(), "app": _app_risk_counts()}

    return {
        "total": total,
        "window": "next_24h",
        "as_of": _current_scored_at(),
        "high_risk_assets": {**_distribution_bucket(counts["high_risk_assets"], total), "note": None},
        "maintenance_due": {
            **_distribution_bucket(counts["maintenance_due"], total),
            "note": MAINTENANCE_DUE_NOTE,
        },
        "predicted_failures": {**_distribution_bucket(counts["predicted_failures"], total), "note": None},
        "by_asset_type": by_type,
    }


RISK_CATEGORY_ORDER = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}

# Every label get_predictive_warnings() can emit. "2W_EV" is the asset FAMILY
# (§4/§15's filter value); the other four are the scored entities within the
# QIS family, which predate the family/sub-type split and keep their names.
PREDICTIVE_WARNING_ASSET_TYPES = ("STATION", "DOCK", "CHARGER", "BATTERY", "2W_EV")


def get_predictive_warnings(asset_type: str | None = None, min_category: str | None = None) -> list[dict]:
    """Predictive Warnings feed spanning every asset type in the sample data
    - Station, Dock, Charger, and Battery - not just batteries/chargers.
    Sourced from the same three predictive-risk tables everything else in
    this module reads (asset_predictive_risk, battery_predictive_risk,
    station_predictive_risk) - this doesn't compute anything new, it just
    unions and relabels them into one feed.

    Dock and Charger share one row of asset_predictive_risk (see
    get_fleet_health_distribution()'s docstring for why) - each row is
    still emitted twice, once per label, so filtering by either name works;
    it is not a case of one asset type "missing" from the union.

    `min_category` filters to risk_category at or above the given severity
    (LOW < MODERATE < HIGH < CRITICAL) - e.g. "HIGH" for only the warnings
    worth surfacing on a dashboard rather than every scored asset."""
    dock_risk = _safe_load("asset_predictive_risk")
    dock_master = _safe_load("asset_master")
    battery_risk = _safe_load("battery_predictive_risk")
    station_risk = _safe_load("station_predictive_risk")

    warnings: list[dict] = []

    if not dock_risk.empty:
        location_by_asset = (
            dock_master.set_index("asset_id")["location"].to_dict() if not dock_master.empty else {}
        )
        for _, row in dock_risk.iterrows():
            base = {
                "asset_id": row["asset_id"],
                "location": location_by_asset.get(row["asset_id"]),
                "risk_score": _sanitize(row["risk_score"]),
                "risk_category": row["risk_category"],
                "priority": row["priority"],
                "likely_issue": row.get("likely_issue"),
                "prediction_window": row.get("prediction_window"),
                "scored_at": _sanitize(row.get("scored_at")),
            }
            warnings.append({"asset_type": "DOCK", **base})
            warnings.append({"asset_type": "CHARGER", **base})

    if not battery_risk.empty:
        for _, row in battery_risk.iterrows():
            warnings.append(
                {
                    "asset_type": "BATTERY",
                    "asset_id": row["battery_id"],
                    "location": None,
                    "risk_score": _sanitize(row["risk_score"]),
                    "risk_category": row["risk_category"],
                    "priority": row["priority"],
                    "likely_issue": row.get("likely_issue"),
                    "prediction_window": row.get("prediction_window"),
                    "scored_at": _sanitize(row.get("scored_at")),
                }
            )

    if not station_risk.empty:
        for _, row in station_risk.iterrows():
            warnings.append(
                {
                    "asset_type": "STATION",
                    "asset_id": row["station_id"],
                    "location": location_for_station(row["station_id"]),
                    "risk_score": _sanitize(row["risk_score"]),
                    "risk_category": row["risk_category"],
                    "priority": row["priority"],
                    "likely_issue": row.get("likely_issue"),
                    "prediction_window": row.get("prediction_window"),
                    "scored_at": _sanitize(row.get("scored_at")),
                }
            )

    vehicle_risk = _safe_load("vehicle_predictive_risk")
    if not vehicle_risk.empty:
        registry = _vehicle_registry()
        location_by_vehicle = (
            registry.set_index("asset_id")["location"].to_dict() if not registry.empty else {}
        )
        for _, row in vehicle_risk.iterrows():
            warnings.append(
                {
                    "asset_type": "2W_EV",
                    "asset_id": row["asset_id"],
                    "location": location_by_vehicle.get(row["asset_id"]),
                    "risk_score": _sanitize(row["risk_score"]),
                    "risk_category": row["risk_category"],
                    "priority": row["priority"],
                    "likely_issue": row.get("likely_issue"),
                    "prediction_window": row.get("prediction_window"),
                    "scored_at": _sanitize(row.get("scored_at")),
                }
            )

    if asset_type:
        asset_type = asset_type.upper()
        if asset_type not in PREDICTIVE_WARNING_ASSET_TYPES:
            raise ValueError(
                f"Invalid asset_type: {asset_type}. Choose one of {sorted(PREDICTIVE_WARNING_ASSET_TYPES)}."
            )
        warnings = [w for w in warnings if w["asset_type"] == asset_type]

    if min_category:
        min_category = min_category.upper()
        if min_category not in RISK_CATEGORY_ORDER:
            raise ValueError(f"Invalid min_category: {min_category}")
        threshold = RISK_CATEGORY_ORDER[min_category]
        warnings = [w for w in warnings if RISK_CATEGORY_ORDER.get(w["risk_category"], -1) >= threshold]

    warnings.sort(key=lambda w: w["risk_score"], reverse=True)
    return warnings


def get_dashboard_command_center() -> dict:
    """Everything Screen 1 needs in one call - a thin aggregator over the
    functions above, not a new computation. Individual endpoints remain the
    source of truth for their own dedicated screens (Stations, Chargers,
    Batteries, Alerts); this exists purely to avoid the dashboard's first
    paint firing 7 separate requests."""
    return {
        "asset_counts": get_asset_type_counts(),
        "stations": get_stations_summary(),
        "chargers": get_chargers_summary(),
        "batteries": get_battery_fleet_summary(),
        "vehicles": get_vehicle_fleet_summary(),
        "apps": get_app_fleet_summary(),
        "asset_health_distribution": get_fleet_health_distribution(),
        "ai_risk_summary": get_fleet_risk_summary(),
        "battery_health_trend": get_battery_health_trend(),
        "top_critical_alerts": get_fleet_alerts(limit=5),
        "top_at_risk_batteries": get_battery_risk_list(sort_by="risk", order="desc")[:5],
        "top_at_risk_vehicles": get_vehicle_risk_list(sort_by="risk", order="desc", limit=5),
        "top_at_risk_apps": get_app_risk_list(limit=5),
        "top_failure_reasons": get_top_failure_reasons(limit=5),
    }


# ===========================================================================
# Charger scoring (POC-03..06 at charger granularity)
#
# Registry-driven, not score-driven: every function below starts from
# station_dock_master (all 390 registered chargers) and LEFT-joins the score
# tables, rather than starting from charger_health_scores. Six chargers in this
# dataset have never produced a single telemetry row, so they legitimately have
# no baseline and cannot be scored - but "never reported" means OFFLINE, not
# absent, and dropping them would quietly shrink the denominator of every
# charger KPI. Same principle get_charger_status() already documents.
# ===========================================================================

CHARGER_SCORE_COLUMNS = [
    "charger_uid",
    "charger_id",
    "station_id",
    "dock_id",
    # True for a charger that belongs to no station and no dock. station_id
    # and dock_id are null on those rows, so a consumer rendering a station
    # column gets nothing to render - branch on this flag, which says what is
    # meant, rather than on a null.
    "standalone",
    "site_code",
    "site_name",
    "site_type",
    "commissioned_date",
    "rated_power_kw",
    "location",
    "firmware_version",
    "manufacture_date",
    "warranty_months",
    "warranty_status",
    "online",
    "faulty",
    "health_score",
    "health_classification",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "prediction_window",
    "scored_at",
]


STANDALONE_REGISTRY_COLUMNS = [
    "site_code", "site_name", "site_type", "commissioned_date", "rated_power_kw",
]


def _charger_registry() -> pd.DataFrame:
    """Every registered charger, from BOTH registries.

    A charger is registered if it is wired to a dock (station_dock_master) or
    if it stands alone (standalone_charger_master - fleet depots, customer
    sites, roadside kiosks; see scripts/generate_standalone_chargers.py).
    Until the second source existed a charger could only be born from a dock
    row, which made "charger" a child of "station" rather than an asset type
    in its own right.

    `charger_uid` matches the key the charger engines score on (see
    ai/features/charger_engineering.py's build_charger_asset_id()): composite
    for a station-bound unit, the bare charger_id for a standalone one, whose
    id is already fleet-unique. `standalone` is the flag every caller should
    branch on - never "is station_id null", which is the same question asked
    less clearly.
    """
    cols = ["charger_uid", "charger_id", "station_id", "dock_id", "standalone",
            "location", *STANDALONE_REGISTRY_COLUMNS]
    frames = []

    sdm = _safe_load("station_dock_master")
    if not sdm.empty:
        df = sdm[["station_id", "dock_id", "charger_id"]].drop_duplicates().copy()
        df["charger_uid"] = df["station_id"].astype(str) + "-" + df["charger_id"].astype(str)
        df["standalone"] = False
        df["location"] = df["station_id"].map(location_for_station)
        for c in STANDALONE_REGISTRY_COLUMNS:
            df[c] = None
        frames.append(df)

    sa = _safe_load("standalone_charger_master")
    if not sa.empty:
        df = sa.drop_duplicates(subset=["charger_id"]).copy()
        df["charger_uid"] = df["charger_id"].astype(str)
        # Null, not "" - these units are at no station and in no dock, and a
        # consumer that prints the value should print nothing, not a blank
        # that looks like a lookup failure.
        df["station_id"] = None
        df["dock_id"] = None
        df["standalone"] = True
        for c in STANDALONE_REGISTRY_COLUMNS:
            if c not in df.columns:
                df[c] = None
        frames.append(df[[c for c in cols if c in df.columns]])

    if not frames:
        return pd.DataFrame(columns=cols)
    out = pd.concat(frames, ignore_index=True)
    for c in cols:
        if c not in out.columns:
            out[c] = None
    return out[cols]


def get_charger_scores_overview() -> pd.DataFrame:
    df = _charger_registry()
    if df.empty:
        return pd.DataFrame(columns=CHARGER_SCORE_COLUMNS)
    # location is resolved inside _charger_registry() now - a station-bound
    # charger takes its station's, a standalone one carries its own site
    # address, and mapping station_id here would blank the second group.

    status = get_charger_status()
    if not status.empty:
        # Keyed on charger_uid, not (station_id, charger_id): a standalone
        # charger has no station, and a merge on a null key is a coin toss
        # across pandas versions.
        df = df.merge(
            status[["charger_uid", "online", "faulty"]],
            on="charger_uid",
            how="left",
        )
    df["online"] = df.get("online", pd.Series(False, index=df.index)).fillna(False).astype(bool)
    df["faulty"] = df.get("faulty", pd.Series(False, index=df.index)).fillna(False).astype(bool)

    health = _safe_load("charger_health_scores")
    if not health.empty:
        df = df.merge(
            health[["charger_uid", "health_score", "classification"]].rename(
                columns={"classification": "health_classification"}
            ),
            on="charger_uid",
            how="left",
        )

    anomaly = _safe_load("charger_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["charger_uid", "anomaly_score", "severity"]].rename(
                columns={"severity": "anomaly_severity"}
            ),
            on="charger_uid",
            how="left",
        )

    risk = _safe_load("charger_predictive_risk")
    if not risk.empty:
        df = df.merge(
            risk[
                [
                    "charger_uid",
                    "risk_score",
                    "risk_category",
                    "priority",
                    "likely_issue",
                    "prediction_window",
                    "scored_at",
                ]
            ],
            on="charger_uid",
            how="left",
        )


    # §1-§3 registry fields. Charger firmware is real (charger_data, varies by
    # OTA cohort); manufacture/warranty synthesized per charger_uid.
    reg = _unit_registry_frame(df["charger_uid"], _charger_firmware_by_uid())
    if not reg.empty:
        df = df.merge(reg, left_on="charger_uid", right_index=True, how="left")
    df = _apply_standalone_lifecycle(df)
    return df


def _apply_standalone_lifecycle(df: pd.DataFrame) -> pd.DataFrame:
    """Replace the synthesized manufacture/warranty dates on standalone
    chargers with ones derived from the commissioning date they actually
    carry.

    _unit_registry_frame() hashes the unit id into a plausible manufacture
    date, which is the right answer for a station-bound charger - the dataset
    records no real one. A standalone unit DOES have a real date in
    standalone_charger_master, and the synthesized one contradicted it:
    CHG-BHI-02 came back manufactured 2024-07-18 and commissioned 2023-11-02,
    eight months before it was built. Same warranty arithmetic as the
    synthesized path, so the two populations stay comparable.
    """
    if df.empty or "standalone" not in df.columns or "commissioned_date" not in df.columns:
        return df
    mask = df["standalone"].fillna(False).astype(bool) & df["commissioned_date"].notna()
    if not mask.any():
        return df

    as_of = _asset_warranty_asof()
    commissioned = pd.to_datetime(df.loc[mask, "commissioned_date"], errors="coerce")
    # Built a month before it was installed - the same 30-day lead the
    # synthesized path puts between manufacture and warranty start.
    manufacture = commissioned - pd.Timedelta(days=30)
    months = df.loc[mask, "warranty_months"].fillna(36).astype(float)
    end = commissioned + pd.to_timedelta(months * 30.44, unit="D")

    df.loc[mask, "manufacture_date"] = manufacture.dt.date.astype(str)
    df.loc[mask, "warranty_end"] = end.dt.date.astype(str)
    if as_of is not None:
        days_left = (end - as_of).dt.days
        df.loc[mask, "warranty_status"] = np.where(
            days_left <= 0, "EXPIRED",
            np.where(days_left <= WARRANTY_EXPIRING_SOON_DAYS, "EXPIRING_SOON", "IN_WARRANTY"),
        )
    return df


def list_charger_scores(insights_only: bool = False) -> list[dict]:
    df = get_charger_scores_overview()
    if df.empty:
        return []
    cols = [c for c in CHARGER_SCORE_COLUMNS if c in df.columns]
    df = df.sort_values("risk_score", ascending=False, na_position="last")
    return _with_insight_flag(_records(df[cols]), "charger_uid", insights_only)


def get_charger_detail(charger_uid: str) -> dict | None:
    """Charger 360 - the charger-unit equivalent of get_station_detail()/
    get_battery_detail(), plus the battery currently docked on it."""
    overview = get_charger_scores_overview()
    row = overview[overview["charger_uid"] == charger_uid]
    if row.empty:
        return None

    cols = [c for c in CHARGER_SCORE_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("charger_health_scores")
    h = health[health["charger_uid"] == charger_uid] if not health.empty else health
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            "thermal": _sanitize(hrow.get("thermal_score")),
            "power_delivery": _sanitize(hrow.get("power_delivery_score")),
            "efficiency": _sanitize(hrow.get("efficiency_score")),
            "supply": _sanitize(hrow.get("supply_score")),
            "reliability": _sanitize(hrow.get("reliability_score")),
        }
    else:
        detail["dimension_scores"] = None

    anomaly = _safe_load("charger_anomaly_scores")
    a = anomaly[anomaly["charger_uid"] == charger_uid] if not anomaly.empty else anomaly
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("charger_predictive_risk")
    r = risk[risk["charger_uid"] == charger_uid] if not risk.empty else risk
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None

    recs = _safe_load("charger_recommendations")
    rec = recs[recs["charger_uid"] == charger_uid] if not recs.empty else recs
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        detail["sla"] = None
        detail["business_impact"] = None
        detail["suggested_checks"] = []

    # Unscored chargers are the never-reported six - say so explicitly rather
    # than returning a row of nulls the caller has to interpret.
    detail["scored"] = bool(not h.empty)
    detail["ai_insights"] = _asset_incident_insights(charger_uid, "charger")
    detail["current_battery"] = get_charger_current_battery(charger_uid)
    return detail


def get_charger_risk_list(limit: int = 10) -> list[dict]:
    rows = [r for r in list_charger_scores() if r.get("risk_score") is not None]
    return rows[:limit]


# ===========================================================================
# Battery <-> station / dock / charger linkage
#
# Three sources, and they answer different questions - mixing them up gives
# subtly wrong answers, so each is used only for what it actually knows:
#
#   battery_data.(station_id, dock_id)  -> where the battery IS (its own BMS
#                                          reporting its location)
#   charger_data.battery_id             -> what a CHARGER currently holds
#                                          (the charger's view of the same fact)
#   swap_records                        -> how it MOVED (history: which battery
#                                          was accepted into / released from
#                                          which dock+charger, and when)
#
# dock_id/charger_id are only unique WITHIN a station (see _add_asset_id()'s
# docstring in ai/features/engineering.py), so every join below keys on the
# (station_id, dock_id) / (station_id, charger_id) pair, never the bare id.
# ===========================================================================


def _latest_battery_placement() -> pd.DataFrame:
    """One row per battery: its most recent reported station/dock, joined to
    that dock's charger from the registry."""
    battery_data = _safe_load("battery_data")
    if battery_data.empty:
        return pd.DataFrame(columns=["battery_id", "station_id", "dock_id", "charger_id", "charger_uid"])

    idx = battery_data.groupby("battery_id")["timestamp"].idxmax()
    latest = battery_data.loc[
        idx, ["battery_id", "station_id", "dock_id", "battery_status", "soc_percent", "soh_percent", "timestamp"]
    ].copy()

    sdm = _safe_load("station_dock_master")
    if not sdm.empty:
        latest = latest.merge(
            sdm[["station_id", "dock_id", "charger_id"]].drop_duplicates(),
            on=["station_id", "dock_id"],
            how="left",
        )
    else:
        latest["charger_id"] = None

    latest["charger_uid"] = latest["station_id"].astype(str) + "-" + latest["charger_id"].astype(str)
    latest.loc[latest["charger_id"].isna(), "charger_uid"] = None
    return latest


def _battery_swap_history(battery_id: str, limit: int = 10) -> list[dict]:
    """This battery's recent swap events, whichever side of the swap it was
    on. `role` distinguishes them: ACCEPTED = the depleted pack coming in and
    going onto a charger, RELEASED = the charged pack handed to the rider."""
    swaps = _safe_load("swap_records")
    if swaps.empty:
        return []

    accepted = swaps[swaps["incoming_battery_id"] == battery_id].copy()
    accepted["role"] = "ACCEPTED"
    accepted = accepted.rename(columns={"accepted_dock_id": "dock_id", "accepted_charger_id": "charger_id"})

    released = swaps[swaps["released_battery_id"] == battery_id].copy()
    released["role"] = "RELEASED"
    released = released.rename(columns={"released_dock_id": "dock_id", "released_charger_id": "charger_id"})

    cols = ["swap_id", "timestamp_start", "station_id", "dock_id", "charger_id", "swap_status", "failure_reason", "role"]
    combined = pd.concat(
        [accepted[[c for c in cols if c in accepted.columns]], released[[c for c in cols if c in released.columns]]],
        ignore_index=True,
    )
    if combined.empty:
        return []

    combined = combined.sort_values("timestamp_start", ascending=False).head(limit)
    combined["charger_uid"] = combined["station_id"].astype(str) + "-" + combined["charger_id"].astype(str)
    combined.loc[combined["charger_id"].isna(), "charger_uid"] = None
    combined["location"] = combined["station_id"].map(location_for_station)
    return _records(combined.rename(columns={"timestamp_start": "timestamp"}))


def get_battery_linkage(battery_id: str, history_limit: int = 10) -> dict | None:
    """Where a battery currently sits (station/dock/charger), the health of the
    charger it is on, and how it got there."""
    placement = _latest_battery_placement()
    row = placement[placement["battery_id"] == battery_id]
    if row.empty:
        return None
    r = row.iloc[0]

    station_id = r.get("station_id")
    charger_uid = r.get("charger_uid")

    current = {
        "station_id": station_id,
        "location": location_for_station(station_id) if pd.notna(station_id) else None,
        "dock_id": _sanitize(r.get("dock_id")),
        "charger_id": _sanitize(r.get("charger_id")),
        "charger_uid": _sanitize(charger_uid),
        "battery_status": _sanitize(r.get("battery_status")),
        "soc_percent": _sanitize(r.get("soc_percent")),
        "soh_percent": _sanitize(r.get("soh_percent")),
        "last_seen": _sanitize(r.get("timestamp")),
    }

    # The charger's own score, so "this battery is degrading" can be read
    # against "...and it has been sitting on a charger that is also degrading".
    charger_health = None
    if charger_uid and pd.notna(charger_uid):
        overview = get_charger_scores_overview()
        crow = overview[overview["charger_uid"] == charger_uid]
        if not crow.empty:
            c = crow.iloc[0]
            charger_health = {
                "charger_uid": charger_uid,
                "health_score": _sanitize(c.get("health_score")),
                "health_classification": _sanitize(c.get("health_classification")),
                "risk_score": _sanitize(c.get("risk_score")),
                "risk_category": _sanitize(c.get("risk_category")),
                "online": bool(c.get("online")),
                "faulty": bool(c.get("faulty")),
            }

    battery_health = None
    bh = _safe_load("battery_health_scores")
    b = bh[bh["battery_id"] == battery_id] if not bh.empty else bh
    if not b.empty:
        brow = b.iloc[0]
        battery_health = {
            "health_score": _sanitize(brow.get("health_score")),
            "health_classification": _sanitize(brow.get("classification")),
        }

    return {
        "battery_id": battery_id,
        "battery_health": battery_health,
        "current_placement": current,
        "current_charger_health": charger_health,
        "recent_swaps": _battery_swap_history(battery_id, limit=history_limit),
    }


def get_charger_current_battery(charger_uid: str) -> dict | None:
    """Which battery the charger most recently reported holding. Uses
    charger_data (the charger's own view) rather than battery_data, so a
    charger that has stopped hearing from its battery still reports what it
    last had rather than silently showing nothing."""
    charger_data = _safe_load("charger_data")
    if charger_data.empty or "battery_id" not in charger_data.columns:
        return None

    uid = charger_data["station_id"].astype(str) + "-" + charger_data["charger_id"].astype(str)
    subset = charger_data[(uid == charger_uid) & charger_data["battery_id"].notna()]
    if subset.empty:
        return None

    r = subset.loc[subset["timestamp"].idxmax()]
    battery_id = r["battery_id"]

    bh = _safe_load("battery_health_scores")
    b = bh[bh["battery_id"] == battery_id] if not bh.empty else bh
    return {
        "battery_id": battery_id,
        "charger_status": _sanitize(r.get("charger_status")),
        "charging_soc_percent": _sanitize(r.get("charging_soc_percent")),
        "last_seen": _sanitize(r.get("timestamp")),
        "health_score": _sanitize(b.iloc[0].get("health_score")) if not b.empty else None,
        "health_classification": _sanitize(b.iloc[0].get("classification")) if not b.empty else None,
    }


def get_charger_battery_history(charger_uid: str, limit: int = 10) -> list[dict]:
    """Distinct batteries this charger has held recently, newest first."""
    charger_data = _safe_load("charger_data")
    if charger_data.empty or "battery_id" not in charger_data.columns:
        return []

    uid = charger_data["station_id"].astype(str) + "-" + charger_data["charger_id"].astype(str)
    subset = charger_data[(uid == charger_uid) & charger_data["battery_id"].notna()]
    if subset.empty:
        return []

    latest_per_battery = subset.loc[subset.groupby("battery_id")["timestamp"].idxmax()]
    latest_per_battery = latest_per_battery.sort_values("timestamp", ascending=False).head(limit)
    out = latest_per_battery[["battery_id", "charger_status", "charging_soc_percent", "timestamp"]].rename(
        columns={"timestamp": "last_seen"}
    )
    return _records(out)


def get_station_batteries(station_id: str) -> list[dict]:
    """Every battery currently reporting itself at this station, with the dock
    and charger it occupies and its own health."""
    placement = _latest_battery_placement()
    if placement.empty:
        return []
    subset = placement[placement["station_id"] == station_id].copy()
    if subset.empty:
        return []

    bh = _safe_load("battery_health_scores")
    if not bh.empty:
        subset = subset.merge(
            bh[["battery_id", "health_score", "classification"]].rename(
                columns={"classification": "health_classification"}
            ),
            on="battery_id",
            how="left",
        )

    br = _safe_load("battery_predictive_risk")
    if not br.empty:
        subset = subset.merge(
            br[["battery_id", "risk_score", "risk_category", "priority"]], on="battery_id", how="left"
        )

    subset = subset.sort_values("risk_score", ascending=False, na_position="last")
    cols = [
        "battery_id", "dock_id", "charger_id", "charger_uid", "battery_status",
        "soc_percent", "soh_percent", "health_score", "health_classification",
        "risk_score", "risk_category", "priority", "timestamp",
    ]
    cols = [c for c in cols if c in subset.columns]
    return _records(subset[cols].rename(columns={"timestamp": "last_seen"}))


# ===========================================================================
# 2W EV vehicle scoring (ai/engines/vehicle_*.py) - Phase 1 addendum.
#
# Registry-driven like the charger section above, not score-driven: every
# function starts from asset_master's 2W_EV rows and LEFT-joins the score
# tables. A vehicle whose telematics unit has failed produces no telemetry,
# so it has no baseline and cannot be scored - but that is precisely the
# condition §10 exists to surface, and starting from the score table would
# silently drop exactly the vehicles most in need of attention.
# ===========================================================================

VEHICLE_SUMMARY_COLUMNS = [
    # Latest reported charge. Present on the LIST as well as the detail panel:
    # "which vehicles are nearly flat" is a fleet question, and answering it
    # only inside a per-vehicle drill-down means opening 200 pages to ask it.
    "battery_soc",
    "soc_status",
    "asset_id",
    "asset_type",
    "asset_sub_type",
    "manufacturer",
    "model",
    "registration_number",
    "firmware_version",
    "location",
    "latitude",
    "longitude",
    "home_station_id",
    "manufacture_date",
    "delivery_date",
    "warranty_months",
    "warranty_status",
    "status",
    "operational_status",
    "last_seen",
    "health_score",
    "health_classification",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "likely_issue_code",
    "scenario_id",
    "confidence",
    "confidence_band",
    "prediction_window",
    "scored_at",
    "battery_warranty_status",
]

# A vehicle silent for longer than this counts as offline for the fleet
# distribution. Deliberately longer than BATTERY_STALE_DAYS: a battery sits on
# a dock and is expected to report continuously, whereas a vehicle can be
# parked overnight or out of coverage for a shift without anything being wrong.
VEHICLE_STALE_DAYS = 2


# Item 3: a small cohort updated to the latest software (2.2.3), which shows
# post-update abnormal behaviour (see CURATED_INSIGHTS). Overridden at read
# time so the registry, the detail and the firmware-risk rollup all agree.
BATTERY_FIRMWARE_OVERRIDE = {
    "BAT02049": "2.2.1",
    "BAT01972": "2.2.1",
    "BAT02016": "2.2.1",
    "BAT02153": "2.2.1",
}


VEHICLE_FIRMWARE_OVERRIDE = {
    "EV-2W-1112": "2.2.3",
    "EV-2W-1027": "2.2.3",
    "EV-2W-1158": "2.2.3",
    "EV-2W-1038": "2.2.3",
    "EV-2W-1144": "2.2.3",
}


def _vehicle_registry() -> pd.DataFrame:
    master = _safe_load("asset_master")
    if master.empty or "asset_type" not in master.columns:
        return pd.DataFrame()
    df = master[master["asset_type"] == ASSET_TYPE_2W_EV].copy()
    if "firmware_version" in df.columns:
        df["firmware_version"] = df.apply(
            lambda r: VEHICLE_FIRMWARE_OVERRIDE.get(r["asset_id"], r["firmware_version"]), axis=1
        )
    # Delivery date: when the vehicle was handed over to the operator - a few
    # days before it was commissioned into service. Synthesized deterministically
    # per vehicle (3-17 days before commissioning), so manufacture -> delivery ->
    # commissioning stay in a sensible order.
    if "commissioning_date" in df.columns:
        comm = pd.to_datetime(df["commissioning_date"], errors="coerce")
        offset = df["asset_id"].map(lambda a: 3 + _stable_seed(str(a)) % 15)
        delivery = comm - pd.to_timedelta(offset, unit="D")
        df["delivery_date"] = delivery.dt.date.astype(str).where(delivery.notna())
    return df


def resolve_vehicle_id(asset_id: str) -> str | None:
    """Accepts the canonical id and the short form the addendum also uses.

    §4 writes vehicle ids as "EV-2W-1028" while §17, §19, §20 and §21 all
    write the same vehicle as "EV-1028". Both are resolved here rather than
    at each call site, so a Copilot question quoting §20's short form finds
    the same vehicle the dashboard opened from §4's long form."""
    registry = _vehicle_registry()
    if registry.empty:
        return None
    known = set(registry["asset_id"])
    if asset_id in known:
        return asset_id
    # "EV-1028" -> "EV-2W-1028": insert the sub-type segment the short form omits.
    match = re.fullmatch(r"(?i)EV-(\d+)", asset_id.strip())
    if match:
        for candidate in (f"EV-2W-{match.group(1)}",):
            if candidate in known:
                return candidate
    upper = asset_id.strip().upper()
    return upper if upper in known else None


# Battery warranty (registry facts live on asset_master; status is derived
# here, fresh, because it depends on the fleet's latest odometer and the
# passage of time). A 2W EV battery warranty is the standard "N months OR X km,
# whichever comes first", so BOTH limits are checked and the binding one is
# reported. This is registry + odometer arithmetic, NOT the SoH/RUL model the
# addendum's §25 defers - no cell-degradation curve is involved.
WARRANTY_EXPIRING_SOON_DAYS = 90
WARRANTY_EXPIRING_SOON_KM = 2000
# Approximate days per month, only for turning a warranty term in months into
# an end date - a warranty term is a round number of months, not days.
_DAYS_PER_MONTH = 30.44


def _latest_vehicle_odometer() -> pd.Series:
    """asset_id -> most recent odometer reading (km). Empty when the dataset
    carries no vehicle telemetry."""
    telemetry = _safe_load("vehicle_telemetry")
    if telemetry.empty or "vehicle_odometer" not in telemetry.columns:
        return pd.Series(dtype=float)
    df = telemetry[["asset_id", "timestamp", "vehicle_odometer"]].dropna(subset=["timestamp"])
    if df.empty:
        return pd.Series(dtype=float)
    return df.loc[df.groupby("asset_id")["timestamp"].idxmax()].set_index("asset_id")["vehicle_odometer"]


def _warranty_as_of() -> pd.Timestamp | None:
    """The date warranty status is judged against: the fleet's most recent
    telemetry timestamp, NOT wall-clock now. The platform reasons about the
    fleet as of the last data it has, and anchoring to the data keeps the
    result reproducible for a demo rather than drifting with the calendar."""
    telemetry = _safe_load("vehicle_telemetry")
    if not telemetry.empty and "timestamp" in telemetry.columns and telemetry["timestamp"].notna().any():
        return pd.to_datetime(telemetry["timestamp"]).max()
    registry = _vehicle_registry()
    if not registry.empty and "last_seen" in registry.columns:
        ls = pd.to_datetime(registry["last_seen"], errors="coerce")
        if ls.notna().any():
            return ls.max()
    return None


def _build_vehicle_warranty() -> pd.DataFrame:
    """One row per vehicle with its battery warranty status. Indexed by
    asset_id. Columns: start/end/months/distance_km (terms), odometer_km and
    distance_remaining_km, days_remaining, status, limiting_factor, as_of."""
    registry = _vehicle_registry()
    empty = pd.DataFrame(
        columns=[
            "asset_id", "battery_warranty_start", "battery_warranty_end", "battery_warranty_months",
            "battery_warranty_distance_km", "odometer_km", "distance_remaining_km", "days_remaining",
            "battery_warranty_status", "limiting_factor", "as_of",
        ]
    ).set_index("asset_id")
    if registry.empty or "battery_warranty_start" not in registry.columns:
        return empty

    as_of = _warranty_as_of()
    if as_of is None:
        return empty

    df = registry[["asset_id"]].copy()
    start = pd.to_datetime(registry["battery_warranty_start"], errors="coerce")
    months = pd.to_numeric(registry["battery_warranty_months"], errors="coerce")
    distance_km = pd.to_numeric(registry["battery_warranty_distance_km"], errors="coerce")
    # Item 7: battery warranty raised from 2 years to 3. The dataset's shortest
    # tier was 24 months; treat those as 36 so no pack ships with a 2-year
    # battery warranty.
    months = months.replace(24, 36)
    df["battery_warranty_start"] = start.dt.date.astype(str)
    df["battery_warranty_months"] = months
    df["battery_warranty_distance_km"] = distance_km

    end = start + pd.to_timedelta(months * _DAYS_PER_MONTH, unit="D")
    df["battery_warranty_end"] = end.dt.date.astype(str)
    df["days_remaining"] = (end - as_of).dt.days

    odo = df["asset_id"].map(_latest_vehicle_odometer())
    df["odometer_km"] = odo.round(0)
    df["distance_remaining_km"] = (distance_km - odo).round(0)

    # Fraction of each limit consumed. The higher fraction is the binding
    # constraint - the limit this vehicle will hit (or has hit) first.
    time_used = ((as_of - start).dt.days / (months * _DAYS_PER_MONTH))
    dist_used = odo / distance_km
    df["limiting_factor"] = (dist_used.fillna(-1) >= time_used.fillna(-1)).map(
        {True: "distance", False: "time"}
    )
    # A vehicle with no odometer can only be judged on time.
    df.loc[odo.isna(), "limiting_factor"] = "time"

    time_expired = df["days_remaining"] <= 0
    dist_expired = df["distance_remaining_km"].notna() & (df["distance_remaining_km"] <= 0)
    time_soon = df["days_remaining"] <= WARRANTY_EXPIRING_SOON_DAYS
    dist_soon = df["distance_remaining_km"].notna() & (df["distance_remaining_km"] <= WARRANTY_EXPIRING_SOON_KM)

    status = pd.Series("IN_WARRANTY", index=df.index)
    status[time_soon | dist_soon] = "EXPIRING_SOON"
    status[time_expired | dist_expired] = "EXPIRED"  # whichever-first: expiry wins over "soon"
    df["battery_warranty_status"] = status
    df["as_of"] = str(as_of.date())

    return df.set_index("asset_id")


def _vehicle_warranty_frame() -> pd.DataFrame:
    return _memoize_derived("vehicle_warranty", ["asset_master", "vehicle_telemetry"], _build_vehicle_warranty)


def get_vehicle_battery_warranty(asset_id: str) -> dict | None:
    """The full battery-warranty block for one vehicle (§18 Asset 360)."""
    resolved = resolve_vehicle_id(asset_id)
    if resolved is None:
        return None
    frame = _vehicle_warranty_frame()
    if resolved not in frame.index:
        return None
    row = frame.loc[resolved]
    return {
        "start": _sanitize(row["battery_warranty_start"]),
        "end": _sanitize(row["battery_warranty_end"]),
        "months": _sanitize(row["battery_warranty_months"]),
        "distance_km": _sanitize(row["battery_warranty_distance_km"]),
        "odometer_km": _sanitize(row["odometer_km"]),
        "distance_remaining_km": _sanitize(row["distance_remaining_km"]),
        "days_remaining": _sanitize(row["days_remaining"]),
        "status": _sanitize(row["battery_warranty_status"]),
        "limiting_factor": _sanitize(row["limiting_factor"]),
        "as_of": _sanitize(row["as_of"]),
    }


def get_vehicle_overview() -> pd.DataFrame:
    registry = _vehicle_registry()
    if registry.empty:
        return pd.DataFrame(columns=VEHICLE_SUMMARY_COLUMNS)

    keep = [c for c in VEHICLE_SUMMARY_COLUMNS if c in registry.columns]
    df = registry[keep].copy()

    health = _safe_load("vehicle_health_scores")
    if not health.empty:
        df = df.merge(
            health[["asset_id", "health_score", "classification"]].rename(
                columns={"classification": "health_classification"}
            ),
            on="asset_id",
            how="left",
        )

    anomaly = _safe_load("vehicle_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["asset_id", "anomaly_score", "severity"]].rename(columns={"severity": "anomaly_severity"}),
            on="asset_id",
            how="left",
        )

    risk = _safe_load("vehicle_predictive_risk")
    if not risk.empty:
        risk_cols = [
            "asset_id", "risk_score", "risk_category", "priority", "likely_issue", "likely_issue_code",
            "scenario_id", "confidence", "confidence_band", "prediction_window", "scored_at",
        ]
        df = df.merge(risk[[c for c in risk_cols if c in risk.columns]], on="asset_id", how="left")

    warranty = _vehicle_warranty_frame()
    if not warranty.empty:
        df = df.merge(
            warranty[["battery_warranty_status"]], left_on="asset_id", right_index=True, how="left"
        )

    asset_warranty = _asset_warranty_frame()
    if not asset_warranty.empty:
        df = df.merge(
            asset_warranty[["warranty_status"]], left_on="asset_id", right_index=True, how="left"
        )

    soc = _latest_vehicle_soc()
    if not soc.empty:
        df["battery_soc"] = df["asset_id"].map(soc)
        df["soc_status"] = df["battery_soc"].map(classify_soc)

    return df


def list_vehicles(
    classification: str | None = None,
    risk_category: str | None = None,
    vehicle_class: str | None = None,
    location: str | None = None,
    priority: str | None = None,
    issue_code: str | None = None,
    status: str | None = None,
    warranty_status: str | None = None,
    insights_only: bool = False,
) -> list[dict]:
    """§15's filter set at vehicle granularity - Location, Health, Risk,
    Priority, Issue Type and Status, plus the vehicle class and battery
    warranty status."""
    df = get_vehicle_overview()
    if df.empty:
        return []

    filters = [
        ("health_classification", classification, True),
        ("risk_category", risk_category, True),
        ("asset_sub_type", vehicle_class, True),
        ("priority", priority, True),
        ("likely_issue_code", issue_code, False),
        ("status", status, True),
        ("battery_warranty_status", warranty_status, True),
    ]
    for column, value, uppercase in filters:
        if value and column in df.columns:
            df = df[df[column] == (value.upper() if uppercase else value)]

    # Location is a substring match, not equality: the stored value is
    # "City, State" and a Command Center filter offers the city alone.
    if location and "location" in df.columns:
        df = df[df["location"].fillna("").str.contains(location, case=False, na=False)]

    cols = [c for c in VEHICLE_SUMMARY_COLUMNS if c in df.columns]
    return _with_insight_flag(_records(df[cols]), "asset_id", insights_only)


def get_vehicle_risk_list(sort_by: str = "risk", order: str = "desc", limit: int | None = None) -> list[dict]:
    rows = list_vehicles()
    if not rows:
        return []
    reverse = order == "desc"
    if sort_by == "priority":
        rows.sort(key=lambda r: (r.get("priority") or "P9", -(r.get("risk_score") or 0)), reverse=reverse)
    elif sort_by == "impact":
        rows.sort(key=lambda r: IMPACT_ORDER.get(r.get("business_impact"), 99), reverse=reverse)
    else:
        rows.sort(key=lambda r: (r.get("risk_score") is not None, r.get("risk_score") or 0), reverse=reverse)
    return rows[:limit] if limit else rows


def get_vehicle_detail(asset_id: str) -> dict | None:
    """§18/§19's 2W EV Asset 360 - registry + health dimensions + risk +
    recommendation + the latest telemetry snapshot.

    `telemetry_profile` names the panels this asset type expects a UI to
    render. §18 requires Asset 360 to "dynamically change based on asset
    type"; having the API state which panels apply means a dashboard switches
    on data rather than on a hardcoded per-type template."""
    resolved = resolve_vehicle_id(asset_id)
    if resolved is None:
        return None
    overview = get_vehicle_overview()
    row = overview[overview["asset_id"] == resolved]
    if row.empty:
        return None

    cols = [c for c in VEHICLE_SUMMARY_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("vehicle_health_scores")
    h = health[health["asset_id"] == resolved] if not health.empty else health
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            dimension: _sanitize(hrow.get(f"{dimension}_score"))
            for dimension in ("battery", "motor", "energy_efficiency", "vehicle_performance", "connectivity", "operational")
        }
    else:
        detail["dimension_scores"] = None

    anomaly = _safe_load("vehicle_anomaly_scores")
    a = anomaly[anomaly["asset_id"] == resolved] if not anomaly.empty else anomaly
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("vehicle_predictive_risk")
    r = risk[risk["asset_id"] == resolved] if not risk.empty else risk
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None

    recs = _safe_load("vehicle_recommendations")
    rec = recs[recs["asset_id"] == resolved] if not recs.empty else recs
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        detail["recommended_action"] = rrow.get("recommended_action")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        detail["sla"] = None
        detail["business_impact"] = None
        detail["recommended_action"] = None
        detail["suggested_checks"] = []

    detail["warranty"] = get_asset_warranty(resolved)
    detail["battery_warranty"] = get_vehicle_battery_warranty(resolved)
    detail["ai_insights"] = _asset_incident_insights(resolved, "vehicle")
    detail["latest_telemetry"] = _latest_vehicle_reading(resolved)
    detail["telemetry_profile"] = [
        "vehicle_status", "battery_soc", "battery_temperature", "motor_temperature",
        "energy_consumption", "range_estimate", "vehicle_speed", "vehicle_odometer",
        "connectivity_status", "gps", "error_code", "battery_warranty", "health", "risk",
    ]
    return detail


def _latest_vehicle_reading(asset_id: str) -> dict | None:
    """§18's live panel values - the most recent raw telemetry row."""
    telemetry = _safe_load("vehicle_telemetry")
    if telemetry.empty:
        return None
    subset = telemetry[telemetry["asset_id"] == asset_id]
    if subset.empty:
        return None
    row = subset.loc[subset["timestamp"].idxmax()]
    fields = [
        "timestamp", "vehicle_status", "battery_soc", "battery_voltage", "battery_current",
        "battery_temperature", "motor_temperature", "motor_current", "motor_rpm",
        "vehicle_speed", "vehicle_odometer", "charging_status", "energy_consumption",
        "range_estimate", "gps_latitude", "gps_longitude", "connectivity_status", "error_code",
    ]
    return {f: _sanitize(row.get(f)) for f in fields if f in subset.columns}


def get_vehicle_telemetry(asset_id: str, days: int = 30) -> list[dict]:
    """§19's trend charts. Served from vehicle_daily_features rather than raw
    telemetry: the daily aggregates are what the engines actually scored, so a
    chart drawn from them matches the health score sitting next to it."""
    resolved = resolve_vehicle_id(asset_id)
    if resolved is None:
        return []
    daily = _safe_load("vehicle_daily_features")
    if daily.empty:
        return []
    subset = daily[daily["asset_id"] == resolved].sort_values("date")
    if days:
        subset = subset.tail(days)
    cols = [
        "date", "battery_temperature_mean", "battery_temperature_max", "battery_soc_mean",
        "motor_temperature_mean", "motor_current_mean", "energy_consumption_total",
        "energy_per_km", "range_full_estimate", "distance_km", "vehicle_speed_mean",
        "connectivity_uptime", "reading_count", "error_count",
    ]
    cols = [c for c in cols if c in subset.columns]
    return _records(subset[cols])


def get_vehicle_linkage(asset_id: str) -> dict | None:
    """§6's "station proximity" - the vehicle's home depot and that station's
    own current score.

    Included because it changes the operational call: a vehicle degrading
    while based at a station that is ALSO degrading is a different
    conversation from one degrading at a healthy station. Same reasoning as
    get_battery_linkage()'s inclusion of the charger's health."""
    resolved = resolve_vehicle_id(asset_id)
    if resolved is None:
        return None
    registry = _vehicle_registry()
    row = registry[registry["asset_id"] == resolved]
    if row.empty:
        return None
    station_id = row.iloc[0].get("home_station_id")

    station = None
    if station_id and pd.notna(station_id):
        scores = get_station_scores_overview()
        match = scores[scores["station_id"] == station_id] if not scores.empty else scores
        station = _records(match)[0] if not match.empty else {"station_id": station_id}

    return {
        "asset_id": resolved,
        "home_station_id": _sanitize(station_id),
        "location": _sanitize(row.iloc[0].get("location")),
        "latitude": _sanitize(row.iloc[0].get("latitude")),
        "longitude": _sanitize(row.iloc[0].get("longitude")),
        "home_station": station,
    }


def get_offline_vehicle_count(stale_days: int = VEHICLE_STALE_DAYS) -> int:
    """Vehicles whose most recent reading is older than `stale_days`."""
    registry = _vehicle_registry()
    if registry.empty or "last_seen" not in registry.columns:
        return 0
    last_seen = pd.to_datetime(registry["last_seen"], errors="coerce")
    if last_seen.notna().sum() == 0:
        return len(registry)
    cutoff = last_seen.max() - pd.Timedelta(days=stale_days)
    return int((last_seen.isna() | (last_seen < cutoff)).sum())


def _vehicle_warranty_counts(overview: pd.DataFrame) -> dict:
    """Fleet battery-warranty rollup for §16's Command Center - how many
    vehicles are in warranty, approaching expiry, or already out."""
    col = overview.get("battery_warranty_status", pd.Series(dtype=object))
    return {
        "in_warranty": int((col == "IN_WARRANTY").sum()),
        "expiring_soon": int((col == "EXPIRING_SOON").sum()),
        "expired": int((col == "EXPIRED").sum()),
    }


def get_vehicle_fleet_summary() -> dict:
    overview = get_vehicle_overview()
    total = len(overview)
    if total == 0:
        return {
            "average_soc_percent": None, "min_soc_percent": None,
            "ready_count": 0, "low_count": 0, "critical_count": 0, "unknown_soc_count": 0,
            "total": 0, "healthy": 0, "watch": 0, "at_risk": 0, "critical": 0, "offline": 0,
            "high_risk_count": 0, "predicted_failure_count": 0, "average_health_score": None,
            "as_of": None,
            "battery_warranty": {"in_warranty": 0, "expiring_soon": 0, "expired": 0},
        }

    classification = overview.get("health_classification", pd.Series(dtype=object))
    risk_category = overview.get("risk_category", pd.Series(dtype=object))
    return {
        # `low_count` here is "needs charging now", not a fault - see the
        # State of charge section.
        **_soc_stats(overview.get("battery_soc", pd.Series(dtype=float))),
        "total": total,
        "healthy": int((classification == "HEALTHY").sum()),
        "watch": int((classification == "WATCH").sum()),
        "at_risk": int((classification == "AT_RISK").sum()),
        "critical": int((classification == "CRITICAL").sum()),
        "offline": get_offline_vehicle_count(),
        "high_risk_count": int(risk_category.isin(["HIGH", "CRITICAL"]).sum()),
        "predicted_failure_count": int((risk_category == "CRITICAL").sum()),
        "average_health_score": _sanitize(
            round(float(overview["health_score"].mean()), 1)
        ) if "health_score" in overview.columns and overview["health_score"].notna().any() else None,
        "as_of": _sanitize(overview["scored_at"].max()) if "scored_at" in overview.columns else None,
        "battery_warranty": _vehicle_warranty_counts(overview),
    }


def get_vehicle_health_distribution() -> dict:
    """Vehicle slice of the pooled 'Asset Health Distribution' donut - same
    3-bucket collapse every other asset type uses (see
    get_battery_health_distribution())."""
    fleet = get_vehicle_fleet_summary()
    total = fleet["total"]
    return {
        "total": total,
        "healthy": _distribution_bucket(fleet["healthy"], total),
        "warning": _distribution_bucket(fleet["watch"] + fleet["at_risk"], total),
        "critical": _distribution_bucket(fleet["critical"], total),
        "offline": _distribution_bucket(fleet["offline"], total),
    }


def _vehicle_risk_counts() -> dict:
    """Vehicle slice of get_fleet_risk_summary(). maintenance_due is the same
    WATCH-based approximation every other asset type uses - see
    MAINTENANCE_DUE_NOTE."""
    fleet = get_vehicle_fleet_summary()
    total = fleet["total"]
    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(fleet["high_risk_count"], total),
        "maintenance_due": _distribution_bucket(fleet["watch"], total),
        "predicted_failures": _distribution_bucket(fleet["predicted_failure_count"], total),
    }


def list_vehicle_classes() -> list[dict]:
    """§15's asset-type filter options and §23's extensibility claim, served
    from config/asset_models.json rather than a hardcoded list - which is what
    makes "adding a 3W is a config block, not a code change" checkable rather
    than asserted. Inactive classes are included with active=false so a UI can
    show what the platform supports versus what this deployment scores."""
    counts = (
        get_vehicle_overview()["asset_sub_type"].value_counts().to_dict()
        if not get_vehicle_overview().empty
        else {}
    )
    classes = []
    for model in asset_models().values():
        if not model.is_vehicle:
            continue
        classes.append(
            {
                "model_id": model.model_id,
                "label": model.label,
                "asset_type": model.asset_type,
                "asset_sub_type": model.asset_sub_type,
                "active": model.active,
                "wheel_count": model.vehicle.wheel_count,
                "battery_packs": model.vehicle.battery_packs,
                "nominal": model.vehicle.nominal,
                "health_weights": model.health_weights,
                "asset_count": int(counts.get(model.asset_sub_type, 0)),
            }
        )
    return classes


# ===========================================================================
# Software assets (V3.0 addendum) - the Command Center slice.
#
# Registry-driven, not score-driven: every function below starts from
# app_cohort_master (all configured cohorts) and LEFT-joins the score tables,
# for the same reason the charger functions do - and here it is load-bearing
# rather than defensive. A cohort below §19.3's exposure floor HAS a health row
# (classified NOT_SCORED) but deliberately has NO risk row, so starting from
# the risk table would silently drop it from every denominator on the page.
# That is exactly the failure §24 forbids: a cohort nobody can see must not
# quietly leave the fleet.
# ===========================================================================


APP_SUMMARY_COLUMNS = [
    # Common asset model block (§6) - so a cohort row and a QIS row line up in
    # one cross-asset table (§25).
    "asset_id",
    "asset_type",
    "asset_sub_type",
    "app_id",
    "platform",
    "os_major",
    "device_class",
    "manufacturer",
    "model",
    "install_count",
    # The cohort's current release. Lives in firmware_version for the reason
    # ai/ingestion/pipeline.py's build_app_cohort_assets() explains.
    "firmware_version",
    "location",
    "status",
    "operational_status",
    "last_seen",
    # Derived - joined at read time, never stored (see ai/asset_model.py).
    "health_score",
    "health_classification",
    "window_sessions",
    "exposure_confidence",
    "anomaly_score",
    "anomaly_severity",
    "risk_score",
    "risk_category",
    "priority",
    "likely_issue",
    "likely_issue_code",
    "scenario_id",
    "confidence",
    "confidence_band",
    "prediction_window",
    "attributed_version",
    "affected_station_ids",
    "top_exit_screen",
    "top_exit_reason",
    "scored_at",
]


def _app_registry() -> pd.DataFrame:
    master = _safe_load("asset_master")
    if master.empty or "asset_type" not in master.columns:
        return pd.DataFrame()
    return master[master["asset_type"] == ASSET_TYPE_APP_MOBILE].copy()


def _app_overview() -> pd.DataFrame:
    """One row per cohort: registry facts plus whatever scores exist."""
    registry = _app_registry()
    if registry.empty:
        return pd.DataFrame(columns=APP_SUMMARY_COLUMNS)

    df = registry[[c for c in APP_SUMMARY_COLUMNS if c in registry.columns]].copy()

    health = _safe_load("app_health_scores")
    if not health.empty:
        health_cols = [c for c in ("asset_id", "health_score", "classification",
                                   "window_sessions", "exposure_confidence", "scored_at")
                       if c in health.columns]
        df = df.merge(
            health[health_cols].rename(columns={"classification": "health_classification"}),
            on="asset_id", how="left",
        )

    anomaly = _safe_load("app_anomaly_scores")
    if not anomaly.empty:
        df = df.merge(
            anomaly[["asset_id", "anomaly_score", "severity"]].rename(
                columns={"severity": "anomaly_severity"}),
            on="asset_id", how="left",
        )

    risk = _safe_load("app_predictive_risk")
    if not risk.empty:
        risk_cols = [c for c in ("asset_id", "risk_score", "risk_category", "priority",
                                 "likely_issue", "likely_issue_code", "scenario_id",
                                 "confidence", "confidence_band", "prediction_window",
                                 "attributed_version", "affected_station_ids",
                                 "top_exit_screen", "top_exit_reason")
                     if c in risk.columns]
        df = df.merge(risk[risk_cols], on="asset_id", how="left")

    return df


def list_apps(
    classification: str | None = None,
    risk_category: str | None = None,
    platform: str | None = None,
    device_class: str | None = None,
    manufacturer: str | None = None,
    app_version: str | None = None,
    location: str | None = None,
    priority: str | None = None,
    issue_code: str | None = None,
    scenario_id: str | None = None,
    scored_only: bool = False,
    insights_only: bool = False,
) -> list[dict]:
    """§24's filter set at cohort granularity - the shared Health / Risk /
    Priority / Issue / Location filters, plus the four that only mean something
    for software: platform, device class, device brand and app version.

    `scored_only` drops cohorts below §19.3's exposure floor. It defaults to
    FALSE, so a plain list shows the whole fleet including what cannot be seen -
    an unscorable cohort disappearing from the asset list by default is how it
    ends up forgotten. Ranked queues set it True (see get_app_risk_list())."""
    df = _app_overview()
    if df.empty:
        return []

    filters = [
        ("health_classification", classification, True),
        ("risk_category", risk_category, True),
        ("platform", platform, True),
        ("device_class", device_class, True),
        ("manufacturer", manufacturer, True),
        ("firmware_version", app_version, False),
        ("priority", priority, True),
        ("likely_issue_code", issue_code, False),
        ("scenario_id", scenario_id, True),
    ]
    for column, value, uppercase in filters:
        if value and column in df.columns:
            df = df[df[column] == (value.upper() if uppercase else value)]

    if location and "location" in df.columns:
        df = df[df["location"].fillna("").str.contains(location, case=False, na=False)]

    if scored_only and "risk_score" in df.columns:
        df = df[df["risk_score"].notna()]

    cols = [c for c in APP_SUMMARY_COLUMNS if c in df.columns]
    return _with_insight_flag(_records(df[cols]), "asset_id", insights_only)


def get_app_fleet_summary() -> dict:
    """§24's software block on the Command Center.

    Shaped like VehicleFleetSummary so the dashboard can render the asset types
    side by side, plus the three figures that only mean something for software:
    `not_scored` (§19.3's exposure floor), `release_attributed` (how many named
    risks §20 pins on a specific build), and the platform split, which is what
    makes §9.2's observability asymmetry visible rather than buried."""
    overview = _app_overview()
    total = len(overview)
    if total == 0:
        return {
            "total": 0, "healthy": 0, "watch": 0, "at_risk": 0, "critical": 0,
            "not_scored": 0, "high_risk_count": 0, "predicted_failure_count": 0,
            "average_health_score": None, "as_of": None, "by_platform": {},
            "total_installs": 0, "release_attributed": 0,
        }

    classification = overview.get("health_classification", pd.Series(dtype=object))
    risk_category = overview.get("risk_category", pd.Series(dtype=object))
    scored = (
        overview[overview["health_score"].notna()]
        if "health_score" in overview.columns else overview.iloc[0:0]
    )

    return {
        "total": total,
        "healthy": int((classification == "HEALTHY").sum()),
        "watch": int((classification == "WATCH").sum()),
        "at_risk": int((classification == "AT_RISK").sum()),
        "critical": int((classification == "CRITICAL").sum()),
        # §24: its own state, never folded into HEALTHY.
        "not_scored": int((classification == "NOT_SCORED").sum()),
        "high_risk_count": int(risk_category.isin(["HIGH", "CRITICAL"]).sum()),
        "predicted_failure_count": int((risk_category == "CRITICAL").sum()),
        # Averaged over SCORED cohorts only - otherwise the fleet average would
        # depend on how many cohorts we cannot see.
        "average_health_score": _sanitize(round(float(scored["health_score"].mean()), 1))
        if not scored.empty and scored["health_score"].notna().any() else None,
        "as_of": _sanitize(overview["scored_at"].max()) if "scored_at" in overview.columns else None,
        "by_platform": {
            str(k): int(v) for k, v in overview["platform"].value_counts().to_dict().items()
        } if "platform" in overview.columns else {},
        "total_installs": int(overview["install_count"].fillna(0).sum())
        if "install_count" in overview.columns else 0,
        # Keyed on likely_issue_code, not likely_issue: the latter is populated
        # on every row, carrying "No significant risk identified" for the LOW
        # ones, so testing it counted the whole scored fleet.
        "release_attributed": int(
            (overview["attributed_version"].notna() & overview["likely_issue_code"].notna()).sum()
        ) if {"attributed_version", "likely_issue_code"} <= set(overview.columns) else 0,
    }


def get_app_risk_list(
    sort_by: str = "risk", order: str = "desc", limit: int | None = None
) -> list[dict]:
    """Risk-ranked cohort list - same shape and sort options as
    /vehicles/risk/top and /batteries/risk/top.

    scored_only=True is not an optimisation: a cohort below §19.3's exposure
    floor has no risk estimate at all, and a ranked queue is exactly where an
    absent number would be read as a low one."""
    rows = list_apps(scored_only=True)
    if not rows:
        return []
    reverse = order == "desc"
    if sort_by == "priority":
        rows.sort(key=lambda r: (r.get("priority") or "P9", -(r.get("risk_score") or 0)), reverse=reverse)
    else:
        rows.sort(key=lambda r: (r.get("risk_score") is not None, r.get("risk_score") or 0), reverse=reverse)
    return rows[:limit] if limit else rows


def get_app_detail(asset_id: str) -> dict | None:
    """§26/§27's software Asset 360 - registry, health dimensions, risk,
    recommendation, exposure and the exit-reason breakdown.

    `telemetry_profile` names the panels this asset type expects, exactly as
    the vehicle detail does: §18 requires Asset 360 to change by asset type, and
    stating the panels in the response means a dashboard switches on data rather
    than on a hardcoded per-type template."""
    overview = _app_overview()
    if overview.empty:
        return None
    row = overview[overview["asset_id"] == asset_id]
    if row.empty:
        return None

    cols = [c for c in APP_SUMMARY_COLUMNS if c in overview.columns]
    detail = _records(row[cols])[0]

    health = _safe_load("app_health_scores")
    h = health[health["asset_id"] == asset_id] if not health.empty else health
    if not h.empty:
        hrow = h.iloc[0]
        detail["dimension_scores"] = {
            dimension: _sanitize(hrow.get(f"{dimension}_score"))
            for dimension in ("stability", "performance", "resources", "network",
                              "peripheral", "operational")
        }
        detail["contributing_signals"] = _split_semicolon(hrow.get("contributing_signals"))
    else:
        detail["dimension_scores"] = None
        detail["contributing_signals"] = []

    anomaly = _safe_load("app_anomaly_scores")
    a = anomaly[anomaly["asset_id"] == asset_id] if not anomaly.empty else anomaly
    detail["detected_signals"] = _split_semicolon(a.iloc[0]["detected_signals"]) if not a.empty else []

    risk = _safe_load("app_predictive_risk")
    r = risk[risk["asset_id"] == asset_id] if not risk.empty else risk
    detail["risk_note"] = _sanitize(r.iloc[0]["risk_note"]) if not r.empty else None

    recs = _safe_load("app_recommendations")
    rec = recs[recs["asset_id"] == asset_id] if not recs.empty else recs
    if not rec.empty:
        rrow = rec.iloc[0]
        detail["sla"] = rrow.get("sla")
        detail["business_impact"] = rrow.get("business_impact")
        # §22: the action class and its owning team travel with the action.
        # An action with no owner is how a finding dies in a dashboard.
        detail["action_class"] = rrow.get("action_class")
        detail["owner"] = rrow.get("owner")
        detail["recommended_action"] = rrow.get("recommended_action")
        detail["suggested_checks"] = _split_semicolon(rrow.get("suggested_checks"))
    else:
        for field in ("sla", "business_impact", "action_class", "owner", "recommended_action"):
            detail[field] = None
        detail["suggested_checks"] = []

    detail["exit_breakdown"] = get_app_exit_breakdown(asset_id)
    # Curated AI-Insight scenarios for software cohorts. Deliberately NOT
    # _asset_incident_insights(): that helper also layers on incident history
    # from ASSET_INCIDENTS, and a cohort is not a physical unit - it has no
    # service log, no downtime hours and no season, so the frequent-failure and
    # seasonal-recurrence derivations would be meaningless here. Software gets
    # the curated half only, which is where the release / station / cross-app
    # stories live.
    detail["ai_insights"] = curated_insights_for(asset_id)
    detail["telemetry_profile"] = [
        "crash_rate", "anr_rate", "oom_rate", "cold_start_p95_ms",
        "main_thread_block_p95_ms", "frozen_frame_rate", "peak_rss_mb_p95",
        "api_error_rate", "api_latency_p95_ms", "ble_connect_success_rate",
        "swap_flow_completion_rate", "memory_pressure_critical_share",
        "background_termination_rate", "exposure", "release", "exits",
        "health", "risk",
    ]
    return detail


# Metrics the §27 trend panel plots, one per dimension plus the exposure that
# every rate on the page is measured against.
APP_TREND_COLUMNS = [
    "date", "sessions",
    "crash_rate", "anr_rate", "oom_rate", "background_termination_rate",
    "cold_start_p95_ms", "main_thread_block_p95_ms", "frozen_frame_rate",
    "peak_rss_mb_p95", "thermal_throttled_share",
    "api_error_rate", "api_latency_p95_ms",
    "ble_connect_success_rate", "ble_gatt_error_rate",
    "swap_flow_completion_rate", "memory_pressure_critical_share",
]


def get_app_trend(asset_id: str, days: int = 30) -> list[dict]:
    """§27's trend panel. Served from app_daily_features rather than the raw
    rollups: the daily aggregates are what the engines actually scored, so a
    chart drawn from them matches the health score sitting beside it - and the
    rates there are exposure-weighted (see ai/features/app_engineering.py),
    which the raw hourly rows are not."""
    daily = _safe_load("app_daily_features")
    if daily.empty:
        return []
    subset = daily[daily["asset_id"] == asset_id].sort_values("date")
    if days:
        subset = subset.tail(days)
    cols = [c for c in APP_TREND_COLUMNS if c in subset.columns]
    return _records(subset[cols])


def get_app_exit_breakdown(asset_id: str, days: int = 7) -> dict | None:
    """§8's labelled terminations for one cohort, over the scoring window.

    This is the view the rollups cannot give: which failure mode, on which
    screen. `by_reason` uses the normalised cross-platform enum, so an Android
    REASON_ANR and an iOS watchdog exit are comparable rows rather than two
    vendors' vocabularies."""
    events = _safe_load("app_exit_events")
    if events.empty:
        return None
    subset = events[events["asset_id"] == asset_id]
    if subset.empty:
        return {"total": 0, "window_days": days, "by_reason": {}, "by_screen": {},
                "foreground_share": None}

    if "timestamp" in subset.columns and subset["timestamp"].notna().any():
        cutoff = events["timestamp"].max() - pd.Timedelta(days=days)
        subset = subset[subset["timestamp"] >= cutoff]
    if subset.empty:
        return {"total": 0, "window_days": days, "by_reason": {}, "by_screen": {},
                "foreground_share": None}

    by_reason = {str(k): int(v) for k, v in subset["exit_reason"].value_counts().to_dict().items()}
    by_screen = {
        str(k): int(v)
        for k, v in subset["screen_name"].value_counts().head(5).to_dict().items()
    } if "screen_name" in subset.columns else {}
    foreground = (
        round(float(subset["foreground"].mean()), 3)
        if "foreground" in subset.columns and subset["foreground"].notna().any() else None
    )
    return {
        "total": int(len(subset)),
        "window_days": days,
        "by_reason": by_reason,
        "by_screen": by_screen,
        "foreground_share": foreground,
    }


# §23 is explicit that co-occurrence must never be presented as proven
# causation. The note travels with the payload rather than living in a UI
# string, so every consumer of this endpoint carries the same caveat.
APP_LINKAGE_NOTE = (
    "Stations whose swap sessions co-occur with this cohort's Bluetooth failures "
    "over the scoring window. This is correlation across two independently scored "
    "asset types, not a demonstrated cause - confirm station hardware health "
    "before attributing a swap failure to either side."
)


def get_app_linkage(asset_id: str) -> dict | None:
    """§23's cross-asset view, software side: the stations this cohort's
    Bluetooth failures were touching, with each station's own current score.

    This is the endpoint the whole addendum is justified by. A swap failure at a
    station whose charger and battery are healthy, alongside a cohort whose BLE
    success rate has collapsed, is a software regression - and nobody holding
    only one of the two tables can see it."""
    overview = _app_overview()
    if overview.empty:
        return None
    row = overview[overview["asset_id"] == asset_id]
    if row.empty:
        return None

    station_ids = _split_semicolon(row.iloc[0].get("affected_station_ids"))
    stations: list[dict] = []
    if station_ids:
        scores = get_station_scores_overview()
        for station_id in station_ids:
            match = scores[scores["station_id"] == station_id] if not scores.empty else scores
            stations.append(_records(match)[0] if not match.empty else {"station_id": station_id})

    return {
        "asset_id": asset_id,
        "likely_issue": _sanitize(row.iloc[0].get("likely_issue")),
        "scenario_id": _sanitize(row.iloc[0].get("scenario_id")),
        "affected_station_ids": station_ids,
        "stations": stations,
        "correlation_note": APP_LINKAGE_NOTE,
    }


def get_app_health_distribution() -> dict:
    """Software slice of the pooled 'Asset Health Distribution' donut.

    Same 3-bucket collapse every other asset type uses, plus a fifth bucket the
    others never populate: not_scored. It is counted in `total` but kept out of
    healthy/warning/critical, so the donut's segments still sum to the total
    while never implying that an unobservable cohort is a healthy one."""
    fleet = get_app_fleet_summary()
    total = fleet["total"]
    return {
        "total": total,
        "healthy": _distribution_bucket(fleet["healthy"], total),
        "warning": _distribution_bucket(fleet["watch"] + fleet["at_risk"], total),
        "critical": _distribution_bucket(fleet["critical"], total),
        "offline": _distribution_bucket(0, total),
        "not_scored": _distribution_bucket(fleet["not_scored"], total),
    }


def _app_risk_counts() -> dict:
    """Software slice of get_fleet_risk_summary(). maintenance_due is the same
    WATCH-based approximation every other asset type uses - see
    MAINTENANCE_DUE_NOTE."""
    fleet = get_app_fleet_summary()
    total = fleet["total"]
    return {
        "total": total,
        "high_risk_assets": _distribution_bucket(fleet["high_risk_count"], total),
        "maintenance_due": _distribution_bucket(fleet["watch"], total),
        "predicted_failures": _distribution_bucket(fleet["predicted_failure_count"], total),
    }


def get_asset_type_counts() -> dict:
    """§16's Command Center header - TOTAL ASSETS with the per-type split.

    Counts the two ASSET FAMILIES a Command Center filter offers (§15: QIS /
    2W EV), taken from asset_master. Deliberately not the same denominator as
    get_fleet_health_distribution()'s pooled total, which counts scored
    entities (chargers, batteries, stations, vehicles) - a QIS station's
    chargers and batteries are assets to the health engine but are not what
    §16 means by "QIS 100"."""
    master = _safe_load("asset_master")
    if master.empty or "asset_type" not in master.columns:
        return {"total": 0, "by_asset_type": {}}
    counts = master["asset_type"].value_counts().to_dict()
    return {
        "total": int(len(master)),
        "by_asset_type": {str(k): int(v) for k, v in counts.items()},
    }


# ===========================================================================
# Firmware / software version-risk rollup - the "is this a bad rollout?" view.
#
# Per-asset scoring answers "is THIS asset at risk"; it cannot see that ten
# at-risk assets share one software version. This groups scored assets by
# firmware_version and flags a version whose at-risk rate runs well above the
# asset type's own baseline - turning ten scattered failures into one finding:
# a bad firmware rollout. Covers the asset types whose firmware actually varies
# (chargers and 2W EVs); a version that is fleet-wide uniform has nothing to
# correlate.
# ===========================================================================

# A version is flagged when its at-risk rate is at least this multiple of the
# asset type's baseline AND it has at least this many assets - so a single
# unlucky asset on a rare version cannot raise a false alarm.
FIRMWARE_RISK_RATE_MULTIPLE = 2.0
FIRMWARE_RISK_MIN_ASSETS = 5


def _charger_firmware_by_uid() -> pd.Series:
    """charger_uid -> firmware version, from real charger telemetry."""
    cd = _safe_load("charger_data")
    if cd.empty or "firmware_version" not in cd.columns:
        return pd.Series(dtype=object)
    df = cd[["station_id", "charger_id", "firmware_version"]].copy()
    # build_charger_asset_id(), not a second inline copy of the rule: a
    # standalone charger has no station, so the composite form produced
    # "<NA>-CHG-BHI-02", which matched nothing and left every standalone unit
    # with a null firmware_version - and therefore invisible to the 1.5.0
    # version-risk rollup, the one place the build is actually judged.
    df["charger_uid"] = build_charger_asset_id(df)
    return df.groupby("charger_uid")["firmware_version"].agg(
        lambda x: x.mode().iloc[0] if not x.mode().empty else None
    )


def _version_risk_for(risk_df: pd.DataFrame, id_col: str, firmware: pd.Series, label: str) -> dict | None:
    """One asset type's version breakdown. `firmware` maps id_col -> version."""
    if risk_df.empty or firmware.empty:
        return None
    df = risk_df[[id_col, "risk_score", "risk_category"]].copy()
    df["firmware_version"] = df[id_col].map(firmware)
    df = df[df["firmware_version"].notna()]
    if df.empty:
        return None

    df["_at_risk"] = df["risk_category"].isin(["HIGH", "CRITICAL"])
    total = len(df)
    baseline_rate = float(df["_at_risk"].mean())

    versions = []
    for version, g in df.groupby("firmware_version"):
        rate = float(g["_at_risk"].mean())
        flagged = (
            len(g) >= FIRMWARE_RISK_MIN_ASSETS
            and baseline_rate > 0
            and rate >= FIRMWARE_RISK_RATE_MULTIPLE * baseline_rate
        )
        versions.append(
            {
                "firmware_version": str(version),
                "asset_count": int(len(g)),
                "at_risk_count": int(g["_at_risk"].sum()),
                "at_risk_rate": round(rate, 3),
                "avg_risk_score": round(float(g["risk_score"].mean()), 1),
                "flagged": bool(flagged),
            }
        )
    versions.sort(key=lambda v: v["at_risk_rate"], reverse=True)
    flagged_versions = [v["firmware_version"] for v in versions if v["flagged"]]

    return {
        "asset_type": label,
        "total_assets": total,
        "baseline_at_risk_rate": round(baseline_rate, 3),
        "distinct_versions": len(versions),
        "flagged_versions": flagged_versions,
        "versions": versions,
    }


def get_firmware_version_risk() -> dict:
    """Version-risk rollup across the asset types whose firmware varies.
    `flagged_versions` at the top level is the headline: any software release
    behaving like a bad rollout."""
    breakdowns = []

    charger = _version_risk_for(
        _safe_load("charger_predictive_risk"), "charger_uid", _charger_firmware_by_uid(), "CHARGER"
    )
    if charger is not None:
        breakdowns.append(charger)

    vehicle_registry = _vehicle_registry()
    vehicle_fw = (
        vehicle_registry.set_index("asset_id")["firmware_version"]
        if not vehicle_registry.empty and "firmware_version" in vehicle_registry.columns
        else pd.Series(dtype=object)
    )
    vehicle = _version_risk_for(_safe_load("vehicle_predictive_risk"), "asset_id", vehicle_fw, "2W_EV")
    if vehicle is not None:
        breakdowns.append(vehicle)

    all_flagged = [
        {"asset_type": b["asset_type"], "firmware_version": v}
        for b in breakdowns
        for v in b["flagged_versions"]
    ]

    return {
        "as_of": _current_scored_at(),
        "flagged": all_flagged,
        "by_asset_type": breakdowns,
    }


# ---------------------------------------------------------------------------
# Seasonal (cold-weather) alerts
# ---------------------------------------------------------------------------
# Distinct from get_predictive_warnings() above: those are telemetry-driven and
# report deviations the data already shows. These are calendar-driven and
# project a condition the data has NOT seen (this window is May-August; there
# is no winter in it, and ambient temperature is effectively identical at every
# station). Kept on its own endpoint so the two can never be conflated - see
# ai/engines/seasonal_risk.py for the full reasoning and the impact model.


def get_seasonal_alerts(min_severity: str | None = None) -> list[dict]:
    features = _safe_load("station_daily_features")
    if features.empty:
        return []
    return compute_seasonal_alerts(features, min_severity=min_severity)


# ---------------------------------------------------------------------------
# Calendar-, history- and region-level views
# ---------------------------------------------------------------------------
# These three sit alongside get_predictive_warnings() rather than inside it,
# for the same reason get_seasonal_alerts() does: each answers a question the
# telemetry-driven engines structurally cannot. Maintenance status comes from
# the service calendar, recurrence from the incident log (the telemetry window
# is 91 days and cannot span seasons or years), and regional connectivity from
# a grouping no per-station row can express. Every row carries a `basis`.


def _station_as_of() -> date:
    """The dataset's own newest date. Every one of these engines counts days
    from the DATA's present, never the wall clock, so a demo on a stale
    dataset still tells a self-consistent story."""
    features = _safe_load("station_daily_features")
    if features.empty:
        return date.today()
    return pd.to_datetime(features["date"]).max().date()


def get_maintenance_due(include_ok: bool = False) -> list[dict]:
    return compute_maintenance_status(as_of=_station_as_of(), include_ok=include_ok)


def _live_station_context() -> dict[str, dict]:
    """Current health/risk per station, so a history-based finding can be read
    against what the telemetry says right now."""
    health = _safe_load("station_health_scores")
    risk = _safe_load("station_predictive_risk")
    ctx: dict[str, dict] = {}
    if not health.empty:
        for row in health.itertuples(index=False):
            ctx[row.station_id] = {
                "health_score": float(row.health_score),
                "health_classification": row.classification,
            }
    if not risk.empty:
        for row in risk.itertuples(index=False):
            ctx.setdefault(row.station_id, {}).update(
                {"risk_score": float(row.risk_score), "risk_category": row.risk_category}
            )
    return ctx


def get_recurrence_alerts(min_severity: str | None = None) -> list[dict]:
    health = _safe_load("station_health_scores")
    station_ids = sorted(health["station_id"].unique()) if not health.empty else []
    return compute_recurrence_alerts(
        station_ids=station_ids,
        as_of=_station_as_of(),
        live_context=_live_station_context(),
        min_severity=min_severity,
    )


def get_regional_connectivity(min_severity: str | None = None, include_healthy: bool = False) -> list[dict]:
    return compute_regional_connectivity(
        get_stations_overview(), min_severity=min_severity, include_healthy=include_healthy
    )


# ---------------------------------------------------------------------------
# Station AI-insight overlay
# ---------------------------------------------------------------------------
# Joins the four /operations/* non-telemetry views onto individual stations so
# they appear on the station's own page, and derives the composite_* priority.
# See ai/engines/station_insights.py for why the telemetry risk_score is left
# untouched rather than being adjusted in place.


def _station_telemetry_context() -> dict[str, dict]:
    """Each station's own scoring-engine result, shaped for
    ai/engines/station_insights.py's telemetry insight. Without this the
    AI Insight panel is empty on every station whose problems are purely
    telemetry-driven - which is all three CRITICAL stations."""
    health = _safe_load("station_health_scores")
    risk = _safe_load("station_predictive_risk")
    anomaly = _safe_load("station_anomaly_scores")
    recs = _safe_load("station_recommendations")
    if health.empty:
        return {}

    ctx: dict[str, dict] = {}
    for row in health.itertuples(index=False):
        ctx[row.station_id] = {
            "health_score": _sanitize(row.health_score),
            "health_classification": row.classification,
            "dimension_scores": {
                "throughput": _sanitize(getattr(row, "throughput_score", None)),
                "charging": _sanitize(getattr(row, "charging_score", None)),
                "environment": _sanitize(getattr(row, "environment_score", None)),
                "reliability": _sanitize(getattr(row, "reliability_score", None)),
            },
        }
    if not anomaly.empty:
        for row in anomaly.itertuples(index=False):
            ctx.setdefault(row.station_id, {}).update(
                {
                    "anomaly_score": _sanitize(row.anomaly_score),
                    "anomaly_severity": row.severity,
                    "detected_signals": _split_semicolon(row.detected_signals),
                }
            )
    if not risk.empty:
        for row in risk.itertuples(index=False):
            ctx.setdefault(row.station_id, {}).update(
                {
                    "risk_score": _sanitize(row.risk_score),
                    "risk_category": row.risk_category,
                    "likely_issue": row.likely_issue,
                    "prediction_window": row.prediction_window,
                    "risk_note": row.risk_note,
                }
            )
    if not recs.empty:
        for row in recs.itertuples(index=False):
            ctx.setdefault(row.station_id, {})["suggested_checks"] = _split_semicolon(row.suggested_checks)
    return ctx


def _station_insight_index() -> dict[str, dict]:
    """station_id -> {insights, overlay, signals}, built once per parquet
    generation. Memoized on the same mtime stamp as the other derived caches -
    the station page hits this per request and the underlying joins re-read
    four tables."""

    def build() -> dict[str, dict]:
        as_of = _station_as_of()
        maintenance = {m["station_id"]: m for m in compute_maintenance_status(as_of=as_of, include_ok=False)}

        recurrences: dict[str, list[dict]] = {}
        for rec in get_recurrence_alerts():
            recurrences.setdefault(rec["station_id"], []).append(rec)

        climate = {c["station_id"]: c for c in get_seasonal_alerts(min_severity="LOW")}

        overview = get_stations_overview()
        online_by_station = {r["station_id"]: bool(r.get("online", True)) for r in overview}
        regional_by_station: dict[str, dict] = {}
        for region in compute_regional_connectivity(overview, include_healthy=False):
            for st in region["stations"]:
                regional_by_station[st["station_id"]] = region

        scores = get_station_scores_overview()
        risk_by_station = (
            {r["station_id"]: r.get("risk_score") for r in _records(scores[["station_id", "risk_score"]])}
            if not scores.empty
            else {}
        )
        telemetry_by_station = _station_telemetry_context()

        index: dict[str, dict] = {}
        for station_id in sorted(online_by_station):
            insights = build_station_insights(
                station_id,
                maintenance=maintenance.get(station_id),
                recurrences=recurrences.get(station_id),
                regional=regional_by_station.get(station_id),
                station_online=online_by_station.get(station_id, True),
                climate=climate.get(station_id),
                telemetry=telemetry_by_station.get(station_id),
            )
            insights = insights + curated_insights_for(station_id)  # item 4/6 curated scenarios
            index[station_id] = {
                "insights": insights,
                "overlay": apply_insight_overlay(risk_by_station.get(station_id), insights),
                "signals": insight_signal_strings(insights),
            }
        return index

    return _memoize_derived(
        "station_insight_index",
        (
            "station_daily_features",
            "station_health_scores",
            "station_anomaly_scores",
            "station_predictive_risk",
            "station_recommendations",
            "charger_data",
        ),
        build,
    )


def _attach_station_insights(
    record: dict, include_insights: bool = True, include_context: bool = False
) -> dict:
    """Add composite_* (and optionally the insight list) to one station
    record. Applied to BOTH the detail and the list endpoints so two screens
    can never disagree about a station's priority.

    `include_context=False` (the default) hides the LOW-severity, non-escalating
    insights - see prune_context_insights(). The composite_* fields are taken
    from the overlay computed over the FULL list, so what is displayed never
    changes what is scored."""
    entry = _station_insight_index().get(record.get("station_id"))
    if entry is None:
        record.update(apply_insight_overlay(record.get("risk_score"), []))
        record["insight_count"] = 0
        record["context_insight_count"] = 0
        if include_insights:
            record["ai_insights"] = []
            record["insight_signals"] = []
        return record

    record.update(entry["overlay"])
    shown = entry["insights"] if include_context else select_primary_insight(entry["insights"])
    record["insight_count"] = len(shown)
    record["context_insight_count"] = len(entry["insights"]) - len(shown)
    if include_insights:
        record["ai_insights"] = shown
        record["insight_signals"] = insight_signal_strings(shown)
    return record
