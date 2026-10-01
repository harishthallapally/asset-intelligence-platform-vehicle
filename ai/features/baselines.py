from __future__ import annotations

import pandas as pd

# Scoring aggregates telemetry to daily buckets, so the window's end date is a
# date at midnight. The "as of" timestamp shown on the dashboard (scored_at) is
# this window_end, and we present it at the dataset's actual end-of-day clock
# time rather than 00:00 - the generated demo data ends at 16:00, so scored_at
# reads e.g. "2026-10-01 16:00". This only labels window_end (which becomes
# scored_at); the window math uses window_start, which stays date-based. Keep in
# sync with the generators' end-of-day time if that changes.
AS_OF_TIME_OF_DAY = pd.Timedelta(hours=16)

# Metrics used for baseline comparison and downstream ML engines
BASELINE_METRICS = [
    "charger_temperature_mean",
    "charger_temperature_max",
    "charger_temperature_std",
    "charging_duration_mean",
    "charging_duration_max",
    "output_current_mean",
    "output_current_std",
    "efficiency_mean",
    "efficiency_min",
    "offline_rate",
    "fault_count",
    "battery_temperature_mean",
    "battery_temperature_max",
    "cell_voltage_delta_mean",
    "soh_mean",
    "swap_success_rate",
    "swap_duration_mean",
    "alert_count",
    "critical_alert_count",
]

TREND_METRICS = [
    "charger_temperature_mean",
    "charging_duration_mean",
    "output_current_std",
    "efficiency_mean",
    "offline_rate",
    "swap_success_rate",
    "alert_count",
]


