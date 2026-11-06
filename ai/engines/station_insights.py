"""
Station "AI Insights" - the non-telemetry findings, collected per station and
folded into an operational priority.

Every other engine here scores a station from its own telemetry. Four of the
views built on top of that are NOT telemetry findings, and until now they only
existed as fleet-wide lists on /operations/*, invisible on a station's own
page:

    maintenance_due       basis=service_schedule     (calendar)
    seasonal_recurrence   basis=incident_history     (years of work orders)
    frequent_failure      basis=incident_history     (failure rate)
    regional_connectivity basis=live_telemetry       (a grouping, not a station)
    seasonal_climate      basis=seasonal_projection  (location climate norms)

This module gathers them for one station and answers the question the station
page actually needs: given all of this, how urgently should someone go?

WHY THE TELEMETRY SCORE IS LEFT ALONE
------------------------------------
risk_score / risk_category / priority stay exactly as ai/engines/station_risk.py
computed them. Folding a calendar or a work-order log into a score whose whole
definition is "0.6*anomaly + 0.4*health_deficit over the last 7 days" would
make that number mean something different per station, and silently break the
guarantee that every `basis` on this platform is traceable.

Instead the overlay is reported alongside, as `composite_*` fields. A reader
can always see both: what the telemetry says, and what the telemetry plus the
record says. QIS007 Kolkata is the case that motivates this - genuinely
HEALTHY on every live signal, and 68 days past its service date.

THE UPLIFT MODEL
----------------
Two mechanisms, because points alone are not enough:

  1. Points. HIGH +18, MODERATE +10, LOW +4, summed and capped at +25 total,
     so the overlay can lift a station about one band but can never dominate
     the telemetry score.

  2. A floor. One HIGH insight makes the composite at least MODERATE; two or
     more make it at least HIGH. Needed because a station sitting near zero
     telemetry risk cannot be lifted into a meaningful band by points alone -
     Kolkata at 11.9 + 18 = 29.9 still lands under the MODERATE line at 31,
     which would have left the headline maintenance case reading P4. A floor
     also says the right thing: an overdue service does not "add risk", it
     sets a limit on how relaxed we are willing to be.

Priority and prediction window are then derived from the composite category
through station_risk.py's OWN maps, never a second copy of those bands.
"""

from __future__ import annotations

from ai.engines.risk import PREDICTION_WINDOW_MAP, PRIORITY_MAP
from ai.engines.scoring_utils import classify_risk, clamp

SEVERITY_UPLIFT = {"HIGH": 18.0, "MODERATE": 10.0, "LOW": 4.0}
MAX_TOTAL_UPLIFT = 25.0

# Not every insight should move a DISPATCH priority. The composite bands are
# station_risk.py's operational ones - 48 hours / 72 hours / 7 days - so only a
# condition that is active now, or inside that horizon, belongs in the uplift.
# A long-range projection is shown on the page and contributes nothing.
#
# This is not a cosmetic tweak. Without it the winter climate projection - a
# planning signal 82 days out - lifted QIS017 Bhopal from HIGH/P2 to
# CRITICAL/P1, ranking it above the three stations that are actually failing
# right now, and pulled six more stations up a band for weather in December.
# `contributes_uplift` is set per insight by the builder below.

# Minimum composite category implied by the count of HIGH insights.
HIGH_COUNT_FLOOR = {1: "MODERATE", 2: "HIGH"}
CATEGORY_ORDER = ["LOW", "MODERATE", "HIGH", "CRITICAL"]

# A degraded REGION is a regional severity. A station that is itself still
# reporting carries less of that exposure than one that is dark, so its own
# insight is stepped down one band - otherwise every healthy station in a
# region with one outage escalates, which is exactly the false alarm the
# regional rollup was built to prevent.
REGIONAL_STEPDOWN = {"HIGH": "MODERATE", "MODERATE": "LOW", "LOW": "LOW"}

# Telemetry risk_category -> insight severity. CRITICAL and HIGH both map to
# HIGH because the insight severity scale only has three levels; the precise
# band is still carried in the headline.
TELEMETRY_SEVERITY = {"CRITICAL": "HIGH", "HIGH": "HIGH", "MODERATE": "MODERATE", "LOW": "LOW"}

