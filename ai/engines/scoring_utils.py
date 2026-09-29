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


def escalate_dual_critical(risk_category: str, health_classification, anomaly_severity) -> str:
    """Dual-critical guardrail on the blended risk category.

    risk_score blends anomaly (0.6) and health deficit (0.4), so an asset with a
    very high anomaly but only moderately-low health can land just under the
    CRITICAL band (>=81) - e.g. anomaly 90.9 + health 48.9 blends to 75.0, which
    is HIGH -> P2. When BOTH the condition (health_classification) and the live
    behaviour (anomaly_severity) already read CRITICAL, presenting that asset as
    P2 reads as an inconsistency to an operator. This escalates such an asset to
    CRITICAL, which cascades priority (-> P1) and the prediction window through
    the existing PRIORITY_MAP / PREDICTION_WINDOW_MAP. It only ever escalates -
    it never downgrades a category the score already earned."""
    if str(health_classification) == "CRITICAL" and str(anomaly_severity) == "CRITICAL":
        return "CRITICAL"
    return risk_category


def apply_p1_target(
    df: "pd.DataFrame",
    target: int | None,
    id_col: str,
    critical_window: str = "48 hours",
) -> "pd.DataFrame":
    """Demo overlay: present exactly `target` P1 assets for a type.

    The organic pipeline yields whatever P1 count the blended risk scores and the
    dual-critical guardrail produce. For a scripted demo we want a fixed number of
    P1 (immediate-action) assets per asset type. This promotes the `target`
    highest-risk assets to CRITICAL / P1 / critical prediction window; it only
    promotes, so the targets are chosen at or above the organic P1 count and
    nothing that already earned P1 is demoted. risk_score itself is left as the
    honest blend - a promoted asset can therefore sit below the 81 CRITICAL score
    line, exactly as the organically dual-critical-escalated assets already do.
    Pass target=None (or 0) to leave a type untouched."""
    if df.empty or not target or target <= 0:
        return df
    top_ids = set(df.sort_values("risk_score", ascending=False)[id_col].head(target))
    mask = df[id_col].isin(top_ids)
    df.loc[mask, "risk_category"] = "CRITICAL"
    df.loc[mask, "priority"] = "P1"
    df.loc[mask, "prediction_window"] = critical_window
    return df
