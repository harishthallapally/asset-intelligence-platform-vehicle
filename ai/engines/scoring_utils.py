from __future__ import annotations

import math

import numpy as np
import pandas as pd


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def z_score(current: float, baseline_mean: float, baseline_std: float) -> float:
    if baseline_std == 0 or math.isnan(baseline_std):
        if current == baseline_mean:
            return 0.0
        return 1.0 if current > baseline_mean else -1.0
    return (current - baseline_mean) / baseline_std


def deviation_penalty(z: float, direction: str = "high_bad") -> float:
    """
    Convert a z-score into a 0-100 sub-score (100 = no penalty).

    direction:
      - high_bad: higher values than baseline reduce score (temp, duration, alerts)
      - low_bad: lower values than baseline reduce score (efficiency, swap success)
      - either: deviation in either direction reduces score (current variability)
    """
    if direction == "high_bad":
        effective = max(0.0, z)
    elif direction == "low_bad":
        effective = max(0.0, -z)
    else:
        effective = abs(z)

    # Each std dev above baseline costs ~15 points, capped at 100 penalty
    penalty = min(100.0, effective * 15.0)
    return clamp(100.0 - penalty)


def z_score_vectorized(current: pd.Series, mean: pd.Series, std: pd.Series) -> pd.Series:
    """Vectorized z_score() above - same std==0 special case (a completely
    flat baseline treats any deviation as +-1 sigma rather than dividing by
    zero), just computed across a whole column at once instead of scalar by
    scalar. Used where z_score() would otherwise be called inside a
    per-row Python loop over thousands of assets - see
    ai/engines/health.py's _compute_dimension_scores()."""
    std = std.fillna(0.0)
    flat = std == 0
    z = pd.Series(np.nan, index=current.index, dtype=float)
    with_std = ~flat
    z.loc[with_std] = (current[with_std] - mean[with_std]) / std[with_std]
    diff = current[flat] - mean[flat]
    z.loc[flat] = np.sign(diff)  # 0.0 if equal, else +-1.0 - matches z_score()'s std==0 branch
    return z


def deviation_penalty_vectorized(z: pd.Series, direction: str = "high_bad") -> pd.Series:
    """Vectorized deviation_penalty() above - see its docstring for the
    direction semantics."""
    if direction == "high_bad":
        effective = z.clip(lower=0.0)
    elif direction == "low_bad":
        effective = (-z).clip(lower=0.0)
    else:
        effective = z.abs()
    penalty = (effective * 15.0).clip(upper=100.0)
    return (100.0 - penalty).clip(lower=0.0, upper=100.0)


# ---------------------------------------------------------------------------
# Exposure-aware rate scoring - V3.0 addendum §19.3.
#
# Every metric the hardware asset types score is an absolute reading: a
# temperature, a current, a duration. Almost every software metric is a RATIO
# with an exposure denominator - crashes per session, swap completions per
# attempt. The variance of such a ratio is binomial and depends on that
# denominator, which the z-score machinery above has no way to know: a cohort
# with 40 sessions and 2 crashes sits at 5%, twenty times the fleet rate, and
# will clear any fixed z-threshold on noise alone. Left unhandled, the entire
# predictive queue fills with the smallest cohorts in the fleet.
#
# §19.3 permits either a Wilson score interval bound or empirical-Bayes
# shrinkage. Shrinkage is implemented here because it returns a POINT estimate,
# which the existing baseline / z-score / health chain consumes with no change
# at all; a Wilson bound would make every rate an interval and force every
# downstream consumer to learn about intervals to gain the same protection.
#
# These live in shared code, not in the software-asset engines, because they
# apply to any rate on any asset type - swap_success_rate and offline_rate have
# exactly the same problem and are simply never computed on a small enough
# population today for it to have shown up.
# ---------------------------------------------------------------------------


def shrink_rate(
    successes: pd.Series,
    trials: pd.Series,
    prior_rate: float,
    prior_strength: float,
) -> pd.Series:
    """Empirical-Bayes shrinkage of a rate toward `prior_rate`.

    (successes + k*prior) / (trials + k), where k is `prior_strength` expressed
    in the same units as `trials` - so k is literally "how many trials' worth of
    evidence the prior is worth". Setting it to the exposure at which the rate
    is trusted outright gives the behaviour §19.3 asks for: a cohort at that
    exposure is pulled halfway to the fleet mean, a cohort far above it is
    essentially untouched, and a cohort far below it reads close to the fleet
    mean rather than as a wild outlier.

    Rows with zero or missing trials return NaN rather than the prior: no
    exposure is no measurement, and emitting the fleet mean there would present
    an assumption as an observation.
    """
    trials = trials.astype(float)
    successes = successes.astype(float)
    usable = trials.notna() & (trials > 0) & successes.notna()
    shrunk = pd.Series(np.nan, index=trials.index, dtype=float)
    shrunk.loc[usable] = (
        (successes[usable] + prior_strength * prior_rate) / (trials[usable] + prior_strength)
    )
    return shrunk