MAINTENANCE_STATUS_LABELS = {
    "OVERDUE": "Maintenance overdue",
    "DUE_SOON": "Maintenance due soon",
    "ON_SCHEDULE": "Maintenance on schedule",
}

DIMENSION_LABELS = {
    "throughput": "swap throughput",
    "charging": "charging performance",
    "environment": "environment / HVAC",
    "reliability": "alert & fault reliability",
}

INSIGHT_CATEGORY_LABELS = {
    "telemetry_risk": "Live telemetry finding",
    # Status-dependent - see MAINTENANCE_STATUS_LABELS. A station that is due
    # in four days is not overdue, and a card titled "Maintenance overdue" on
    # one would be plainly wrong.
    "maintenance_due": "Maintenance due",
    "seasonal_recurrence": "Seasonal failure recurrence",
    "frequent_failure": "Frequent failure pattern",
    "regional_connectivity": "Regional connectivity degradation",
    "seasonal_climate": "Seasonal climate exposure",
}


def _max_category(a: str, b: str) -> str:
    return a if CATEGORY_ORDER.index(a) >= CATEGORY_ORDER.index(b) else b


def _telemetry_insight(telemetry: dict) -> dict:
    """The scoring engines' OWN finding, as an insight.

    Added because scoping this list to non-telemetry findings left the panel
    empty on exactly the stations that matter most: all three CRITICAL
    stations and both AT_RISK ones had nothing to show, since their problems
    are entirely telemetry-driven and lived only in detected_signals. A panel
    labelled "AI Insight" reading blank on the worst station in the fleet is
    worse than useless.

    contributes_uplift is always False - this IS the base risk score the
    overlay is applied to, so counting it again would double-count it.
    """
    category = telemetry.get("risk_category") or "LOW"
    severity = TELEMETRY_SEVERITY.get(category, "LOW")
    risk_score = telemetry.get("risk_score")
    health_score = telemetry.get("health_score")
    likely_issue = telemetry.get("likely_issue") or "No significant risk identified"

    dims = telemetry.get("dimension_scores") or {}
    scored = {k: v for k, v in dims.items() if v is not None}
    weakest = sorted(scored.items(), key=lambda kv: kv[1])[:2]
    weakest_text = (
        ", ".join(f"{DIMENSION_LABELS.get(k, k)} {v:.0f}/100" for k, v in weakest)
        if weakest
        else None
    )

    signals = telemetry.get("detected_signals") or []
    signal_text = "; ".join(signals[:3]) + (" ..." if len(signals) > 3 else "")

    detail_parts = []
    if health_score is not None:
        detail_parts.append(
            f"Health {health_score:.1f} ({telemetry.get('health_classification')}), "
            f"anomaly {telemetry.get('anomaly_score'):.1f} ({telemetry.get('anomaly_severity')})"
            if telemetry.get("anomaly_score") is not None
            else f"Health {health_score:.1f} ({telemetry.get('health_classification')})"
        )
    if weakest_text:
        detail_parts.append(f"Weakest dimensions: {weakest_text}")
    if signal_text:
        detail_parts.append(f"Signals: {signal_text}")

    checks = telemetry.get("suggested_checks") or []
    return {
        "category": "telemetry_risk",
        "label": INSIGHT_CATEGORY_LABELS["telemetry_risk"],
        "severity": severity,
        "basis": "telemetry",
        "contributes_uplift": False,
        "headline": (
            f"{likely_issue} - risk {risk_score:.1f} ({category}), {telemetry.get('prediction_window')}"
            if risk_score is not None
            else likely_issue
        ),
        "detail": ". ".join(detail_parts) or None,
        "recommended_action": checks[0] if checks else None,
        "note": telemetry.get("risk_note"),
    }


