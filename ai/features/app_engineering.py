"""
Software-asset daily feature engineering - V3.0 addendum §7 (the rollup
telemetry model), §8 (labelled exit events) and §10 (the categories the POC
must monitor).

Groups app_telemetry by (asset_id, date), where asset_id is already the cohort
(§5.1), so like the vehicle pipeline there is no master-table join needed to
get an asset key.

THE ONE DECISION THIS MODULE IS ABOUT: a rate is never averaged.

Every hardware metric this platform scores is an absolute reading, and taking
the mean of a day's readings is the right aggregation for all of them. Almost
every software metric is a RATIO, and the mean of a day's ratios is not that
day's ratio. A driver app's traffic swings roughly 14x between its 04:00 trough
and its 08:00 peak (see the generator's diurnal curve), so averaging hourly
crash rates weights an hour with five sessions exactly as heavily as an hour
with four hundred - and the quiet hours, where one crash is a 20% rate, end up
dominating the day. The daily figure then moves with when the crashes happened
rather than how many there were.

So: every rate is reconstructed from its numerator and denominator, both summed
across the day, and divided once at the end. Where the rollup carries only the
rate and not the numerator (api_error_rate, offline_session_share and the rest),
the numerator is recovered by multiplying the rate back out by the denominator
that produced it - exact for a rate that was computed as count/denominator, and
a correctly exposure-weighted mean in any case.

WHAT CANNOT BE RECOVERED. A day's true p95 is not a function of that day's
hourly p95s, so cold_start_p95_ms, main_thread_block_p95_ms and their siblings
are session-weighted means of the hourly percentiles - an approximation, and
the only one available from a rollup feed. It is a stable and monotone one,
which is what the baseline and trend machinery actually needs, but it is not
the same statistic as a p95 over the day's sessions and should not be reported
as one.

SHRINKAGE (§19.3). Stability and peripheral rates have small numerators - a
cohort can genuinely see one crash in a day - so each is shrunk toward its own
platform's pooled rate via ai/engines/scoring_utils.py's shrink_rate(). The raw
rate is kept alongside as `<metric>_raw` so a dashboard can show what was
actually measured next to what was scored. Shrinkage happens HERE, in the
feature layer, rather than in the health engine, so that baselines, trends,
anomaly and health all see one consistent stabilised series; applying it later
would mean z-scoring a shrunk current value against an unshrunk baseline.

PLATFORM ASYMMETRY. Columns a platform cannot observe arrive empty (§8/§9.2)
and stay empty: iOS has no ANR concept, Android reports no watchdog
termination. Nothing here fills them with zero. The health engine skips a check
whose metric is absent, which reduces that dimension's membership exactly as
§17 requires.

Output shape matches every other asset type's daily_features (asset_id, date, +
metric columns), so compute_baselines() / compute_latest_window() /
compute_trends() in ai/features/baselines.py work unchanged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ai.engines.scoring_utils import exposure_weighted_rate, shrink_rate

# How much evidence the fleet prior is worth, in sessions. Set equal to the
# exposure at which §19.3 says a rate is trusted outright, so a cohort sitting
# exactly at that exposure is pulled halfway toward its platform's rate and one
# far above it is left essentially alone.
SHRINK_PRIOR_SESSIONS = 200.0

# (rate name, numerator column, denominator column). Numerator None means the
# rollup carries only the rate, so the numerator is recovered by multiplying it
# back out by the denominator - see the module docstring.
RATE_DEFINITIONS: list[tuple[str, str | None, str]] = [
    # Stability (§10)
    ("crash_rate", "crash_sessions", "sessions"),
    ("anr_rate", "anr_sessions", "sessions"),
    ("oom_rate", "oom_exits", "sessions"),
    ("watchdog_rate", "watchdog_exits", "sessions"),
    ("cpu_limit_rate", "cpu_limit_exits", "sessions"),
    ("handled_exception_rate", "handled_exception_count", "sessions"),
    # Network
    ("api_error_rate", None, "api_request_count"),
    ("api_timeout_rate", None, "api_request_count"),
    ("retry_rate", None, "api_request_count"),
    ("offline_session_share", None, "sessions"),
    # Peripheral
    ("ble_connect_success_rate", None, "ble_connect_attempts"),
    ("ble_disconnect_rate", None, "ble_connect_attempts"),
    ("ble_gatt_error_rate", "ble_gatt_error_count", "ble_connect_attempts"),
    ("permission_denied_rate", None, "sessions"),
    # Operational
    ("swap_flow_completion_rate", "swap_flow_completed", "swap_flow_started"),
    ("force_quit_rate", None, "sessions"),
    # Device environment (§9)
    ("thermal_throttled_share", None, "sessions"),
    ("memory_pressure_critical_share", None, "sessions"),
    ("background_restricted_share", None, "sessions"),
    ("low_power_mode_share", None, "sessions"),
    ("wifi_session_share", None, "sessions"),
]

# Rates whose numerator is small enough that binomial noise dominates on a
# thin cohort, and which are therefore shrunk toward the platform prior
# (§19.3). The device-environment shares are deliberately NOT here: they sit
# at 2-30% of every session, so their numerators are large and shrinking them
# would only blunt a real signal.
SHRUNK_RATES = {
    "crash_rate",
    "anr_rate",
    "oom_rate",
    "watchdog_rate",
    "cpu_limit_rate",
    "ble_gatt_error_rate",
    "ble_connect_success_rate",
    "swap_flow_completion_rate",
}

# Columns summed across the day. Counts are counts.
COUNT_COLUMNS = [
    "sessions", "users", "foreground_seconds",
    "crash_sessions", "anr_sessions", "oom_exits", "watchdog_exits",
    "cpu_limit_exits", "system_stopped_exits", "user_requested_exits",
    "handled_exception_count", "api_request_count",
    "ble_connect_attempts", "ble_gatt_error_count",
    "swap_flow_started", "swap_flow_completed",
]

# Distributional summaries: session-weighted means. See the module docstring on
# why a daily p95 is not recoverable from hourly p95s.
WEIGHTED_MEAN_COLUMNS = [
    "cold_start_p50_ms", "cold_start_p95_ms", "warm_start_p95_ms",
    "slow_frame_rate", "frozen_frame_rate", "main_thread_block_p95_ms",
    "hang_seconds_per_session", "peak_rss_mb_p95", "avg_rss_mb",
    "cpu_seconds_per_session", "energy_mah_per_hour", "disk_write_mb_per_session",
    "api_latency_p95_ms", "ble_scan_to_connect_p95_ms",
    "location_fix_p95_ms", "location_accuracy_m_p50",
    "session_length_p50_s", "device_available_mem_mb_p50",
    "version_adoption_share",
]

# What the baseline, scoring window and z-score machinery runs over.
APP_BASELINE_METRICS = [
    # Exposure - scored by nothing, but §19.3's floor and confidence are
    # computed from it, so it has to travel with the rest.
    "sessions",
    # Stability (§10)
    "crash_rate", "anr_rate", "oom_rate", "watchdog_rate", "cpu_limit_rate",
    "handled_exception_rate", "background_termination_rate",
    # Performance
    "cold_start_p50_ms", "cold_start_p95_ms", "warm_start_p95_ms",
    "slow_frame_rate", "frozen_frame_rate", "main_thread_block_p95_ms",
    "hang_seconds_per_session",
    # Resources
    "peak_rss_mb_p95", "avg_rss_mb", "cpu_seconds_per_session",
    "energy_mah_per_hour", "thermal_throttled_share", "disk_write_mb_per_session",
    # Network
    "api_error_rate", "api_latency_p95_ms", "api_timeout_rate", "retry_rate",
    "offline_session_share",
    # Peripheral
    "ble_connect_success_rate", "ble_disconnect_rate", "ble_gatt_error_rate",
    "ble_scan_to_connect_p95_ms", "location_fix_p95_ms", "location_accuracy_m_p50",
    "permission_denied_rate",
    # Operational
    "swap_flow_completion_rate", "force_quit_rate", "session_length_p50_s",
    # Device environment (§9)
    "memory_pressure_critical_share", "device_available_mem_mb_p50",
    "background_restricted_share", "low_power_mode_share",
]

# Deliberately empty, and that is the finding rather than an omission. The
# vehicle pipeline learned the hard way that aggregating a metric with max()
# over the scoring window while compute_baselines() aggregates it with mean()
# compares two different statistics and biases every asset upward - it fired a
# false signal on 21% of healthy vehicles. Every software metric here is
# already either a rate or a distributional summary, so none of them has a
# "worst instance" that a mean would hide. Nothing belongs in this list.
APP_MAX_METRICS: list[str] = []

# One metric per §11 scenario, so a rising trend is attributable to a specific
# failure story rather than to "something moved".
TREND_METRICS = [
    "peak_rss_mb_p95",                 # APP-01 memory growth
    "main_thread_block_p95_ms",        # APP-02 main-thread blocking
    "ble_connect_success_rate",        # APP-03 peripheral degradation
    "api_error_rate",                  # APP-04 network degradation
    "memory_pressure_critical_share",  # APP-05 device contention
    "crash_rate",                      # shared outcome, not attributable alone
]

# §8 exit reasons that mean "something else on the device ended us", which is
# §9.3's OEM background-termination signal. Kept as one derived rate because
# Android cannot reliably tell a user force-stop from a policy kill, and
# pretending otherwise would overstate what the platform observed.
BACKGROUND_TERMINATION_REASONS = ("system_stopped_exits", "user_requested_exits")


def _weighted_mean(frame: pd.DataFrame, value_col: str, weight_col: str) -> pd.Series:
    """Session-weighted mean of `value_col` per (asset_id, date).

    NaN values drop out of both the numerator and the weight, so a column that
    is empty on one platform produces NaN for that cohort rather than a mean
    silently computed over nothing.
    """
    valid = frame[value_col].notna() & frame[weight_col].notna()
    num = (frame[value_col] * frame[weight_col]).where(valid)
    den = frame[weight_col].where(valid)
    grouped = pd.DataFrame({"asset_id": frame["asset_id"], "date": frame["date"], "_n": num, "_d": den})
    agg = grouped.groupby(["asset_id", "date"], as_index=False, observed=True).agg(_n=("_n", "sum"), _d=("_d", "sum"))
    out = agg["_n"] / agg["_d"].replace(0, np.nan)
    return pd.DataFrame({"asset_id": agg["asset_id"], "date": agg["date"], value_col: out})


def build_app_daily_features(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    telemetry = tables["app_telemetry"].copy()
    master = tables.get("app_cohort_master")

    telemetry["date"] = telemetry["timestamp"].dt.date

    # --- counts -------------------------------------------------------------
    count_cols = [c for c in COUNT_COLUMNS if c in telemetry.columns]
    daily = telemetry.groupby(["asset_id", "date"], as_index=False, observed=True)[count_cols].sum(min_count=1)

    # min_count=1 keeps a genuinely-absent column (iOS anr_sessions) as NaN
    # instead of summing an all-NaN group to 0. A column present but legitimately
    # zero for the day stays 0, because at least one real value was summed.

    # --- distributional summaries -------------------------------------------
    for col in WEIGHTED_MEAN_COLUMNS:
        if col not in telemetry.columns:
            continue
        daily = daily.merge(_weighted_mean(telemetry, col, "sessions"), on=["asset_id", "date"], how="left")

    # --- rates, each rebuilt from its own numerator and denominator ----------
    for rate_name, numerator_col, denominator_col in RATE_DEFINITIONS:
        if denominator_col not in telemetry.columns:
            continue
        if numerator_col is not None:
            if numerator_col not in telemetry.columns:
                continue
            # Numerator already summed into `daily` above where it is a count
            # column; recompute here only when it is not.
            if numerator_col in daily.columns:
                num_daily = daily[["asset_id", "date", numerator_col]].rename(columns={numerator_col: "_num"})
            else:
                num_daily = telemetry.groupby(["asset_id", "date"], as_index=False, observed=True).agg(
                    _num=(numerator_col, "sum"))
        else:
            source = rate_name if rate_name in telemetry.columns else None
            if source is None:
                continue
            tmp = telemetry[["asset_id", "date", source, denominator_col]].copy()
            tmp["_num"] = tmp[source] * tmp[denominator_col]
            num_daily = tmp.groupby(["asset_id", "date"], as_index=False, observed=True).agg(_num=("_num", "sum"))

        den_daily = daily[["asset_id", "date", denominator_col]].rename(columns={denominator_col: "_den"})
        joined = num_daily.merge(den_daily, on=["asset_id", "date"], how="outer")
        joined[rate_name] = joined["_num"] / joined["_den"].replace(0, np.nan)
        daily = daily.merge(joined[["asset_id", "date", rate_name]], on=["asset_id", "date"], how="left")
        # Keep the rate's own numerator/denominator beside it so the shrinkage
        # below, and §19.3's confidence, have the exposure they need.
        daily[f"__num_{rate_name}"] = joined.set_index(["asset_id", "date"]).loc[
            pd.MultiIndex.from_frame(daily[["asset_id", "date"]]), "_num"].to_numpy()
        daily[f"__den_{rate_name}"] = daily[denominator_col]

    # §9.3 / §16: the two exit classes that mean the device ended us, as one rate.
    bg_cols = [c for c in BACKGROUND_TERMINATION_REASONS if c in daily.columns]
    if bg_cols:
        bg_total = daily[bg_cols].sum(axis=1, min_count=1)
        daily["background_termination_rate"] = bg_total / daily["sessions"].replace(0, np.nan)
        daily["__num_background_termination_rate"] = bg_total
        daily["__den_background_termination_rate"] = daily["sessions"]

    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values(["asset_id", "date"]).reset_index(drop=True)

    daily = _apply_shrinkage(daily, telemetry, master)

    # Drop the scratch numerator/denominator columns - they have served their
    # purpose and would otherwise travel into every parquet downstream.
    daily = daily.drop(columns=[c for c in daily.columns if c.startswith("__")])
    return daily


def _apply_shrinkage(
    daily: pd.DataFrame, telemetry: pd.DataFrame, master: pd.DataFrame | None
) -> pd.DataFrame:
    """§19.3's empirical-Bayes shrinkage, per platform.

    The prior is the platform's own pooled rate across the whole frame, not the
    whole fleet's: an iOS cohort and an Android cohort do not share a crash
    rate, and shrinking one toward the other's mean would import a difference
    that is about the operating system rather than about the cohort.
    """
    platform_by_asset = (
        master.set_index("asset_id")["platform"]
        if master is not None and not master.empty and "platform" in master.columns
        else pd.Series(dtype=object)
    )
    platform = daily["asset_id"].map(platform_by_asset).fillna("UNKNOWN")

    for rate_name in SHRUNK_RATES:
        num_col, den_col = f"__num_{rate_name}", f"__den_{rate_name}"
        if rate_name not in daily.columns or num_col not in daily.columns:
            continue
        daily[f"{rate_name}_raw"] = daily[rate_name]
        shrunk = pd.Series(np.nan, index=daily.index, dtype=float)
        for plat, idx in daily.groupby(platform, observed=True).groups.items():
            rows = daily.loc[idx]
            prior = exposure_weighted_rate(rows[num_col], rows[den_col])
            shrunk.loc[idx] = shrink_rate(rows[num_col], rows[den_col], prior, SHRINK_PRIOR_SESSIONS)
        daily[rate_name] = shrunk
    return daily


def build_app_version_attribution(
    telemetry: pd.DataFrame, window_start: pd.Timestamp
) -> pd.DataFrame:
    """§20's attributed_version, per cohort, over the scoring window.

    Defined as the release in effect at the END of the window rather than the
    window's majority release. During a staged rollout the majority only flips
    partway through, so a majority definition names the release being replaced -
    the opposite of the one a RELEASE_ROLLBACK recommendation has to name.
    `version_changed_in_window` is what makes the attribution meaningful: a
    cohort that has been on one release all along has a version, but not an
    explanation.

    KNOWN LIMITATION. §19.2 defines attributed_version as the release in effect
    when the deviation BEGAN. This implements "a release changed inside the
    window, and here it is", which is weaker: a degradation that merely
    coincides with a rollout is attributed to it. On the current demo dataset
    that produces exactly one such attribution - a Bluetooth cohort whose
    degradation is environmental but which happened to take the new build - and
    the recommendation it drives (roll back first, then investigate) is a
    defensible first action rather than a harmful one. Closing the gap means
    comparing the deviation's onset against the rollout timestamp, which needs
    a change-point on the daily series rather than a window-end lookup.
    """
    window = telemetry[telemetry["timestamp"] >= window_start]
    if window.empty:
        return pd.DataFrame(columns=["asset_id", "attributed_version", "version_changed_in_window"])
    ordered = window.sort_values("timestamp")
    grouped = ordered.groupby("asset_id", observed=True)
    out = pd.DataFrame({
        "asset_id": list(grouped.groups.keys()),
        "attributed_version": grouped["app_version"].last().astype(str).to_numpy(),
        "window_start_version": grouped["app_version"].first().astype(str).to_numpy(),
    })
    out["version_changed_in_window"] = out["attributed_version"] != out["window_start_version"]
    return out.drop(columns=["window_start_version"])


def build_app_exit_attribution(
    exit_events: pd.DataFrame, window_start: pd.Timestamp
) -> pd.DataFrame:
    """The screen and station an abnormal termination concentrates on (§8).

    This is the one thing the exit table gives that the rollups cannot, and it
    is what turns §22's CODE_FIX from "fix the memory leak" into a defect that
    names a screen. Only ABNORMAL exits count - a user closing the app on the
    home screen says nothing about where it breaks.
    """
    abnormal = exit_events[~exit_events["exit_reason"].isin(["NORMAL", "USER_REQUESTED"])]
    window = abnormal[abnormal["timestamp"] >= window_start]
    if window.empty:
        return pd.DataFrame(columns=["asset_id", "top_exit_screen", "top_exit_reason", "affected_station_ids"])

    def _mode(series: pd.Series):
        counts = series.dropna().value_counts()
        return counts.index[0] if len(counts) else None

    grouped = window.groupby("asset_id", observed=True)
    out = pd.DataFrame({
        "asset_id": list(grouped.groups.keys()),
        "top_exit_screen": [_mode(g["screen_name"]) for _, g in grouped],
        "top_exit_reason": [_mode(g["exit_reason"]) for _, g in grouped],
        # §23's join, the software half: the stations whose swap sessions this
        # cohort's terminations were touching. Reported as correlation only -
        # see ai/engines/app_risk.py.
        "affected_station_ids": [
            "; ".join(sorted(set(g.loc[g["ble_session_active"] == True, "station_id"].dropna().astype(str))))  # noqa: E712
            or None
            for _, g in grouped
        ],
    })
    return out
