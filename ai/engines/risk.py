"""
POC-05 — Predictive Risk Engine.

Turns the health score (POC-03) and anomaly score (POC-04) into a forward-
looking risk %, a prediction window, a likely-issue category, and a field
priority. Deliberately rule-based, not a black-box model: every output here
must be traceable back to the health/anomaly engines that fed it, because the
Copilot (POC-08) is only allowed to *explain* this result, never compute its
own version of it.

POC constraint (§9.3): this is an early-warning risk estimate, not a
confirmed-failure prediction. `risk_note` on every row exists so that
wording carries through to the API and the Copilot verbatim instead of being
softened/forgotten downstream.
"""

from __future__ import annotations

import pandas as pd

from ai.engines.scoring_utils import clamp, classify_risk, escalate_dual_critical
from ai.engines.signal_text import signal_subject

# risk_score = RISK_WEIGHTS.anomaly * anomaly_score + RISK_WEIGHTS.health_deficit * (100 - health_score)
# anomaly_score already folds in both current-state deviation AND recent
# trend/velocity (see ai/engines/anomaly.py), so it gets the larger weight;
# health_score anchors the estimate to the asset's overall condition so a
# single-day spike on an otherwise healthy asset doesn't spike risk alone.
RISK_WEIGHTS = {
    "anomaly": 0.6,
    "health_deficit": 0.4,
}

PRIORITY_MAP = {
    "CRITICAL": "P1",
    "HIGH": "P2",
    "MODERATE": "P3",
    "LOW": "P4",
}

# Static per-band window for POC scope. See module docstring/README for the
# option to refine this using per-category trend velocity later.
PREDICTION_WINDOW_MAP = {
    "CRITICAL": "48 hours",
    "HIGH": "72 hours",
    "MODERATE": "7 days",
    "LOW": "No immediate risk - continue monitoring",
}

RISK_NOTE = (
    "Predictive risk / early warning estimate based on current health and anomaly "
    "signals. This is not a confirmed failure prediction."
)

# Maps POC-02's four failure scenarios to the health-engine dimensions that
# best evidence them. Electrical (current fluctuation) is a shared signal
# between cooling and charging per §6.1/§6.2, so it contributes to both at
# a lower weight rather than owning a category of its own.
CATEGORY_DIMENSION_WEIGHTS: dict[str, dict[str, float]] = {
    "cooling": {"temperature": 0.7, "electrical": 0.3},
    "charging": {"charging": 0.7, "electrical": 0.3},
    "connectivity": {"connectivity": 1.0},
    "station_performance": {"operational": 1.0},
}

CATEGORY_LABELS = {
    "cooling": "Cooling subsystem degradation",
    "charging": "Charging subsystem degradation",
    "connectivity": "Connectivity degrading",
    "station_performance": "Station performance degradation",
}

# Below this combined deficit, no single subsystem stands out enough to name.
MIN_CATEGORY_DEFICIT = 5.0

# Anomaly-engine signal labels (ai/engines/anomaly.py ANOMALY_CHECKS) that are
# unambiguous evidence for exactly one POC-02 category. Several signals (e.g.
# "Charging duration increasing") are genuine shared symptoms across multiple
# scenarios per requirements §6.1/§6.2 and are deliberately left out here —
# dimension-deficit weighting handles those. This boost exists because the
# *dimension* score can be diluted by an unrelated metric in the same
# dimension (e.g. temperature dimension = charger + battery temperature; a
# charger-only spike is diluted by an untouched battery reading), while the
# per-metric anomaly signal is not.
UNAMBIGUOUS_SIGNAL_CATEGORY = {
    "Temperature increasing": "cooling",
    "Charging efficiency decreasing": "charging",
    "Connectivity degrading": "connectivity",
    "Swap success declining": "station_performance",
}
UNAMBIGUOUS_SIGNAL_BOOST = 25.0


# §13 lists `confidence` as a required output of the common risk engine, for
# every asset type. It answers "how sure are we about the NAMED ISSUE", not
# "how sure are we that this asset is at risk" - the risk score already
# carries the latter, and conflating them would let a confidently-scored
# asset with an ambiguous cause read as uncertain overall.
#
# Two inputs, both already computed:
#   - concentration: likely_issue_signal_share, the fraction of total
#     cross-category deficit pointing at the winning category. One subsystem
#     clearly implicated scores near 1; evidence spread evenly across four
#     categories scores near 0.25.
#   - corroboration: how many independent anomaly signals fired. One metric
#     drifting is a weaker basis for naming a subsystem than three agreeing,
#     even when the deficit is equally concentrated.
#
# This is a proportion of RULE INPUTS, not a statistical confidence interval,
# and nothing downstream (API, Copilot) may present it as a probability -
# same caution the codebase already applies to likely_issue_signal_share.
CONFIDENCE_FULL_CORROBORATION_SIGNALS = 3
CONFIDENCE_BANDS = ((0.70, "HIGH"), (0.45, "MEDIUM"))


