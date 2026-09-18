"""
Preventive-maintenance status per station.

Calendar-driven, not telemetry-driven: a station can be perfectly healthy on
every live signal and still be months past its service date, and that is
precisely the case worth surfacing - the other engines cannot see it, because
nothing in the telemetry says when an engineer last visited. Reads
ai/reference_maintenance.py's STATION_SERVICE_PLAN; see that module for why
the service log is a separate record from telemetry.

Output carries `basis="service_schedule"` so it is never read as a measured
deviation.
"""

from __future__ import annotations

from datetime import date, timedelta

from ai.reference import location_for_station
from ai.reference_maintenance import STATION_SERVICE_PLAN

# Days past the due date. Deliberately coarse - this is a scheduling queue,
# not a risk score.
OVERDUE_BANDS = [(60, "HIGH"), (15, "MODERATE"), (0, "LOW")]
DUE_SOON_WINDOW_DAYS = 30

BASIS_NOTE = (
    "Derived from the preventive-maintenance schedule, not from live telemetry - "
    "a station can be overdue while every live signal reads normal."
)


def _overdue_severity(days_overdue: int) -> str:
    for threshold, label in OVERDUE_BANDS:
        if days_overdue > threshold:
            return label
    return "LOW"


def compute_maintenance_status(as_of: date, include_ok: bool = False) -> list[dict]:
    """One row per station with a service plan. By default only stations that
    need attention (overdue or due within DUE_SOON_WINDOW_DAYS) are returned."""
    rows: list[dict] = []
    for station_id, plan in STATION_SERVICE_PLAN.items():
        last = date.fromisoformat(plan["last_service"])
        interval = int(plan["interval_days"])
        due = last + timedelta(days=interval)
        delta = (as_of - due).days  # >0 overdue, <0 days remaining

        if delta > 0:
            status, severity = "OVERDUE", _overdue_severity(delta)
        elif -delta <= DUE_SOON_WINDOW_DAYS:
            status, severity = "DUE_SOON", "LOW"
        else:
            status, severity = "ON_SCHEDULE", None
            if not include_ok:
                continue

        rows.append(
            {
                "station_id": station_id,
                "location": location_for_station(station_id),
                "status": status,
                "severity": severity,
                "basis": "service_schedule",
                "as_of": as_of.isoformat(),
                "last_service_date": plan["last_service"],
                "service_interval_days": interval,
                "next_due_date": due.isoformat(),
                "days_overdue": delta if delta > 0 else 0,
                "days_until_due": -delta if delta <= 0 else 0,
                "days_since_last_service": (as_of - last).days,
                "vendor": plan.get("vendor"),
                "headline": (
                    f"Service overdue by {delta} days (due {due.isoformat()})"
                    if delta > 0
                    else f"Service due in {-delta} days ({due.isoformat()})"
                ),
                "note": BASIS_NOTE,
            }
        )

    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1, None: 0}
    rows.sort(key=lambda r: (-rank[r["severity"]], -r["days_overdue"]))
    return rows
