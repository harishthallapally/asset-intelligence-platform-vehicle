"""
Patterns learned from the station incident history - the two questions the
91-day telemetry window structurally cannot answer (see
ai/reference_maintenance.py's module docstring).

Two distinct patterns, deliberately in one engine because they read the same
record and one station can exhibit both:

  seasonal_recurrence - the SAME season broke this station in multiple
      years. Fires as a watch condition when that season comes round again.
      "It flooded in the last two monsoons and we are in the monsoon now."

  frequent_failure - no seasonal shape, just a high failure RATE. Fires on
      mean-time-between-failures, projecting the next occurrence.
      "Six incidents in fourteen months, four of them the same power module."

Both stamp `basis="incident_history"`. Neither is a telemetry finding - but
each row also carries the station's CURRENT health/risk (`live_*` fields) so a
reader can see whether live telemetry agrees with the history or not. That
corroboration is the point: history alone says "this tends to break", the
telemetry says "and it is drifting right now".
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta

from ai.reference import location_for_station
from ai.reference_maintenance import (
    SEASON_LABELS,
    incidents_for,
    season_bounds,
    season_contains,
)

# A pattern needs repetition. One incident in a season is an event; the same
# season in two different years is a pattern worth acting on.
MIN_YEARS_FOR_SEASONAL = 2
# ...but repetition alone is not enough. A station that fails often will hit
# every season eventually, so "it broke in two different monsoons" is only
# meaningful if the monsoon holds a DISPROPORTIONATE share of its incidents.
# Without this, Pune (6 incidents spread evenly over 4 seasons, 2 of them in
# monsoon months by chance) reported a monsoon pattern it does not have, and
# competed with the station that genuinely does.
MIN_SEASON_SHARE = 0.6
# Below this, a "rate" is noise rather than a trend.
MIN_INCIDENTS_FOR_RATE = 4
# Mean-time-between-failures only means something if the gaps are actually
# clustered around the mean. Guwahati's gaps are 23 / 350 / 27 days - two
# monsoon clusters a year apart, whose "mean gap of 133 days" describes no
# real interval and projects a next-failure date that is pure artifact. Gate
# on the coefficient of variation (stdev/mean) so a seasonal cluster is
# reported by the seasonal branch only, not dressed up as a rate.
MAX_GAP_VARIATION = 0.5
# How far ahead of a season's start to begin warning.
SEASON_LOOKAHEAD_DAYS = 45


def _seasonal_pattern(station_id: str, incidents: list[dict], as_of: date) -> dict | None:
    by_season: dict[str, set[int]] = {}
    for inc in incidents:
        d = date.fromisoformat(inc["date"])
        by_season.setdefault(inc["season"], set()).add(d.year)

    best = None
    for season, years in by_season.items():
        if len(years) < MIN_YEARS_FOR_SEASONAL:
            continue
        season_share = sum(1 for i in incidents if i["season"] == season) / len(incidents)
        if season_share < MIN_SEASON_SHARE:
            continue
        bounds = season_bounds(season, as_of)
        if bounds is None:
            continue
        start, end = bounds
        inside = season_contains(season, as_of)
        if inside:
            days_into = (as_of - start).days
            days_remaining = (end - as_of).days
            severity, timing = "HIGH", f"{days_into} days into the {SEASON_LABELS[season]} window"
        else:
            next_start = start if as_of < start else date(start.year + 1, start.month, start.day)
            days_until = (next_start - as_of).days
            if days_until > SEASON_LOOKAHEAD_DAYS:
                continue
            days_into, days_remaining = 0, None
            severity = "MODERATE"
            timing = f"{days_until} days before the {SEASON_LABELS[season]} window opens"
        season_incidents = [i for i in incidents if i["season"] == season]
        candidate = {
            "season": season,
            "years": sorted(years),
            "count": len(season_incidents),
            "severity": severity,
            "timing": timing,
            "inside_window": inside,
            "days_into_window": days_into,
            "days_remaining_in_window": days_remaining,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "incidents": season_incidents,
        }
        if best is None or len(years) > len(best["years"]):
            best = candidate
    return best


def _rate_pattern(incidents: list[dict], as_of: date) -> dict | None:
    if len(incidents) < MIN_INCIDENTS_FOR_RATE:
        return None
    dates = sorted(date.fromisoformat(i["date"]) for i in incidents)
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    mtbf = statistics.mean(gaps)
    if mtbf <= 0:
        return None
    # See MAX_GAP_VARIATION: dispersed gaps mean there is no rate to project.
    if len(gaps) > 1 and statistics.stdev(gaps) / mtbf > MAX_GAP_VARIATION:
        return None
    last = dates[-1]
    days_since = (as_of - last).days
    next_expected = last + timedelta(days=round(mtbf))
    days_until_next = (next_expected - as_of).days

    # A next-expected date already in the past means the station is running
    # PAST its own mean interval - the most urgent case, not the least. The
    # first version of this check read that negative number as "<= 30" and
    # happened to land on HIGH for the right reason by accident; make it
    # explicit so the headline can say which it is.
    overdue = days_until_next < 0
    if overdue or days_until_next <= 30:
        severity = "HIGH"
    elif days_until_next <= 60:
        severity = "MODERATE"
    else:
        severity = "LOW"

    causes: dict[str, int] = {}
    for i in incidents:
        causes[i["root_cause"]] = causes.get(i["root_cause"], 0) + 1
    top_cause, top_count = max(causes.items(), key=lambda kv: kv[1])

    span_days = (dates[-1] - dates[0]).days
    span_months = max(1, round(span_days / 30.44))
    return {
        "severity": severity,
        "incident_count": len(incidents),
        "observed_span_days": span_days,
        "observed_span_months": span_months,
        "mtbf_days": round(mtbf, 1),
        "shortest_gap_days": min(gaps),
        "longest_gap_days": max(gaps),
        "last_incident_date": last.isoformat(),
        "days_since_last_incident": days_since,
        "next_expected_date": next_expected.isoformat(),
        "days_until_next_expected": days_until_next,
        "past_mean_interval": overdue,
        "dominant_root_cause": top_cause,
        "dominant_root_cause_share": round(top_count / len(incidents), 2),
        "total_downtime_hours": round(sum(float(i.get("downtime_hours") or 0) for i in incidents), 1),
    }


def compute_recurrence_alerts(
    station_ids: list[str],
    as_of: date,
    live_context: dict[str, dict] | None = None,
    min_severity: str | None = None,
) -> list[dict]:
    """One row per (station, pattern). `live_context` maps station_id ->
    {health_score, health_classification, risk_score, risk_category} so each
    history-based finding can be read against current telemetry."""
    live_context = live_context or {}
    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1}
    floor = rank.get((min_severity or "").upper(), 0)
    out: list[dict] = []

    for station_id in station_ids:
        incidents = incidents_for(station_id)
        if not incidents:
            continue
        live = live_context.get(station_id, {})
        base = {
            "station_id": station_id,
            "location": location_for_station(station_id),
            "basis": "incident_history",
            "as_of": as_of.isoformat(),
            "live_health_score": live.get("health_score"),
            "live_health_classification": live.get("health_classification"),
            "live_risk_score": live.get("risk_score"),
            "live_risk_category": live.get("risk_category"),
        }

        seasonal = _seasonal_pattern(station_id, incidents, as_of)
        if seasonal and rank[seasonal["severity"]] >= floor:
            years = ", ".join(str(y) for y in seasonal["years"])
            label = SEASON_LABELS[seasonal["season"]]
            out.append(
                {
                    **base,
                    "pattern": "seasonal_recurrence",
                    "severity": seasonal["severity"],
                    "season": seasonal["season"],
                    "recurrence_years": seasonal["years"],
                    "recurrence_count": seasonal["count"],
                    "inside_season_window": seasonal["inside_window"],
                    "season_window_start": seasonal["window_start"],
                    "season_window_end": seasonal["window_end"],
                    "days_into_season_window": seasonal["days_into_window"],
                    "days_remaining_in_season_window": seasonal["days_remaining_in_window"],
                    "prior_incidents": [
                        {k: i[k] for k in ("date", "category", "downtime_hours", "root_cause")}
                        for i in seasonal["incidents"]
                    ],
                    "headline": (
                        f"Failed during {label} in {years} "
                        f"({seasonal['count']} incidents) - currently {seasonal['timing']}"
                    ),
                    "note": (
                        "Recurrence pattern from the station's incident history, not from live "
                        "telemetry - the telemetry window is 91 days and cannot span seasons. "
                        "Not a confirmed failure prediction."
                    ),
                }
            )

        rate = _rate_pattern(incidents, as_of)
        if rate and rank[rate["severity"]] >= floor:
            out.append(
                {
                    **base,
                    "pattern": "frequent_failure",
                    **rate,
                    # "over N months of service history", not a bare day count.
                    # A raw "367 days" next to a 91-day telemetry window reads
                    # as a contradiction and invites "you said you only have 90
                    # days of data" - the span is real, it just comes from the
                    # work-order log rather than telemetry, and the phrasing has
                    # to say so. Note the day count is NOT interchangeable with
                    # the telemetry window: 6 incidents at a 73.4d mean gap span
                    # 367 days by arithmetic and cannot be restated as 90.
                    "headline": (
                        f"{rate['incident_count']} incidents over {rate['observed_span_months']} months "
                        f"of service history (mean gap {rate['mtbf_days']}d); "
                        f"last was {rate['days_since_last_incident']}d ago, "
                        + (
                            f"already {-rate['days_until_next_expected']}d past the mean interval"
                            if rate["past_mean_interval"]
                            else f"next expected around {rate['next_expected_date']}"
                        )
                    ),
                    "note": (
                        "Failure-rate projection from the station's incident history, not from live "
                        "telemetry. Mean-time-between-failures is an average, not a schedule. "
                        "Not a confirmed failure prediction."
                    ),
                }
            )

    out.sort(key=lambda r: (-rank[r["severity"]], r["station_id"]))
    return out


# ---------------------------------------------------------------------------
# Generic per-asset incident insights (any asset type, not just stations)
# ---------------------------------------------------------------------------
# compute_recurrence_alerts() above is station-wired (it iterates station_ids
# and reads a station's location). The seasonal/rate PATTERN logic it uses is
# already asset-agnostic, so this exposes the same two findings for a single
# asset of any type - a vehicle, a battery, a charger - in the ai_insights
# shape build_station_insights() emits, so every asset detail can render an
# "AI Insight" panel the same way. `subject` only tunes the note wording.


def build_incident_insights(asset_id: str, incidents: list[dict], as_of: date, subject: str = "asset") -> list[dict]:
    """AI-Insight entries (seasonal recurrence + frequent-failure rate) from an
    asset's own incident log. Empty when the asset has no history worth a
    pattern (fewer than the seasonal/rate thresholds)."""
    out: list[dict] = []
    if not incidents:
        return out

    seasonal = _seasonal_pattern(asset_id, incidents, as_of)
    if seasonal:
        years = ", ".join(str(y) for y in seasonal["years"])
        label = SEASON_LABELS[seasonal["season"]]
        out.append(
            {
                "category": "seasonal_recurrence",
                "label": "Seasonal recurrence",
                "severity": seasonal["severity"],
                "basis": "incident_history",
                "contributes_uplift": bool(seasonal["inside_window"]),
                "headline": (
                    f"Failed during {label} in {years} "
                    f"({seasonal['count']} incidents) - currently {seasonal['timing']}"
                ),
                "detail": (
                    f"Recorded failures in {years} during {seasonal['season']}. "
                    f"Current {seasonal['season']} window {seasonal['window_start']} to "
                    f"{seasonal['window_end']}."
                ),
                "recommended_action": "Pre-position spares and verify readiness before the window closes.",
                "note": (
                    f"Recurrence pattern from the {subject}'s incident history, not live telemetry - "
                    "the telemetry window cannot span seasons. Not a confirmed failure prediction."
                ),
            }
        )

    rate = _rate_pattern(incidents, as_of)
    if rate:
        tail = (
            f"already {-rate['days_until_next_expected']}d past the mean interval"
            if rate["past_mean_interval"]
            else f"next expected around {rate['next_expected_date']}"
        )
        out.append(
            {
                "category": "frequent_failure",
                "label": "Frequent failures",
                "severity": rate["severity"],
                "basis": "incident_history",
                "contributes_uplift": True,
                "headline": (
                    f"{rate['incident_count']} incidents over {rate['observed_span_months']} months "
                    f"of service history (mean gap {rate['mtbf_days']}d); "
                    f"last was {rate['days_since_last_incident']}d ago, {tail}"
                ),
                "detail": (
                    f"{rate['incident_count']} incidents over {rate['observed_span_months']} months "
                    f"(mean gap {rate['mtbf_days']} days, {rate['total_downtime_hours']}h total downtime). "
                    f"Dominant root cause: {rate['dominant_root_cause']} "
                    f"({int(rate['dominant_root_cause_share'] * 100)}% of incidents)."
                ),
                "recommended_action": "Address the dominant root cause rather than the repeat symptom.",
                "note": (
                    f"Failure-rate projection from the {subject}'s incident history, not live telemetry. "
                    "Mean-time-between-failures is an average, not a schedule. Not a confirmed failure prediction."
                ),
            }
        )
    return out
