"""
Step 8 — Demo scenario orchestration (POC-09 / requirements §14).

    Reset Demo
      -> Load baseline dataset
      -> Inject <scenario> degradation
      -> Run detection
      -> Generate risk
      -> Display dashboard

`reset_demo()` re-runs steps 1-5 from the raw CSVs, discarding any prior
injection - the "load baseline dataset" step. `inject_scenario()` perturbs a
REAL asset's own recent daily-feature history toward one of the four POC-02
failure patterns, scaled against that asset's own baseline (not a fixed
absolute value, so it works for whichever asset is picked), then re-runs
detection -> risk -> recommendations against it - "inject" through "generate
risk". "Display dashboard" is just the dashboard re-querying the same API
endpoints afterward; nothing special needed there.

Deliberately does NOT touch raw telemetry (charger_data/battery_data/etc.) -
the injection operates on asset_daily_features, the actual granularity every
downstream engine consumes, which is simpler and exactly as effective for
what the dashboard renders. See compute_and_write_features() in
ai/features/pipeline.py for why this doesn't get silently overwritten.
"""

from __future__ import annotations

import random
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ai.datastore import load_processed_table
from ai.demo.incremental import rescore_touched
from ai.demo.scenarios import (
    CRITICAL_SCENARIO_METRICS_BY_KIND,
    MAX_DURATION_DAYS,
    METRIC_CLAMP,
    METRIC_STD_FLOOR,
    MIN_DURATION_DAYS,
    SCENARIO_LABELS_BY_KIND,
    SCENARIO_METRICS_BY_KIND,
    SEVERITY_SIGMA,
)
from ai.engines.battery_health import BATTERY_HEALTH_CHECKS
from ai.engines.battery_pipeline import (
    run_battery_health_and_anomaly_scoring,
    run_battery_predictive_risk,
    run_battery_recommendations,
)
from ai.engines.charger_health import CHARGER_HEALTH_CHECKS
from ai.engines.charger_pipeline import (
    run_charger_health_and_anomaly_scoring,
    run_charger_predictive_risk,
    run_charger_recommendations,
)
from ai.engines.health import HEALTH_CHECKS
from ai.engines.pipeline import run_health_and_anomaly_scoring, run_predictive_risk, run_recommendations
from ai.engines.station_health import STATION_HEALTH_CHECKS
from ai.engines.station_pipeline import (
    run_station_health_and_anomaly_scoring,
    run_station_predictive_risk,
    run_station_recommendations,
)
from ai.engines.app_pipeline import (
    run_app_health_and_anomaly_scoring,
    run_app_predictive_risk,
    run_app_recommendations,
)
from ai.engines.vehicle_health import VEHICLE_HEALTH_CHECKS
from ai.engines.vehicle_pipeline import (
    run_vehicle_health_and_anomaly_scoring,
    run_vehicle_predictive_risk,
    run_vehicle_recommendations,
)
from ai.features.battery_pipeline import compute_and_write_battery_features, run_battery_feature_engineering
from ai.features.charger_pipeline import compute_and_write_charger_features, run_charger_feature_engineering
from ai.features.pipeline import compute_and_write_features, run_feature_engineering
from ai.features.station_pipeline import compute_and_write_station_features, run_station_feature_engineering
from ai.features.app_pipeline import run_app_feature_engineering
from ai.features.vehicle_pipeline import compute_and_write_vehicle_features, run_vehicle_feature_engineering
from ai.ingestion.pipeline import run_ingestion
from ai.ingestion.schemas import CSV_FILES, resolve_dataset_file
from ai.memory_utils import release_memory_to_os

REQUIRED_CSV_FILES = list(CSV_FILES.values())

# Must match compute_latest_window()'s default window_days (ai/features/
# baselines.py). Used only to tell an operator whether a placed injection
# window actually overlaps what the engines score - see inject_scenario().
SCORING_WINDOW_DAYS = 7


def list_datasets(datasets_dir: Path) -> list[dict]:
    """Every subdirectory of datasets_dir that has all 5 required raw CSVs -
    a real, independent dataset the pipeline can be pointed at, not just a
    variant of the same one (see ai/demo/scenarios.py for that - this is a
    different axis: which raw source data, not which injected failure)."""
    if not datasets_dir.exists():
        return []
    datasets = []
    for entry in sorted(datasets_dir.iterdir()):
        if not entry.is_dir():
            continue
        missing = [f for f in REQUIRED_CSV_FILES if resolve_dataset_file(entry, f) is None]
        if not missing:
            datasets.append({"name": entry.name, "path": str(entry)})
    return datasets


def resolve_dataset_dir(datasets_dir: Path, name: str) -> Path:
    """Raises ValueError (not FileNotFoundError) so the API layer can turn
    this into a clean 404/400 rather than a raw stack trace."""
    candidate = datasets_dir / name
    if not candidate.is_dir():
        available = [d["name"] for d in list_datasets(datasets_dir)]
        raise ValueError(f"Unknown dataset: {name}. Available: {available}")
    missing = [f for f in REQUIRED_CSV_FILES if resolve_dataset_file(candidate, f) is None]
    if missing:
        raise ValueError(f"Dataset '{name}' is missing required file(s): {missing}")
    return candidate


def list_scenarios(kind: str = "dock") -> list[dict]:
    """`kind` defaults to "dock" so GET /demo/scenarios' existing contract
    (no query param) is unchanged - pass kind="battery" for the labels that
    actually apply once you're injecting into a battery_id (see
    BATTERY_SCENARIO_LABELS in ai/demo/scenarios.py; two of the four codes
    mean a genuinely different failure mode at battery granularity)."""
    labels = SCENARIO_LABELS_BY_KIND.get(kind, SCENARIO_LABELS_BY_KIND["dock"])
    return [{"code": code, "label": label} for code, label in labels.items()]