def build_station_insights(
    station_id: str,
    maintenance: dict | None = None,
    recurrences: list[dict] | None = None,
    regional: dict | None = None,
    station_online: bool = True,
    climate: dict | None = None,
    telemetry: dict | None = None,
) -> list[dict]:
    """Normalise every finding for one station into a single shape the station
    page can render without knowing where each came from. `telemetry` is the
    scoring engines' own result, included so the panel is never empty on a
    station whose problems are purely telemetry-driven."""
    insights: list[dict] = []

    if telemetry:
        insights.append(_telemetry_insight(telemetry))

    if maintenance and maintenance.get("severity"):
        insights.append(
            {
                "category": "maintenance_due",
                "label": MAINTENANCE_STATUS_LABELS.get(
                    maintenance.get("status"), INSIGHT_CATEGORY_LABELS["maintenance_due"]
                ),
                "severity": maintenance["severity"],
                "basis": maintenance["basis"],
                # Overdue is a present-tense condition - the date has passed.
                "contributes_uplift": True,
                "headline": maintenance["headline"],
                "detail": (
                    f"Last serviced {maintenance['last_service_date']} "
                    f"({maintenance['days_since_last_service']} days ago) on a "
                    f"{maintenance['service_interval_days']}-day cycle. Vendor: {maintenance.get('vendor')}."
                ),
                "recommended_action": "Raise a preventive-maintenance work order for this station.",
                "note": maintenance["note"],
            }
        )

    for rec in recurrences or []:
        if rec["pattern"] == "seasonal_recurrence":
            detail = (
                f"Recorded failures in {', '.join(str(y) for y in rec['recurrence_years'])} during "
                f"{rec['season']}. Current {rec['season']} window "
                f"{rec['season_window_start']} to {rec['season_window_end']}; "
                f"{rec['days_remaining_in_season_window']} days remain."
            )
            action = "Pre-position spares and verify weatherproofing before the window closes."
        else:
            detail = (
                f"{rec['incident_count']} incidents recorded in the service log over "
                f"{rec.get('observed_span_months', 0)} months "
                f"({rec['total_downtime_hours']}h total downtime). "
                f"Dominant root cause: {rec['dominant_root_cause']} "
                f"({int(rec['dominant_root_cause_share'] * 100)}% of incidents)."
            )
            action = "Address the dominant root cause rather than the repeat symptom."
        # A recurrence only counts toward dispatch priority while its season is
        # actually open - "it floods every monsoon" matters in September, not
        # in February. A rate pattern always counts; its severity already
        # encodes how close the next expected failure is.
        contributes = (
            bool(rec.get("inside_season_window"))
            if rec["pattern"] == "seasonal_recurrence"
            else True
        )
        insights.append(
            {
                "category": rec["pattern"],
                "label": INSIGHT_CATEGORY_LABELS[rec["pattern"]],
                "severity": rec["severity"],
                "basis": rec["basis"],
                "contributes_uplift": contributes,
                "headline": rec["headline"],
                "detail": detail,
                "recommended_action": action,
                "note": rec["note"],
            }
        )

    if regional and regional.get("severity"):
        severity = regional["severity"] if not station_online else REGIONAL_STEPDOWN[regional["severity"]]
        insights.append(
            {
                "category": "regional_connectivity",
                "label": INSIGHT_CATEGORY_LABELS["regional_connectivity"],
                "severity": severity,
                "basis": regional["basis"],
                # Happening right now.
                "contributes_uplift": True,
                "headline": regional["headline"],
                "detail": (
                    f"{regional['stations_offline']} of {regional['station_count']} stations in "
                    f"{regional['region']} are offline; regional charger connectivity is "
                    f"{regional['charger_connectivity_pct']}%."
                    + ("" if station_online else " This station is one of the offline ones.")
                ),
                "recommended_action": (
                    "Check shared backhaul/grid for the region before dispatching per-station field work."
                ),
                "note": regional["note"],
            }
        )

    if climate and climate.get("severity"):
        insights.append(
            {
                "category": "seasonal_climate",
                "label": INSIGHT_CATEGORY_LABELS["seasonal_climate"],
                "severity": climate["severity"],
                "basis": climate["basis"],
                # Informational: onset is months out, far outside the 48h/72h/7d
                # bands the composite priority speaks in. Shown, never escalates.
                "contributes_uplift": False,
                "headline": climate["headline"],
                "detail": (
                    f"Typical winter minimum {climate['expected_winter_min_c']}C from "
                    f"{climate['days_until_onset']} days out; projected +"
                    f"{climate['expected_charge_time_increase_pct']}% charge time and -"
                    f"{climate['expected_usable_capacity_drop_pct']}% usable capacity."
                ),
                "recommended_action": "Schedule the pre-winter HVAC and thermal-management check.",
                "note": climate["note"],
            }
        )

    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1}
    # The station's own telemetry finding always leads - it is the primary
    # answer to "what is wrong here"; the rest are context around it.
    insights.sort(key=lambda i: (i["category"] != "telemetry_risk", -rank.get(i["severity"], 0)))
    return insights