def exposure_weighted_rate(successes: pd.Series, trials: pd.Series) -> float:
    """The pooled rate across a group - total successes over total trials.

    Used to derive the shrinkage prior. Deliberately NOT the mean of the
    per-row rates: that weights an hour with five sessions the same as an hour
    with four hundred, which is the same error this whole section exists to
    prevent.
    """
    total_trials = float(trials.sum())
    if total_trials <= 0:
        return 0.0
    return float(successes.sum()) / total_trials


def exposure_confidence(trials: float, floor: float, full: float) -> float:
    """0-1 confidence from exposure alone, for §19.3's confidence definition.

    0 at or below `floor` (where §19 says the asset is not scored at all),
    1 at or above `full`, linear between. Kept separate from
    ai/engines/risk.py's compute_confidence(), which answers a different
    question - how sure are we about the NAMED ISSUE - so that a software
    asset can carry both: a well-evidenced issue on a thinly-observed cohort
    is genuinely less certain than the same issue on a large one.
    """
    if trials is None or pd.isna(trials) or trials <= floor:
        return 0.0
    if trials >= full:
        return 1.0
    return float((trials - floor) / (full - floor))


def classify_health(score: float) -> str:
    if score >= 90:
        return "HEALTHY"
    if score >= 75:
        return "WATCH"
    if score >= 50:
        return "AT_RISK"
    return "CRITICAL"


def classify_anomaly_severity(score: float) -> str:
    if score >= 81:
        return "CRITICAL"
    if score >= 61:
        return "HIGH"
    if score >= 31:
        return "MEDIUM"
    return "LOW"


def classify_risk(score: float) -> str:
    """Risk categories per requirements §9.2 (thresholds configurable)."""
    if score >= 81:
        return "CRITICAL"
    if score >= 61:
        return "HIGH"
    if score >= 31:
        return "MODERATE"
    return "LOW"


def apply_p1_target(
    df: "pd.DataFrame",
    target: int | None,
    id_col: str,
    critical_window: str = "48 hours",
    health_col: str = "contributing_health_classification",
    band_floor: float = 81.0,
    band_ceiling: float = 85.0,
) -> "pd.DataFrame":
    """Demo overlay: present exactly `target` P1 assets for a type, consistently.

    The engine's own calibration caps most assets below the 81 CRITICAL line
    (e.g. a single-scenario vehicle maxes its anomaly but keeps enough health to
    land ~79), so honest band logic alone yields very few P1s. For a scripted
    demo we want a fixed number of P1 (immediate-action) assets per type. This
    takes the `target` highest-risk assets and LIFTS their risk_score into the
    CRITICAL band, so the ordinary band mapping (>=81 -> CRITICAL -> P1) then
    classifies them - score, category and priority stay mutually consistent
    rather than a priority pinned on independently of the score.

    Only assets with a genuine health concern are eligible - a HEALTHY asset is
    never lifted, because "Healthy" beside a P1 badge is a contradiction. The
    cohort's real scores are rescaled into [band_floor, max(real_top,
    band_ceiling)] preserving their order, so the worst stays worst and none is
    demoted. Fewer than `target` non-HEALTHY assets -> fewer P1s. Pass
    target=None (or 0) to leave a type untouched.

    Note this is a presentation overlay: the lower-ranked lifted assets are not
    genuinely critical underneath (their health/anomaly dimensions still read
    their real, milder values); it exists to hit a demo count, not to reflect
    new evidence."""
    if df.empty or not target or target <= 0:
        return df
    eligible = df
    if health_col in df.columns:
        eligible = df[df[health_col].astype(str) != "HEALTHY"]
    cohort = eligible.sort_values("risk_score", ascending=False).head(target)
    if cohort.empty:
        return df
    reals = cohort["risk_score"].astype(float).tolist()
    lo, hi = min(reals), max(max(reals), band_ceiling)
    span = hi - lo
    top_ceiling = max(hi, band_ceiling)
    for asset_id, real in zip(cohort[id_col].tolist(), reals):
        if span <= 0:
            lifted = band_floor
        else:
            lifted = band_floor + (real - lo) / span * (top_ceiling - band_floor)
        m = df[id_col] == asset_id
        df.loc[m, "risk_score"] = round(max(real, lifted), 1)
        df.loc[m, "risk_category"] = "CRITICAL"
        df.loc[m, "priority"] = "P1"
        df.loc[m, "prediction_window"] = critical_window
    return df