def apply_scenario_pack(csv_path: Path, processed_data_dir: Path) -> dict:
    """
    Reads a CSV of {asset_id, scenario, severity, duration_days} rows and
    injects each in sequence - one call instead of N individual
    inject_scenario()/POST /demo/inject calls. Each injection re-reads
    asset_daily_features from disk (which already carries every prior row's
    injection) and only touches its own asset's rows, so they compose
    correctly rather than clobbering each other. See data/demo/scenario_pack.csv
    for the format and a ready-to-use example.

    A row that fails (unknown asset/scenario/severity, insufficient history)
    is recorded in `errors` rather than aborting the rest of the pack.
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"Scenario pack CSV not found: {csv_path}")

    pack = pd.read_csv(csv_path)
    required_cols = {"asset_id", "scenario", "severity"}
    missing = required_cols - set(pack.columns)
    if missing:
        raise ValueError(f"Scenario pack CSV missing column(s): {sorted(missing)}")

    applied: list[dict] = []
    errors: list[dict] = []

    for _, row in pack.iterrows():
        duration_days = (
            int(row["duration_days"])
            if "duration_days" in pack.columns and not pd.isna(row.get("duration_days"))
            else 5
        )
        # Optional column - a pack with no `kind` column (every pack before
        # battery-level injection existed) defaults every row to "dock",
        # matching inject_scenario()'s own default and leaving existing
        # packs (e.g. data/demo/scenario_pack.csv's original 15 rows) valid
        # unchanged.
        kind = str(row["kind"]) if "kind" in pack.columns and not pd.isna(row.get("kind")) else "dock"
        try:
            applied.append(
                inject_scenario(
                    asset_id=str(row["asset_id"]),
                    scenario=str(row["scenario"]),
                    processed_data_dir=processed_data_dir,
                    severity=str(row["severity"]),
                    duration_days=duration_days,
                    kind=kind,
                )
            )
        except ValueError as exc:
            errors.append({"asset_id": str(row.get("asset_id")), "error": str(exc)})

    return {"applied": applied, "errors": errors}


def reset_demo(raw_data_dir: Path, processed_data_dir: Path, dataset_name: str | None = None) -> dict:
    """Rebuilds everything from the raw CSVs and re-runs the full pipeline -
    dock-level asset scoring, battery-level scoring, AND station-level
    scoring - discarding any previously injected scenario and any field
    actions created against it, back to a clean, repeatable starting state.
    `dataset_name` is purely for the response payload (which named dataset
    under datasets_dir this was) - the caller has already resolved it to
    `raw_data_dir` via resolve_dataset_dir()."""
    # release_memory_to_os() after each stage group - dock/battery/station
    # feature engineering each independently reload the same raw-scale
    # tables (charger_data/battery_data/swap_records/peripheral_data) from
    # the processed parquet ai/ingestion/pipeline.py just wrote (see each
    # ai/features/*_pipeline.py's run_*_feature_engineering()), so without
    # this a large dataset's peak memory reflects up to 3 overlapping
    # copies rather than ~1 - and without the malloc_trim() half of that
    # helper (ai/memory_utils.py), THIS reset's freed memory stays reserved
    # and inflates the NEXT reset's baseline too.
    ingestion_result = run_ingestion(raw_data_dir, processed_data_dir)
    run_feature_engineering(processed_data_dir)
    scoring_result = run_health_and_anomaly_scoring(processed_data_dir)
    risk_result = run_predictive_risk(processed_data_dir)
    run_recommendations(processed_data_dir)
    release_memory_to_os()

    run_battery_feature_engineering(processed_data_dir)
    battery_scoring_result = run_battery_health_and_anomaly_scoring(processed_data_dir)
    battery_risk_result = run_battery_predictive_risk(processed_data_dir)
    run_battery_recommendations(processed_data_dir)
    release_memory_to_os()

    run_station_feature_engineering(processed_data_dir)
    station_scoring_result = run_station_health_and_anomaly_scoring(processed_data_dir)
    station_risk_result = run_station_predictive_risk(processed_data_dir)
    run_station_recommendations(processed_data_dir)
    release_memory_to_os()

    run_charger_feature_engineering(processed_data_dir)
    charger_scoring_result = run_charger_health_and_anomaly_scoring(processed_data_dir)
    charger_risk_result = run_charger_predictive_risk(processed_data_dir)
    run_charger_recommendations(processed_data_dir)
    release_memory_to_os()

    # 2W EV. Every stage is a no-op on a dataset with no vehicle tables (see
    # ai/features/vehicle_pipeline.py), so this runs unconditionally and the
    # four QIS-only datasets reset exactly as before.
    vehicle_feature_result = run_vehicle_feature_engineering(processed_data_dir)
    vehicle_scoring_result = run_vehicle_health_and_anomaly_scoring(processed_data_dir)
    vehicle_risk_result = run_vehicle_predictive_risk(processed_data_dir)
    run_vehicle_recommendations(processed_data_dir)
    release_memory_to_os()

    # Software assets. Same unconditional-and-no-op contract as the 2W EV block
    # above (see ai/features/app_pipeline.py): a dataset with no app tables
    # returns zero counts rather than raising, so every hardware-only dataset
    # in data/raw_datasets/ resets exactly as it did before.
    app_feature_result = run_app_feature_engineering(processed_data_dir)
    app_scoring_result = run_app_health_and_anomaly_scoring(processed_data_dir)
    app_risk_result = run_app_predictive_risk(processed_data_dir)
    run_app_recommendations(processed_data_dir)
    release_memory_to_os()

    field_actions_path = processed_data_dir / "field_actions.parquet"
    cleared_field_actions = field_actions_path.exists()
    if cleared_field_actions:
        field_actions_path.unlink()

    return {
        "reset_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": dataset_name,
        "raw_data_dir": str(raw_data_dir),
        "asset_count": ingestion_result["asset_count"],
        "cleared_field_actions": cleared_field_actions,
        "health_summary": scoring_result["health_scores"]["classification"].value_counts().to_dict(),
        "risk_summary": risk_result["risk"]["risk_category"].value_counts().to_dict(),
        "battery_count": battery_scoring_result["health_scores"].shape[0],
        "battery_health_summary": battery_scoring_result["health_scores"]["classification"]
        .value_counts()
        .to_dict(),
        "battery_risk_summary": battery_risk_result["risk"]["risk_category"].value_counts().to_dict(),
        "station_count": station_scoring_result["health_scores"].shape[0],
        "station_health_summary": station_scoring_result["health_scores"]["classification"]
        .value_counts()
        .to_dict(),
        "station_risk_summary": station_risk_result["risk"]["risk_category"].value_counts().to_dict(),
        "charger_count": charger_scoring_result["health_scores"].shape[0],
        "charger_health_summary": charger_scoring_result["health_scores"]["classification"]
        .value_counts()
        .to_dict(),
        "charger_risk_summary": charger_risk_result["risk"]["risk_category"].value_counts().to_dict(),
        # Zero / empty on a dataset with no vehicles rather than absent, so a
        # client can render the same response shape for every dataset.
        "vehicle_count": vehicle_feature_result["vehicle_count"],
        "vehicle_health_summary": (
            vehicle_scoring_result["health_scores"]["classification"].value_counts().to_dict()
            if vehicle_scoring_result.get("health_scores") is not None
            else {}
        ),
        "vehicle_risk_summary": (
            vehicle_risk_result["risk"]["risk_category"].value_counts().to_dict()
            if vehicle_risk_result.get("risk") is not None
            else {}
        ),
        "app_cohort_count": app_feature_result["cohort_count"],
        "app_health_summary": (
            app_scoring_result["health_scores"]["classification"].value_counts().to_dict()
            if app_scoring_result.get("health_scores") is not None
            else {}
        ),
        # §24: reported separately from the health summary because NOT SCORED is
        # its own Command Center state - "we cannot see this cohort" is not a
        # health band, and must never be read as one.
        "app_not_scored_count": app_scoring_result.get("not_scored_count", 0),
        "app_risk_summary": (
            app_risk_result["risk"]["risk_category"].value_counts().to_dict()
            if app_risk_result.get("risk") is not None and not app_risk_result["risk"].empty
            else {}
        ),
    }


# kind -> the id column name that kind's *_health_scores/*_anomaly_scores/
# *_predictive_risk tables key their output on (see ai/engines/battery_health.py's
# compute_battery_health_scores(), which renames the shared engine's generic
# `asset_id` output column back to `battery_id`). NOT the daily_features/
# baselines id column - those stay `asset_id` for every kind (see
# ai/features/battery_engineering.py's module docstring) so inject_scenario()'s
# own perturbation logic below needs no kind-specific branching at all.
ID_COLUMN_BY_KIND = {
    # A vehicle's score tables key on asset_id, like the dock's - §5 names the
    # telemetry id column asset_id, so no rename ever happens for this kind.
    "vehicle": "asset_id",
    "dock": "asset_id",
    "battery": "battery_id",
    "station": "station_id",
    "charger": "charger_uid",
}


def inject_scenario(
    asset_id: str,
    scenario: str,
    processed_data_dir: Path,
    severity: str = "HIGH",
    duration_days: int = 5,
    kind: str = "dock",
    start_date: str | None = None,
) -> dict:
    """
    Ramps a real asset's own recent daily-feature history toward a failure
    pattern over `duration_days`, scaled `severity` sigmas off that asset's
    own baseline mean/std, then re-runs health -> anomaly -> risk ->
    recommendations against the result. Raises ValueError on any invalid
    input (unknown asset/scenario/severity/kind, insufficient history, or no
    baseline yet) rather than silently no-op'ing.

    `kind` selects which asset type's pipeline and scenario-metric table to
    use - "dock" (default, backward compatible: `asset_id` is a dock id like
    "QIS-001-05"), "battery" (`asset_id` is actually a battery_id like
    "BAT00994"), "station", or "vehicle" (a 2W EV asset_id like
    "EV-2W-1028"). Reuses DRIFT_TARGETS below (already built for the
    background live-update cycle) for the per-kind table names and pipeline
    functions, so adding a kind here never means duplicating that wiring.

    `start_date` (§22: the scenario engine should allow Asset Type / Asset ID
    / Scenario / Severity / Start Date / Duration) places the injection
    window explicitly instead of using the asset's most recent
    `duration_days`. Given as an ISO date, it selects the `duration_days`
    days beginning there.

    A placed window can legitimately fall OUTSIDE the 7-day scoring window
    compute_latest_window() reads, in which case the injection is written to
    the daily features but moves no current score - useful for staging a
    "this began last month" narrative, and silently confusing otherwise. The
    response therefore carries `window_start`/`window_end` and an explicit
    `visible_in_scoring_window` flag rather than leaving the operator to
    infer from an unchanged dashboard whether anything happened.
    """
    if kind not in DRIFT_TARGETS:
        raise ValueError(f"Unknown kind: {kind}. Choose one of {sorted(DRIFT_TARGETS)}.")
    cfg = DRIFT_TARGETS[kind]
    id_column = ID_COLUMN_BY_KIND[kind]

    # Not every kind in DRIFT_TARGETS has a scenario table - the background
    # live-update cycle covers all four asset types, but POC-02's four named
    # failure patterns are only defined for dock and battery. Raise the same
    # clean ValueError the API layer already turns into a 400, rather than
    # letting this surface as a bare KeyError.
    if kind not in SCENARIO_METRICS_BY_KIND:
        raise ValueError(
            f"Scenario injection is not supported for kind '{kind}'. "
            f"Choose one of {sorted(SCENARIO_METRICS_BY_KIND)}."
        )
    scenario_metrics_map = SCENARIO_METRICS_BY_KIND[kind]
    critical_scenario_metrics_map = CRITICAL_SCENARIO_METRICS_BY_KIND[kind]
    if scenario not in scenario_metrics_map:
        raise ValueError(f"Unknown scenario: {scenario}. Choose one of {sorted(scenario_metrics_map)}.")
    severity = severity.upper()
    if severity not in SEVERITY_SIGMA:
        raise ValueError(f"Unknown severity: {severity}. Choose one of {sorted(SEVERITY_SIGMA)}.")
    duration_days = max(MIN_DURATION_DAYS, min(MAX_DURATION_DAYS, duration_days))

    # daily_features/baselines key on `asset_id` regardless of kind (see
    # ID_COLUMN_BY_KIND's docstring above) - only the TABLE NAME varies.
    daily_features = load_processed_table(cfg["daily_features_table"])
    if asset_id not in daily_features["asset_id"].unique():
        raise ValueError(f"Unknown {kind} id: {asset_id}")

    baselines = load_processed_table(cfg["baselines_table"])
    baseline_rows = baselines[baselines["asset_id"] == asset_id]
    if baseline_rows.empty:
        raise ValueError(f"No baseline computed yet for {asset_id} - run feature engineering first.")
    baseline_row = baseline_rows.iloc[0]

    df = daily_features.copy()
    asset_rows = df[df["asset_id"] == asset_id].sort_values("date")
    if len(asset_rows) < duration_days:
        raise ValueError(
            f"{asset_id} only has {len(asset_rows)} days of history - need at least {duration_days}."
        )

    if start_date is None:
        window_rows = asset_rows.tail(duration_days)
    else:
        try:
            start = pd.to_datetime(start_date)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid start_date: {start_date!r} - expected an ISO date.") from exc
        available = asset_rows[asset_rows["date"] >= start]
        if available.empty:
            first, last = asset_rows["date"].min().date(), asset_rows["date"].max().date()
            raise ValueError(
                f"start_date {start.date()} is after {asset_id}'s last day of history "
                f"({first} .. {last})."
            )
        window_rows = available.head(duration_days)
        if len(window_rows) < duration_days:
            raise ValueError(
                f"Only {len(window_rows)} day(s) of history remain from {start.date()} for {asset_id} - "
                f"need {duration_days}. Choose an earlier start_date or a shorter duration."
            )
    tail_index = window_rows.index

    # The scoring window is anchored to the FLEET's latest date, not this
    # asset's, matching compute_latest_window()'s own behaviour.
    fleet_latest = daily_features["date"].max()
    scoring_window_start = fleet_latest - pd.Timedelta(days=SCORING_WINDOW_DAYS - 1)
    visible_in_scoring_window = bool(window_rows["date"].max() >= scoring_window_start)

    sigma = SEVERITY_SIGMA[severity]
    applied_metrics: list[str] = []
    # CRITICAL uses a broader metric set (touches each affected dimension's
    # sibling metric too) - see CRITICAL_SCENARIO_METRICS's docstring in
    # ai/demo/scenarios.py for why LOW/MEDIUM/HIGH's narrower set structurally
    # can't cross the CRITICAL health/risk line no matter how high sigma goes.
    scenario_metrics = (
        critical_scenario_metrics_map[scenario] if severity == "CRITICAL" else scenario_metrics_map[scenario]
    )

    for metric, direction in scenario_metrics:
        mean_key, std_key = f"{metric}_mean", f"{metric}_std"
        if metric not in df.columns or mean_key not in baseline_row or pd.isna(baseline_row[mean_key]):
            continue  # metric not tracked for this asset - skip rather than guess a value

        baseline_mean = float(baseline_row[mean_key])
        baseline_std = float(baseline_row.get(std_key) or 0.0)
        effective_std = max(baseline_std, METRIC_STD_FLOOR.get(metric, 0.1))
        target = (
            baseline_mean - sigma * effective_std
            if direction == "low_bad"
            else baseline_mean + sigma * effective_std
        )

        low, high = METRIC_CLAMP.get(metric, (None, None))
        if low is not None:
            target = max(target, low)
        if high is not None:
            target = min(target, high)

        # station_daily_features stores its count metrics as int64 (unlike the
        # dock/battery tables, which are float throughout), and pandas raises
        # LossySetitemError rather than silently truncating when a float is
        # assigned into an int column. Round instead of letting the ramp write
        # a fractional swap/alert count.
        is_int_metric = pd.api.types.is_integer_dtype(df[metric].dtype)

        for i, idx in enumerate(tail_index, start=1):
            fraction = i / duration_days  # linear ramp - full severity by the final day
            current = df.at[idx, metric]
            if pd.isna(current):
                current = baseline_mean
            new_value = current * (1 - fraction) + target * fraction
            if low is not None:
                new_value = max(new_value, low)
            if high is not None:
                new_value = min(new_value, high)
            df.at[idx, metric] = int(round(new_value)) if is_int_metric else new_value

        applied_metrics.append(metric)

    if not applied_metrics:
        raise ValueError(
            f"None of scenario '{scenario}'s metrics are tracked for {asset_id} - nothing to inject."
        )

    cfg["compute_and_write_features"](df, processed_data_dir)
    scoring_result = cfg["run_scoring"](processed_data_dir)
    risk_result = cfg["run_risk"](processed_data_dir)
    cfg["run_recommendations"](processed_data_dir)

    health_row = scoring_result["health_scores"].set_index(id_column).loc[asset_id]
    anomaly_row = scoring_result["anomaly_scores"].set_index(id_column).loc[asset_id]
    risk_row = risk_result["risk"].set_index(id_column).loc[asset_id]

    return {
        "asset_id": asset_id,
        "kind": kind,
        "scenario": scenario,
        "scenario_label": SCENARIO_LABELS_BY_KIND[kind][scenario],
        "severity": severity,
        "duration_days": duration_days,
        "window_start": str(window_rows["date"].min().date()),
        "window_end": str(window_rows["date"].max().date()),
        "visible_in_scoring_window": visible_in_scoring_window,
        "metrics_perturbed": applied_metrics,
        "health_score": float(health_row["health_score"]),
        "health_classification": health_row["classification"],
        "anomaly_score": float(anomaly_row["anomaly_score"]),
        "anomaly_severity": anomaly_row["severity"],
        "risk_score": float(risk_row["risk_score"]),
        "risk_category": risk_row["risk_category"],
        "likely_issue": risk_row["likely_issue"],
        "priority": risk_row["priority"],
    }


# ---------------------------------------------------------------------------
# Background "live" drift - runs on a timer (backend/main.py's periodic
# task, gated by DATA_DRIFT_INTERVAL_SECONDS), not user-triggered like
# inject_scenario()/apply_scenario_pack() above. Small, organic nudges on a
# random handful of assets each cycle, so the dashboard shows believable
# movement between /demo/reset calls - deliberately NOT a ramp toward
# failure like inject_scenario() (that's still what /demo/inject is for).
#
# Only ever touches *_daily_features (a few thousand rows at most) and
# re-scores from there, exactly like inject_scenario() - never re-reads the
# raw telemetry CSVs, which is what makes this safe to run every couple of
# minutes without repeating the OOM investigation earlier in this session.
#
# Each nudge is re-anchored to the asset's own BASELINE mean every cycle
# (baseline_mean + random_sigma * baseline_std), not applied incrementally
# on top of whatever the previous cycle left behind - otherwise small
# random pushes could random-walk further and further from a realistic
# range the longer the process stays up. Re-anchoring keeps every cycle's
# result independently bounded and plausible, and lets a metric drift back
# toward normal just as easily as away from it.
# ---------------------------------------------------------------------------

# Root-caused (see backend/main.py's DATA_DRIFT_INTERVAL_SECONDS deploy) a
# jump from an ~84MB fresh-process baseline to 500-900MB+ within a single
# live-update cycle on Railway, closing in on the 1024MB container limit
# after only a handful of cycles. Profiled locally: the ~150MB steady-state
# table cache (ai/datastore.py) was NOT the culprit - it's the per-cycle
# ALLOCATION peak. The original version of this feature ran the noise drift
# and the scripted campaign (below) as two entirely separate passes, each
# independently load()-ing (which itself .copy()s), then .copy()-ing AGAIN,
# then running the full write -> health -> anomaly -> risk -> recommendation
# pipeline (each stage its OWN fresh load_processed_table() calls) for every
# asset type - meaning battery's ~228k-row daily_features table alone got
# read, copied, and rescored twice per tick (once for noise, once for the
# campaign), on top of the smaller dock/station tables getting the same
# treatment. _run_asset_type_cycle() below fixes this at the root: one load,
# one shared in-memory frame mutated by BOTH noise and campaign, one write,
# one rescore, per asset type per tick - roughly halving a cycle's peak
# allocation instead of working around it with a bigger container or a
# longer interval.
DRIFT_SIGMA_RANGE = (-1.5, 1.5)  # small and bidirectional - well short of scenario injection's severities
# Roughly 2.5-3% of each asset type per cycle - large enough that a dashboard
# poll (see backend/main.py's DATA_DRIFT_INTERVAL_SECONDS) visibly moves
# aggregate tiles most cycles, still far short of a full rescore/simulation.
DRIFT_ASSET_COUNTS = {"dock": 10, "battery": 80, "station": 2, "charger": 10, "vehicle": 6}

# Metric choices are deliberately restricted to ones ai/demo/scenarios.py's
# METRIC_STD_FLOOR/METRIC_CLAMP already cover, so this feature doesn't need
# its own copy of those tuning tables.
DRIFT_TARGETS: dict[str, dict] = {
    "dock": {
        "daily_features_table": "asset_daily_features",
        "baselines_table": "asset_baselines",
        "compute_and_write_features": compute_and_write_features,
        "run_scoring": run_health_and_anomaly_scoring,
        "run_risk": run_predictive_risk,
        "run_recommendations": run_recommendations,
        "metrics": ["charger_temperature_mean", "efficiency_mean", "output_current_std"],
    },
    "battery": {
        "daily_features_table": "battery_daily_features",
        "baselines_table": "battery_baselines",
        "compute_and_write_features": compute_and_write_battery_features,
        "run_scoring": run_battery_health_and_anomaly_scoring,
        "run_risk": run_battery_predictive_risk,
        "run_recommendations": run_battery_recommendations,
        "metrics": ["battery_temperature_mean", "cell_voltage_delta_mean", "efficiency_mean"],
    },
    "station": {
        "daily_features_table": "station_daily_features",
        "baselines_table": "station_baselines",
        "compute_and_write_features": compute_and_write_station_features,
        "run_scoring": run_station_health_and_anomaly_scoring,
        "run_risk": run_station_predictive_risk,
        "run_recommendations": run_station_recommendations,
        "metrics": ["charging_duration_mean", "alert_count"],
    },
    "charger": {
        "daily_features_table": "charger_daily_features",
        "baselines_table": "charger_baselines",
        "compute_and_write_features": compute_and_write_charger_features,
        "run_scoring": run_charger_health_and_anomaly_scoring,
        "run_risk": run_charger_predictive_risk,
        "run_recommendations": run_charger_recommendations,
        "metrics": ["charger_temperature_mean", "efficiency_mean", "output_current_std"],
    },
    "vehicle": {
        "daily_features_table": "vehicle_daily_features",
        "baselines_table": "vehicle_baselines",
        "compute_and_write_features": compute_and_write_vehicle_features,
        "run_scoring": run_vehicle_health_and_anomaly_scoring,
        "run_risk": run_vehicle_predictive_risk,
        "run_recommendations": run_vehicle_recommendations,
        "metrics": ["battery_temperature_mean", "motor_temperature_mean", "energy_per_km"],
    },
}


# ---------------------------------------------------------------------------
# Scripted degradation campaign - see the module note above DRIFT_SIGMA_RANGE
# for how this and the noise drift now share one pass per asset type. On its
# own terms, it's structurally the opposite of the noise drift: not random/
# bidirectional/memoryless, but a fixed pool of assets pushed, cycle by
# cycle, further toward CRITICAL - so a dashboard left open for a demo tells
# a believable "this is getting worse" story (e.g. "predicted failures: 10
# -> 12 -> 15...") instead of only organic noise. Runs CAMPAIGN_CYCLES
# steps, releasing an evenly-growing slice of a fixed pool into CRITICAL
# each step, then heals the whole pool back to its baseline (a fresh normal
# state) and immediately starts a new campaign against a freshly-picked
# pool - an indefinite loop, not a one-shot.
#
# CAMPAIGN_METRICS is deliberately every metric in each engine's own
# HEALTH_CHECKS/BATTERY_HEALTH_CHECKS/STATION_HEALTH_CHECKS (ai/engines/*),
# not a curated subset - see ai/demo/scenarios.py's CRITICAL_SCENARIO_METRICS
# docstring for why a partial dimension touch structurally can't cross the
# CRITICAL(<50) line: any dimension left at baseline drags the weighted
# average back up. Touching every dimension in full guarantees the release
# step actually lands CRITICAL rather than merely "worse". Deriving this
# from the CHECKS dicts directly (rather than hand-copying metric names)
# also means it can't silently drift out of sync if a dimension's metrics
# ever change.
# ---------------------------------------------------------------------------


def _flatten_health_checks(checks_by_dimension: dict) -> list[tuple[str, str]]:
    flat: list[tuple[str, str]] = []
    for checks in checks_by_dimension.values():
        for check in checks:
            # "either" (ai/engines/health.py's anomaly-direction-agnostic
            # checks) has no "bad direction" to push toward for a scripted
            # story - treat it as high_bad, an arbitrary but consistent
            # choice matching what a real fault (e.g. current instability)
            # usually looks like.
            direction = "high_bad" if check.direction == "either" else check.direction
            flat.append((check.metric, direction))
    return flat


CAMPAIGN_METRICS: dict[str, list[tuple[str, str]]] = {
    "dock": _flatten_health_checks(HEALTH_CHECKS),
    "battery": _flatten_health_checks(BATTERY_HEALTH_CHECKS),
    "station": _flatten_health_checks(STATION_HEALTH_CHECKS),
    "charger": _flatten_health_checks(CHARGER_HEALTH_CHECKS),
    "vehicle": _flatten_health_checks(VEHICLE_HEALTH_CHECKS),
}

# Metrics CAMPAIGN_METRICS touches that ai/demo/scenarios.py's
# METRIC_STD_FLOOR/METRIC_CLAMP don't already cover (that module was built
# for the dock-only inject_scenario() and never needed battery/station
# dimension metrics like soh_mean or hvac_temperature_mean). Values chosen
# from this dataset's own observed ranges (see data/processed/*_daily_
# features.parquet), same spirit as scenarios.py's own table.
_CAMPAIGN_STD_FLOOR_EXTRA = {
    "soh_mean": 0.5,
    "bms_fault_count": 0.3,
    "swap_count": 3.0,
    "charger_fault_count": 0.5,
    "hvac_temperature_mean": 1.0,
    "hvac_humidity_mean": 3.0,
    # Charger power-electronics metrics (ai/engines/charger_health.py) - floors
    # sized from this dataset's observed under-load ranges: output ~2.9kW,
    # efficiency ~96%, input 230V nominal with ~2.5V spread.
    "charger_temperature_max": 0.5,
    "output_power_mean": 0.05,
    "efficiency_min": 1.0,
    "input_voltage_std": 0.2,
}
_CAMPAIGN_CLAMP_EXTRA = {
    "soh_mean": (0.0, 100.0),
    "bms_fault_count": (0.0, None),
    "swap_count": (0.0, None),
    "charger_fault_count": (0.0, None),
    "hvac_temperature_mean": (0.0, None),
    "hvac_humidity_mean": (0.0, 100.0),
    "charger_temperature_max": (0.0, None),
    "output_power_mean": (0.0, None),
    "efficiency_min": (0.0, 100.0),
    "input_voltage_std": (0.0, None),
}
CAMPAIGN_METRIC_STD_FLOOR = {**METRIC_STD_FLOOR, **_CAMPAIGN_STD_FLOOR_EXTRA}
CAMPAIGN_METRIC_CLAMP = {**METRIC_CLAMP, **_CAMPAIGN_CLAMP_EXTRA}

CAMPAIGN_CYCLES = 10  # matches "10 times" - one release step per background tick
# How many assets the whole campaign will have pushed to CRITICAL by the
# final cycle, per asset type - proportioned like DRIFT_ASSET_COUNTS
# (batteries are by far the largest population). Deliberately small next to
# each type's total population (see reset_demo()'s asset_count/battery_
# count/station_count) so "predicted failures climbing" reads as a real
# subset getting worse, not the whole fleet melting down at once.
CAMPAIGN_POOL_COUNTS = {"dock": 6, "battery": 20, "station": 2, "charger": 6, "vehicle": 5}
# Reuses inject_scenario()'s own CRITICAL tier (already proven to reliably
# cross the CRITICAL line for a real asset's baseline - see SEVERITY_SIGMA's
# docstring in ai/demo/scenarios.py) rather than picking a new, untested
# constant.
CAMPAIGN_SIGMA = SEVERITY_SIGMA["CRITICAL"]

# In-process only (see backend/main.py's lifespan / the "in-process
# background task" discussion this feature came out of) - a restart starts
# a fresh campaign at step 0, which just means "one demo loop resets a bit
# early", not a correctness problem worth persisting to disk for.
_campaign_state: dict = {"step": 0, "pools": {}}


# ai/features/baselines.py's compute_latest_window()/compute_trends() both
# default to averaging the most recent 7 days when building the features
# the health/anomaly engines actually score against - a push confined to
# the single latest day gets diluted to roughly 1/7 of its intended z-score
# once that averaging happens (confirmed empirically: CAMPAIGN_SIGMA=14
# landed released assets at AT_RISK, not CRITICAL, until this was fixed).
# inject_scenario() sidesteps this by ramping over multiple days itself;
# this campaign instead sets the whole window flat to the target in one
# shot - "a sudden failure that's now sustained" reads fine for a release
# event, and keeps _push_campaign_assets() a single deterministic write
# per release rather than needing its own multi-day ramp.
SCORING_WINDOW_DAYS = 7


def _plan_campaign_step(rng: random.Random, id_lists: dict[str, list[str]]) -> dict:
    """Advances the module-level campaign state by one step and decides,
    per kind, which asset_ids to push this tick and at what severity_sigma
    - pure bookkeeping, no I/O (no table load, no write) - so it can run
    once up front, cheaply, before the per-asset-type heavy lifting in
    _run_asset_type_cycle(). `id_lists` (kind -> every asset_id with a
    baseline) is supplied by the caller rather than read here, since the
    caller already has it on hand from a MUCH smaller table (baselines -
    one row per asset) than daily_features would require.

    See the module note above CAMPAIGN_METRICS for the overall loop shape:
    step 0 -> pick a fresh pool, release step 1's slice
    step 1..CAMPAIGN_CYCLES-1 -> release progressively more of the same pool
    step CAMPAIGN_CYCLES -> heal the whole pool back to normal, reset to
        step 0 so the *next* tick starts a brand-new campaign."""
    state = _campaign_state

    if state["step"] == 0:
        state["pools"] = {
            kind: rng.sample(ids, min(CAMPAIGN_POOL_COUNTS[kind], len(ids))) for kind, ids in id_lists.items()
        }
        state["step"] = 1
    else:
        state["step"] += 1

    plan: dict[str, dict] = {}
    if state["step"] <= CAMPAIGN_CYCLES:
        for kind, pool in state["pools"].items():
            n_released = round(state["step"] / CAMPAIGN_CYCLES * len(pool))
            plan[kind] = {"asset_ids": pool[:n_released], "severity_sigma": CAMPAIGN_SIGMA, "released_count": n_released}
        phase, step_report = "degrading", state["step"]
    else:
        for kind, pool in state["pools"].items():
            plan[kind] = {"asset_ids": pool, "severity_sigma": 0.0, "released_count": 0}
        phase, step_report = "healed", 0
        state["step"] = 0
        state["pools"] = {}

    return {"phase": phase, "step": step_report, "of": CAMPAIGN_CYCLES, "plan": plan}


def _apply_noise(df: pd.DataFrame, kind: str, baselines: pd.DataFrame, all_ids: list[str], rng: random.Random) -> list[dict]:
    """Mutates df IN PLACE with the small organic noise nudge (see the
    module note above DRIFT_SIGMA_RANGE) - no I/O, no copying, so it can
    share a single loaded frame with _apply_campaign() below rather than
    each needing its own load/copy/write/rescore pass."""
    cfg = DRIFT_TARGETS[kind]
    chosen = rng.sample(all_ids, min(DRIFT_ASSET_COUNTS[kind], len(all_ids)))
    touched: list[dict] = []

    for asset_id in chosen:
        if asset_id not in baselines.index:
            continue
        baseline_row = baselines.loc[asset_id]
        asset_rows = df[df["asset_id"] == asset_id]
        if asset_rows.empty:
            continue
        latest_idx = asset_rows["date"].idxmax()  # only the most recent day - see module note above

        nudged_metrics: list[str] = []
        for metric in cfg["metrics"]:
            mean_key, std_key = f"{metric}_mean", f"{metric}_std"
            if metric not in df.columns or mean_key not in baseline_row or pd.isna(baseline_row[mean_key]):
                continue

            baseline_mean = float(baseline_row[mean_key])
            baseline_std = max(float(baseline_row.get(std_key) or 0.0), METRIC_STD_FLOOR.get(metric, 0.1))
            sigma = rng.uniform(*DRIFT_SIGMA_RANGE)
            new_value = baseline_mean + sigma * baseline_std

            low, high = METRIC_CLAMP.get(metric, (None, None))
            if low is not None:
                new_value = max(new_value, low)
            if high is not None:
                new_value = min(new_value, high)

            # Integer-typed columns (e.g. station's alert_count, a genuine
            # count) reject a raw float via .at[] (pandas LossySetitemError)
            # - and a fractional "3.4 alerts" wouldn't read as real data
            # anyway, so round rather than upcast the column to float.
            if pd.api.types.is_integer_dtype(df[metric].dtype):
                new_value = int(round(new_value))
            df.at[latest_idx, metric] = new_value
            nudged_metrics.append(metric)

        if nudged_metrics:
            touched.append({"asset_id": asset_id, "metrics": nudged_metrics})

    return touched


def _apply_campaign(df: pd.DataFrame, kind: str, baselines: pd.DataFrame, asset_ids: list[str], severity_sigma: float) -> list[str]:
    """Mutates df IN PLACE, pushing every metric in CAMPAIGN_METRICS[kind]
    for each of asset_ids to baseline_mean +/- severity_sigma*baseline_std
    (clamped) across that asset's most recent SCORING_WINDOW_DAYS *calendar
    days* - re-anchored to baseline, so calling this again next cycle with
    the same asset_ids and the same severity_sigma is idempotent
    (already-released assets simply get the same target reapplied, not
    pushed further). severity_sigma=0.0 is the "heal" case - it re-centers
    every touched metric's whole window back to exactly its own baseline
    mean. No I/O, no copying - shares df with _apply_noise() above.

    Window selection MUST be by calendar date (matching compute_latest_
    window()'s own `date >= max_date - (window_days-1)`), not by row count -
    an asset with gaps in its history (missing/NaN days, common in this
    dataset) has its last N *rows* reach further back in calendar time than
    its last N *days*, which can reach all the way into compute_baselines()'s
    excluded window. Confirmed the hard way: an earlier row-count version of
    this function let a released asset's own extreme value leak into its
    baseline on the very next cycle, which pushed the following cycle's
    target even further out - runaway feedback (one battery's
    battery_temperature_mean baseline went 46 -> 736 -> 846,899 -> 38
    million across repeated cycles) rather than the intended flat,
    idempotent re-anchor."""
    if not asset_ids:
        return []
    touched: list[str] = []
    window_start = df["date"].max() - pd.Timedelta(days=SCORING_WINDOW_DAYS - 1)

    for asset_id in asset_ids:
        if asset_id not in baselines.index:
            continue
        baseline_row = baselines.loc[asset_id]
        asset_rows = df[(df["asset_id"] == asset_id) & (df["date"] >= window_start)]
        if asset_rows.empty:
            continue
        window_idx = asset_rows.index

        nudged_any = False
        for metric, direction in CAMPAIGN_METRICS[kind]:
            mean_key, std_key = f"{metric}_mean", f"{metric}_std"
            if metric not in df.columns or mean_key not in baseline_row or pd.isna(baseline_row[mean_key]):
                continue

            baseline_mean = float(baseline_row[mean_key])
            baseline_std = max(
                float(baseline_row.get(std_key) or 0.0), CAMPAIGN_METRIC_STD_FLOOR.get(metric, 0.1)
            )
            target = (
                baseline_mean - severity_sigma * baseline_std
                if direction == "low_bad"
                else baseline_mean + severity_sigma * baseline_std
            )

            low, high = CAMPAIGN_METRIC_CLAMP.get(metric, (None, None))
            if low is not None:
                target = max(target, low)
            if high is not None:
                target = min(target, high)

            if pd.api.types.is_integer_dtype(df[metric].dtype):
                target = int(round(target))
            df.loc[window_idx, metric] = target
            nudged_any = True

        if nudged_any:
            touched.append(asset_id)

    return touched


_EMPTY_CAMPAIGN_PLAN = {"asset_ids": [], "severity_sigma": 0.0, "released_count": 0}


def _run_asset_type_cycle(
    kind: str, processed_data_dir: Path, rng: random.Random, campaign_plan: dict
) -> dict:
    """One combined load -> mutate -> write -> rescore pass per asset type
    per background tick, applying BOTH the small random noise and this
    tick's campaign push to the SAME in-memory frame before a single write
    and a single rescore - see the module note above DRIFT_SIGMA_RANGE for
    why this replaced two entirely separate full-pipeline passes."""
    cfg = DRIFT_TARGETS[kind]
    df = load_processed_table(cfg["daily_features_table"])  # already a fresh copy - no need to .copy() again
    baselines_df = load_processed_table(cfg["baselines_table"])
    if df.empty or baselines_df.empty:
        return {"noise_touched": [], "campaign_touched": []}
    baselines = baselines_df.set_index("asset_id")
    all_ids = baselines.index.tolist()  # one row per asset - far cheaper than daily_features["asset_id"].unique()

    noise_touched = _apply_noise(df, kind, baselines, all_ids, rng)
    campaign_touched = _apply_campaign(
        df, kind, baselines, campaign_plan["asset_ids"], campaign_plan["severity_sigma"]
    )

    # Rescore ONLY the assets this tick actually changed, rather than
    # re-deriving the whole fleet's features/health/anomaly/risk/
    # recommendations every 2 minutes - see ai/demo/incremental.py for why
    # that's equivalent (every scoring engine is row-independent) and for the
    # two invariants it upholds. /demo/reset and /demo/inject still use the
    # whole-fleet pipeline; this scoped path is only for the background tick.
    touched_ids = [e["asset_id"] for e in noise_touched] + list(campaign_touched)
    if touched_ids:
        rescore_touched(kind, processed_data_dir, df, touched_ids)

    return {"noise_touched": noise_touched, "campaign_touched": campaign_touched}


def drift_random_assets(processed_data_dir: Path, seed: int | None = None) -> dict:
    """Standalone noise-only entry point (no campaign) - kept for direct
    testing/tooling use. Production traffic goes through
    run_live_update_cycle() below, which combines this with the campaign in
    one pass per asset type rather than calling this separately."""
    rng = random.Random(seed)
    by_asset_type = [
        {
            "kind": kind,
            "touched": _run_asset_type_cycle(kind, processed_data_dir, rng, _EMPTY_CAMPAIGN_PLAN)["noise_touched"],
        }
        for kind in DRIFT_TARGETS
    ]
    release_memory_to_os()
    return {
        "drifted_at_utc": datetime.now(timezone.utc).isoformat(),
        "by_asset_type": by_asset_type,
    }


def run_live_update_cycle(processed_data_dir: Path, seed: int | None = None) -> dict:
    """The actual function backend/main.py's periodic background task calls.
    Combines the small organic noise drift with the scripted degradation
    campaign into a SINGLE load/mutate/write/rescore pass per asset type
    (see _run_asset_type_cycle()) rather than two, then trims memory once.
    `seed` is for tests only; production leaves it None."""
    rng = random.Random(seed)

    # Cheap id-list pre-pass (baselines tables only - one row per asset,
    # nowhere near the size of daily_features) so _plan_campaign_step() can
    # pick fresh pools without loading a single large table itself.
    id_lists = {
        kind: load_processed_table(cfg["baselines_table"])["asset_id"].tolist()
        for kind, cfg in DRIFT_TARGETS.items()
    }
    campaign_plan = _plan_campaign_step(rng, id_lists)

    by_asset_type = []
    released_counts: dict[str, int] = {}
    campaign_touched: dict[str, list[str]] = {}
    for kind in DRIFT_TARGETS:
        plan_for_kind = campaign_plan["plan"].get(kind, _EMPTY_CAMPAIGN_PLAN)
        result = _run_asset_type_cycle(kind, processed_data_dir, rng, plan_for_kind)
        by_asset_type.append({"kind": kind, "touched": result["noise_touched"]})
        released_counts[kind] = plan_for_kind["released_count"]
        campaign_touched[kind] = result["campaign_touched"]

    release_memory_to_os()

    return {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "noise": {"by_asset_type": by_asset_type},
        "campaign": {
            "phase": campaign_plan["phase"],
            "step": campaign_plan["step"],
            "of": campaign_plan["of"],
            "released_counts": released_counts,
            "touched": campaign_touched,
        },
    }
