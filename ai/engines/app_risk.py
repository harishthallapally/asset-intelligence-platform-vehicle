"""
POC-05 equivalent at software-cohort granularity, and the software half of
§20's common risk engine.

Same rule-based design as every other asset type: risk_score is a weighted
combination of anomaly score and health deficit, and the LLM never computes it
(V1.0 §14). Weights, priority map, prediction-window map and guardrail note are
imported from ai/engines/risk.py rather than redefined - none of them are
asset-type-specific, which is §20's point that the risk engine works ACROSS
asset types.

What is software-specific:

  - the failure vocabulary (§12-§16's five scenarios);
  - `attributed_version` (§20), the release a regression is pinned to;
  - `affected_station_ids` (§23), the software half of cross-asset correlation;
  - a confidence term that folds in exposure and platform observability (§19.3).

PREDICTION WINDOWS are shorter than hardware's. ai/engines/risk.py's
PREDICTION_WINDOW_MAP is reused for consistency of SHAPE, but the per-category
windows in §11 (24-72h) are tighter than a charger's, because software failure
modes propagate across a cohort in hours rather than weeks. Where a scenario
names its own window, it wins over the band's generic one.

ON CAUSATION. `affected_station_ids` reports co-occurrence over a stated
window. §23 is explicit that this must never be presented as proven causation,
and nothing here upgrades it: the field names stations whose swap sessions this
cohort's terminations were touching, and the recommendation that follows asks a
human to correlate, not a system to conclude.
"""

from __future__ import annotations

import pandas as pd

from ai.engines.app_health import EXPOSURE_FLOOR, FULL_CONFIDENCE_EXPOSURE, NOT_SCORED
from ai.engines.risk import (
    PRIORITY_MAP,
    RISK_NOTE,
    RISK_WEIGHTS,
    compute_confidence,
    count_detected_signals,
)
from ai.engines.scoring_utils import apply_p1_target, classify_risk, clamp, exposure_confidence
from ai.engines.signal_text import signal_subject

# Demo overlay: genuine P1 count for software assets. See apply_p1_target().
P1_TARGET = 5

# Scenario -> the health dimensions that evidence it. A secondary dimension at
# lower weight wherever §12-§16's own pattern lists a symptom living in another
# dimension: APP-01's pattern ends in terminations (stability), APP-02's
# blocking ends in ANRs (stability), and APP-03's Bluetooth failure shows up as
# abandoned swaps (operational).
CATEGORY_DIMENSION_WEIGHTS: dict[str, dict[str, float]] = {
    "memory_oom": {"resources": 0.7, "stability": 0.3},
    "anr_blocking": {"performance": 0.7, "stability": 0.3},
    "ble_degradation": {"peripheral": 0.8, "operational": 0.2},
    "api_degradation": {"network": 1.0},
    "device_pressure": {"operational": 0.6, "resources": 0.4},
}

# §12-§16's "Likely issue" wording, kept verbatim so what the dashboard and the
# Copilot show matches what the requirement says they should show.
CATEGORY_LABELS = {
    "memory_oom": "Application memory growth / out-of-memory termination risk",
    "anr_blocking": "Application unresponsiveness / ANR risk",
    "ble_degradation": "Bluetooth peripheral session degradation affecting swap completion",
    "api_degradation": "Backend or API degradation affecting application operations",
    "device_pressure": "Device-level resource contention external to the application",
}

CATEGORY_SCENARIO_IDS = {
    "memory_oom": "APP-01",
    "anr_blocking": "APP-02",
    "ble_degradation": "APP-03",
    "api_degradation": "APP-04",
    "device_pressure": "APP-05",
}

# §11's per-scenario windows, which are tighter than the generic band windows.
CATEGORY_PREDICTION_WINDOW = {
    "memory_oom": "48-72 hours",
    "anr_blocking": "24-48 hours",
    "ble_degradation": "24-72 hours",
    "api_degradation": "24 hours",
    "device_pressure": "72 hours",
}

MIN_CATEGORY_DEFICIT = 5.0

# Anomaly labels (ai/engines/app_anomaly.py) that are unambiguous evidence for
# exactly one scenario. The two memory labels are the load-bearing pair: they
# are what separates "the application grew" from "the device shrank", which is
# §16's stated discriminator and the one distinction the dimension scores
# cannot make on their own, because both land in `resources`.
#
# Shared symptoms are deliberately absent. "Crash rate increasing" fires under
# APP-01, APP-02 and APP-05 alike; forcing it onto one category here would
# manufacture an attribution the evidence does not support, so it is left to
# dimension weighting.
UNAMBIGUOUS_SIGNAL_CATEGORY = {
    "Application memory footprint increasing": "memory_oom",
    "Out-of-memory terminations increasing": "memory_oom",
    "Main thread blocking increasing": "anr_blocking",
    "ANR rate increasing": "anr_blocking",
    "Frozen frames increasing": "anr_blocking",
    "Hang time increasing": "anr_blocking",
    "Bluetooth connect success declining": "ble_degradation",
    "Bluetooth GATT errors increasing": "ble_degradation",
    "Bluetooth connect latency increasing": "ble_degradation",
    "API error rate increasing": "api_degradation",
    "API latency increasing": "api_degradation",
    "API timeouts increasing": "api_degradation",
    "Device memory pressure increasing": "device_pressure",
    "Background terminations increasing": "device_pressure",
    "Device available memory declining": "device_pressure",
}
UNAMBIGUOUS_SIGNAL_BOOST = 25.0

# §9.2: an iOS cohort cannot report ANRs, per-event memory state at termination,
# or background-restriction state. Its evidence base for naming an issue is
# genuinely narrower, and §17 says that shortfall is carried by confidence
# rather than by the score. This is that factor, applied once.
OBSERVABILITY_FACTOR = {"ANDROID": 1.0, "IOS": 0.85}