def compute_confidence(signal_share: float, signal_count: int) -> dict:
    """`confidence` (0-1) and `confidence_band` for a named likely issue.

    Returns 0 / "NOT_APPLICABLE" when no issue was named - an unnamed issue
    has no confidence to report, and emitting LOW there would imply a weak
    finding rather than no finding."""
    if not signal_share:
        return {"confidence": 0.0, "confidence_band": "NOT_APPLICABLE"}

    corroboration = min(1.0, signal_count / CONFIDENCE_FULL_CORROBORATION_SIGNALS)
    # Corroboration scales concentration between half and full rather than
    # gating it: a single strong signal should still be able to name a
    # subsystem, just less confidently than three agreeing ones.
    confidence = float(signal_share) * (0.5 + 0.5 * corroboration)

    band = "LOW"
    for threshold, name in CONFIDENCE_BANDS:
        if confidence >= threshold:
            band = name
            break
    return {"confidence": round(confidence, 2), "confidence_band": band}


def count_detected_signals(detected_signals: str | None) -> int:
    """Number of distinct anomaly signals in an engine's "; "-joined
    detected_signals string. The engines' own no-signal sentinels ("No
    anomalies detected" / "No significant deviations") count as zero."""
    if not detected_signals:
        return 0
    parts = [p.strip() for p in str(detected_signals).split(";")]
    return len([p for p in parts if p and not p.lower().startswith("no ")])


def compute_likely_issue(health_row: pd.Series, detected_signals: str = "") -> dict:
    """
    Pick the most-implicated POC-02 failure category from a health_scores
    row's per-dimension scores (plus a boost from any unambiguous anomaly
    signal). Returns the category key/label plus `likely_issue_signal_share`
    — the fraction of total cross-dimension deficit attributable to that
    category. This is a proportion of *rule inputs*, not a statistical
    confidence interval; keep it labeled as such so nothing downstream
    (API/Copilot) overstates certainty.
    """
    deficits = {
        "temperature": max(0.0, 100.0 - health_row.get("temperature_score", 100.0)),
        "charging": max(0.0, 100.0 - health_row.get("charging_score", 100.0)),
        "electrical": max(0.0, 100.0 - health_row.get("electrical_score", 100.0)),
        "connectivity": max(0.0, 100.0 - health_row.get("connectivity_score", 100.0)),
        "operational": max(0.0, 100.0 - health_row.get("operational_score", 100.0)),
    }

    category_scores = {
        category: sum(deficits[dim] * weight for dim, weight in weights.items())
        for category, weights in CATEGORY_DIMENSION_WEIGHTS.items()
    }

    signal_subjects = {signal_subject(s) for s in (detected_signals or "").split(";")}
    for label, category in UNAMBIGUOUS_SIGNAL_CATEGORY.items():
        if signal_subject(label) in signal_subjects:
            category_scores[category] += UNAMBIGUOUS_SIGNAL_BOOST

    total = sum(category_scores.values())
    best_category = max(category_scores, key=category_scores.get)
    best_score = category_scores[best_category]

    if best_score < MIN_CATEGORY_DEFICIT:
        return {
            "likely_issue_code": None,
            "likely_issue": "No dominant issue identified - asset within normal operating envelope",
            "likely_issue_signal_share": 0.0,
        }

    return {
        "likely_issue_code": best_category,
        "likely_issue": CATEGORY_LABELS[best_category],
        "likely_issue_signal_share": round(best_score / total, 2) if total > 0 else 0.0,
    }


def compute_predictive_risk(
    health_scores: pd.DataFrame,
    anomaly_scores: pd.DataFrame,
    weights: dict[str, float] = RISK_WEIGHTS,
) -> pd.DataFrame:
    merged = health_scores.merge(
        anomaly_scores[["asset_id", "anomaly_score", "severity", "detected_signals"]],
        on="asset_id",
        how="inner",
        suffixes=("", "_anomaly"),
    )

    records: list[dict] = []
    for _, row in merged.iterrows():
        health_deficit = 100.0 - row["health_score"]
        risk_score = clamp(
            weights["anomaly"] * row["anomaly_score"] + weights["health_deficit"] * health_deficit
        )
        risk_category = classify_risk(risk_score)
        risk_category = escalate_dual_critical(risk_category, row["classification"], row["severity"])
        if risk_category == "LOW":
            # Don't name a specific subsystem off noise-level deviations —
            # naming one here would be false precision on an asset that
            # isn't actually at risk.
            issue = {
                "likely_issue_code": None,
                "likely_issue": "No significant risk identified",
                "likely_issue_signal_share": 0.0,
            }
        else:
            issue = compute_likely_issue(row, row["detected_signals"])

        records.append(
            {
                "asset_id": row["asset_id"],
                "risk_score": round(risk_score, 1),
                "risk_category": risk_category,
                "priority": PRIORITY_MAP[risk_category],
                "prediction_window": PREDICTION_WINDOW_MAP[risk_category],
                **issue,
                **compute_confidence(
                    issue["likely_issue_signal_share"], count_detected_signals(row["detected_signals"])
                ),
                "contributing_health_score": row["health_score"],
                "contributing_health_classification": row["classification"],
                "contributing_anomaly_score": row["anomaly_score"],
                "contributing_anomaly_severity": row["severity"],
                "detected_signals": row["detected_signals"],
                "risk_note": RISK_NOTE,
                "scored_at": row.get("scored_at"),
            }
        )

    return pd.DataFrame(records).sort_values("risk_score", ascending=False).reset_index(drop=True)