def apply_insight_overlay(risk_score: float | None, insights: list[dict]) -> dict:
    """Composite view of telemetry risk plus the overlay. Returns the composite
    fields only - the caller keeps the telemetry fields untouched."""
    base = float(risk_score) if risk_score is not None else 0.0
    contributing = [i for i in insights if i.get("contributes_uplift", True)]
    if not contributing:
        category = classify_risk(base)
        return {
            "insight_count": len(insights),
            "risk_uplift": 0.0,
            "composite_risk_score": round(base, 1),
            "composite_risk_category": category,
            "composite_priority": PRIORITY_MAP[category],
            "composite_prediction_window": PREDICTION_WINDOW_MAP[category],
            "composite_escalated": False,
            "uplift_reasons": [],
        }

    uplift = min(MAX_TOTAL_UPLIFT, sum(SEVERITY_UPLIFT.get(i["severity"], 0.0) for i in contributing))
    composite = clamp(base + uplift)
    category = classify_risk(composite)

    high_count = sum(1 for i in contributing if i["severity"] == "HIGH")
    for threshold in sorted(HIGH_COUNT_FLOOR, reverse=True):
        if high_count >= threshold:
            category = _max_category(category, HIGH_COUNT_FLOOR[threshold])
            break

    base_category = classify_risk(base)
    return {
        "insight_count": len(insights),
        "risk_uplift": round(uplift, 1),
        "composite_risk_score": round(composite, 1),
        "composite_risk_category": category,
        "composite_priority": PRIORITY_MAP[category],
        "composite_prediction_window": PREDICTION_WINDOW_MAP[category],
        "composite_escalated": category != base_category,
        "uplift_reasons": [f"{i['label']} ({i['severity']})" for i in contributing],
    }


def insight_signal_strings(insights: list[dict]) -> list[str]:
    """Flat one-line strings for a "Detected Signals"-style list. Kept separate
    from the anomaly engine's own detected_signals, which are telemetry only -
    mixing the two would make that field's `basis` untraceable."""
    return [f"{i['label']}: {i['headline']}" for i in insights]


def select_primary_insight(insights: list[dict]) -> list[dict]:
    """Reduce a station's findings to the single one worth leading with.

    Returned as a one-element list so the field stays an array and the UI never
    has to branch on presence - callers that want the rest use
    ?include_context=true.

    A NON-telemetry insight always wins, whatever the severities:

        score = (is_not_telemetry, severity_rank * 2 + (1 if it escalated else 0))

    This used to be the other way round - severity first, non-telemetry only as
    a final tie-break - on the reasoning that the biggest finding should lead.
    That reasoning does not survive contact with the list view. The telemetry
    finding is ALREADY on every row three times over, as Risk, Priority and
    Likely Issue; its headline is those same three fields in a sentence
    ("Station throughput / swap performance degradation - risk 85.6 (CRITICAL),
    48 hours"). Returning it means the UI either prints a fourth copy or, as it
    does, suppresses the card and leaves the Asset Background cell empty. So a
    HIGH telemetry card carried no information and still beat a MODERATE
    contextual one that did: QIS016 hid "Gujarat: 1 of 3 stations offline" and
    QIS017 hid its pre-winter climate projection, both showing a blank cell.

    A LOW contextual card therefore outranks a HIGH telemetry one here. That is
    the intended trade: severity is not what this field is for. The reader has
    the severity already - what the card owes them is something the other
    columns cannot say. Telemetry is still returned when a station has nothing
    else, so the field is never empty.

    Severity still decides AMONG the contextual cards, with the uplift bump
    breaking ties toward the finding that changed the dispatch decision. That
    keeps QIS020 on "service overdue by 68 days" (HIGH, escalating) rather than
    its LOW regional-connectivity note.

    Display only: this picks which card to show. It does not feed
    apply_insight_overlay(), so risk, composite priority and the risk-sorted
    page-1 membership are untouched by it.
    """
    if not insights:
        return []
    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1}

    def score(i: dict) -> tuple:
        return (
            i["category"] != "telemetry_risk",
            rank.get(i["severity"], 0) * 2 + (1 if i.get("contributes_uplift", True) else 0),
        )

    return [max(insights, key=score)]