def compute_likely_issue(health_row: pd.Series, detected_signals: str = "") -> dict:
    dimensions = ("stability", "performance", "resources", "network", "peripheral", "operational")
    deficits = {
        dimension: max(0.0, 100.0 - health_row.get(f"{dimension}_score", 100.0))
        for dimension in dimensions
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
            "likely_issue": "No dominant issue identified - cohort within normal operating envelope",
            "likely_issue_signal_share": 0.0,
            "scenario_id": None,
        }

    return {
        "likely_issue_code": best_category,
        "likely_issue": CATEGORY_LABELS[best_category],
        "likely_issue_signal_share": round(best_score / total, 2) if total > 0 else 0.0,
        "scenario_id": CATEGORY_SCENARIO_IDS[best_category],
    }


def compute_app_predictive_risk(
    health_scores: pd.DataFrame,
    anomaly_scores: pd.DataFrame,
    scoring_features: pd.DataFrame | None = None,
    weights: dict[str, float] = RISK_WEIGHTS,
) -> pd.DataFrame:
    # NOT_SCORED cohorts are excluded here rather than carried through with a
    # null risk: an asset the platform cannot observe has no risk estimate to
    # report, and leaving it in the frame would put it back into the ranked
    # queue that §19.3's floor exists to keep it out of. The health table still
    # lists it, which is where the Command Center reads the count from (§24).
    scorable = health_scores[health_scores["classification"] != NOT_SCORED]

    merged = scorable.merge(
        anomaly_scores[["asset_id", "anomaly_score", "severity", "detected_signals"]],
        on="asset_id",
        how="inner",
        suffixes=("", "_anomaly"),
    )

    context = (
        scoring_features.set_index("asset_id")
        if scoring_features is not None and not scoring_features.empty
        else pd.DataFrame()
    )

    def ctx(asset_id: str, column: str, default=None):
        if context.empty or column not in context.columns or asset_id not in context.index:
            return default
        value = context.at[asset_id, column]
        return default if pd.isna(value) else value

    records: list[dict] = []
    for _, row in merged.iterrows():
        asset_id = row["asset_id"]
        health_deficit = 100.0 - row["health_score"]
        risk_score = clamp(
            weights["anomaly"] * row["anomaly_score"] + weights["health_deficit"] * health_deficit
        )
        risk_category = classify_risk(risk_score)

        if risk_category == "LOW":
            issue = {
                "likely_issue_code": None,
                "likely_issue": "No significant risk identified",
                "likely_issue_signal_share": 0.0,
                "scenario_id": None,
            }
        else:
            issue = compute_likely_issue(row, row["detected_signals"])

        confidence = compute_confidence(
            issue["likely_issue_signal_share"], count_detected_signals(row["detected_signals"])
        )
        # §19.3: for a software asset, confidence is primarily a function of
        # exposure and secondarily of platform observability. Both scale the
        # issue-confidence the shared engine already computed rather than
        # replacing it - a well-evidenced issue on a thinly-observed cohort is
        # a weaker claim than the same issue on a large one, but it is still
        # the same issue. Exposure scales between half and full rather than
        # down to zero, because a cohort below the floor was already excluded.
        window_sessions = row.get("window_sessions")
        exp = exposure_confidence(window_sessions, EXPOSURE_FLOOR, FULL_CONFIDENCE_EXPOSURE)
        observability = OBSERVABILITY_FACTOR.get(str(ctx(asset_id, "platform", "ANDROID")), 1.0)
        if confidence["confidence_band"] != "NOT_APPLICABLE":
            confidence = {
                "confidence": round(confidence["confidence"] * (0.5 + 0.5 * exp) * observability, 2),
                "confidence_band": confidence["confidence_band"],
            }

        issue_code = issue["likely_issue_code"]
        # §23's software half. Only reported for the scenario it is evidence
        # for: a memory regression that happens to co-occur with a station is
        # not evidence about that station.
        affected = ctx(asset_id, "affected_station_ids") if issue_code == "ble_degradation" else None

        records.append(
            {
                "asset_id": asset_id,
                "risk_score": round(risk_score, 1),
                "risk_category": risk_category,
                "priority": PRIORITY_MAP[risk_category],
                "prediction_window": CATEGORY_PREDICTION_WINDOW.get(
                    issue_code, "No immediate risk - continue monitoring"
                ),
                **issue,
                **confidence,
                # §20's software-specific output. Only meaningful when the
                # release actually changed inside the window - a cohort that
                # has been on one build all along has a version, not a cause.
                "attributed_version": (
                    ctx(asset_id, "attributed_version") if ctx(asset_id, "version_changed_in_window") else None
                ),
                "current_version": ctx(asset_id, "attributed_version"),
                "affected_station_ids": affected,
                "window_sessions": window_sessions,
                "exposure_confidence": round(exp, 2),
                "platform": ctx(asset_id, "platform"),
                "device_class": ctx(asset_id, "device_class"),
                "top_exit_screen": ctx(asset_id, "top_exit_screen"),
                "top_exit_reason": ctx(asset_id, "top_exit_reason"),
                "contributing_health_score": row["health_score"],
                "contributing_health_classification": row["classification"],
                "contributing_anomaly_score": row["anomaly_score"],
                "contributing_anomaly_severity": row["severity"],
                "detected_signals": row["detected_signals"],
                "risk_note": RISK_NOTE,
                "scored_at": row.get("scored_at"),
            }
        )

    if not records:
        return pd.DataFrame()

    result = pd.DataFrame(records).sort_values("risk_score", ascending=False).reset_index(drop=True)
    return apply_p1_target(result, P1_TARGET, id_col="asset_id", critical_window="24-48 hours")