def compute_baselines(
    daily_features: pd.DataFrame,
    baseline_days: int = 60,
    exclude_recent_days: int = 7,
    metrics: list[str] | None = None,
    as_of: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """
    Compute per-asset baseline statistics from historical daily features.

    Uses all data except the most recent `exclude_recent_days` as the baseline
    window (capped at `baseline_days`). `metrics` defaults to the dock-level
    BASELINE_METRICS so existing callers are unaffected - pass a different
    list (e.g. battery-level metrics) to reuse this against another asset type
    with its own daily_features shape.

    `as_of` pins the window's right edge instead of deriving it from the
    frame's own max date. Required whenever `daily_features` is a SUBSET of
    the fleet (see ai/demo/incremental.py): a subset whose latest row predates
    the fleet's latest date would otherwise silently shift its whole window
    and produce baselines that don't match a full-fleet run. Defaults to None
    (derive from the data), so every existing whole-fleet caller is unchanged.
    """
    metrics = metrics if metrics is not None else BASELINE_METRICS
    max_date = as_of if as_of is not None else daily_features["date"].max()
    baseline_end = max_date - pd.Timedelta(days=exclude_recent_days)
    baseline_start = baseline_end - pd.Timedelta(days=baseline_days)

    baseline_window = daily_features[
        (daily_features["date"] >= baseline_start) & (daily_features["date"] <= baseline_end)
    ]

    # Vectorized per-asset stats rather than a per-asset Python loop - at
    # fleet scale (thousands of assets) the loop dominates runtime. Uses
    # GroupBy's own native mean()/std()/quantile() methods specifically -
    # NOT `.agg(std=lambda s: s.std(ddof=0), ...)`, which looks vectorized
    # but pandas silently routes any custom lambda through the same
    # per-group Python fallback as a manual loop (confirmed by profiling -
    # it was no faster). The native methods below use pandas' actual
    # vectorized (Cython) groupby reductions. A metric that's entirely NaN
    # for a given asset simply comes out NaN here (rather than the column
    # being absent from that asset's row) - every downstream consumer
    # already does `pd.isna(baseline_row[mean_key])` before using it, so
    # this is behaviorally identical.
    grouped = baseline_window.groupby("asset_id")
    available_metrics = [m for m in metrics if m in baseline_window.columns]

    result = pd.DataFrame({"asset_id": list(grouped.groups.keys())})
    for metric in available_metrics:
        col = grouped[metric]
        # mean/std only - every z-score-based check downstream (health/
        # anomaly/risk engines) uses exactly those two. This used to also
        # compute {metric}_p25/{metric}_p75 (quantiles), but nothing in the
        # codebase reads either column (confirmed via a repo-wide grep) -
        # they were dead weight, and profiling found groupby.quantile() to
        # be the single largest remaining cost in the whole scoring
        # pipeline at fleet scale. Removed rather than left "for later" -
        # add it back deliberately if a future feature actually needs it.
        stats = pd.DataFrame(
            {
                f"{metric}_mean": col.mean(),
                f"{metric}_std": col.std(ddof=0),
            }
        )
        result = result.merge(stats, left_on="asset_id", right_index=True, how="left")

    result["baseline_start"] = baseline_start
    result["baseline_end"] = baseline_end
    return result


def compute_latest_window(
    daily_features: pd.DataFrame,
    window_days: int = 7,
    metrics: list[str] | None = None,
    max_metrics: list[str] | None = None,
    as_of: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Aggregate the most recent N days per asset for scoring. See
    compute_baselines() for the `metrics` and `as_of` parametrization notes."""
    metrics = metrics if metrics is not None else BASELINE_METRICS
    max_metrics = (
        max_metrics
        if max_metrics is not None
        else ["charger_temperature_max", "charging_duration_max", "critical_alert_count", "fault_count"]
    )
    max_date = as_of if as_of is not None else daily_features["date"].max()
    window_start = max_date - pd.Timedelta(days=window_days - 1)

    window = daily_features[daily_features["date"] >= window_start]

    agg_map = {m: "mean" for m in metrics if m in window.columns}
    for col in max_metrics:
        if col in window.columns:
            agg_map[col] = "max"

    latest = window.groupby("asset_id", as_index=False).agg(agg_map)
    latest["window_start"] = window_start
    # Label (scored_at) only - carry the dataset's end-of-day clock time so the
    # "as of" reads 16:00, not midnight. Window filtering above used window_start.
    latest["window_end"] = pd.Timestamp(max_date).normalize() + AS_OF_TIME_OF_DAY
    latest["window_days"] = window_days
    return latest


def compute_trends(
    daily_features: pd.DataFrame,
    window_days: int = 7,
    metrics: list[str] | None = None,
    as_of: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """
    Simple linear trend (slope) over the recent window for key metrics.
    Positive slope on temperature/charging_duration/alerts = degrading. See
    compute_baselines() for the `metrics` and `as_of` parametrization notes.
    """
    metrics = metrics if metrics is not None else TREND_METRICS
    max_date = as_of if as_of is not None else daily_features["date"].max()
    window_start = max_date - pd.Timedelta(days=window_days - 1)
    window = daily_features[daily_features["date"] >= window_start].copy()
    window["day_index"] = (window["date"] - window_start).dt.days.astype(float)

    # Vectorized per-asset OLS slope rather than a per-asset Python loop (see
    # compute_baselines()'s identical note on why this matters at fleet
    # scale). Uses the algebraically-equivalent sum form of the same
    # least-squares slope: Σ(x-x̄)(y-ȳ)/Σ(x-x̄)² == (nΣxy-ΣxΣy)/(nΣx²-(Σx)²) -
    # computed with one groupby per metric instead of one Python iteration
    # per asset x metric.
    asset_ids = window["asset_id"].drop_duplicates()
    result = pd.DataFrame({"asset_id": asset_ids}).reset_index(drop=True)
    available_metrics = [m for m in metrics if m in window.columns]

    for metric in available_metrics:
        sub = window[["asset_id", "day_index", metric]].dropna(subset=[metric])
        n = sub.groupby("asset_id")[metric].count()
        sum_x = sub.groupby("asset_id")["day_index"].sum()
        sum_y = sub.groupby("asset_id")[metric].sum()
        sum_xy = (sub["day_index"] * sub[metric]).groupby(sub["asset_id"]).sum()
        sum_x2 = (sub["day_index"] ** 2).groupby(sub["asset_id"]).sum()

        denom = n * sum_x2 - sum_x**2
        numer = n * sum_xy - sum_x * sum_y
        slope = (numer / denom).where((n >= 2) & (denom != 0), 0.0)

        result = result.merge(slope.rename(f"{metric}_slope"), left_on="asset_id", right_index=True, how="left")
        result[f"{metric}_slope"] = result[f"{metric}_slope"].fillna(0.0)

    return result
