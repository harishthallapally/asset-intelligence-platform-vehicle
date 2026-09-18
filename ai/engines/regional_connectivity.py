"""
Connectivity rolled up by REGION rather than by station.

The question this answers is the one a single station's row cannot: when a
station drops off the network, is it that station's own fault, or is the whole
area degraded? A per-station view shows "QIS015 offline" and stops. Grouping
by state shows "Tamil Nadu: 1 of 2 stations offline, regional charger
connectivity 50%", which is a different dispatch decision - a backhaul or
grid problem covering an area, not a cabinet to go swap out.

Unlike ai/engines/maintenance_due.py and ai/engines/recurrence_risk.py, this
engine is derived ENTIRELY from live telemetry - the station rollup that
backend/repository.py's get_stations_overview() already computes. There is no
reference table behind it and nothing projected; `basis="live_telemetry"`.

Region = the state component of ai/reference.py's location string. State is
the coarsest grouping the reference data actually supports; a real deployment
would group by network/backhaul zone instead, which is usually narrower.
"""

from __future__ import annotations

# A single-station "region" cannot distinguish a local fault from an area
# fault - that is the whole point of the rollup - so those are reported with
# status SINGLE_STATION rather than being scored.
MIN_STATIONS_FOR_REGIONAL_CALL = 2

# Share of a region's stations that are offline.
OFFLINE_SHARE_BANDS = [(0.50, "HIGH"), (0.25, "MODERATE")]

# A region with every station reporting can still be worth flagging if enough
# individual CHARGERS are dark - but the bar has to be low enough that normal
# per-station attrition does not trip it. At 95% (the first value tried here)
# Maharashtra reported DEGRADED with zero stations offline and 91.7%
# connectivity, purely because one station runs 10 of 15 chargers; that is a
# station-level finding the per-station views already cover, not a regional one.
MIN_HEALTHY_CHARGER_CONNECTIVITY_PCT = 85.0


def _severity_for(offline_share: float, charger_connectivity_pct: float) -> str | None:
    for threshold, label in OFFLINE_SHARE_BANDS:
        if offline_share >= threshold:
            return label
    if offline_share > 0.0:
        return "LOW"
    # No station is fully dark - only flag if charger-level connectivity is
    # genuinely poor across the region.
    if charger_connectivity_pct < MIN_HEALTHY_CHARGER_CONNECTIVITY_PCT:
        return "LOW"
    return None


def compute_regional_connectivity(
    station_rows: list[dict],
    min_severity: str | None = None,
    include_healthy: bool = False,
) -> list[dict]:
    """`station_rows` is get_stations_overview()'s output - each row carries
    `location`, `online`, `chargers_online`, `chargers_offline`."""
    regions: dict[str, list[dict]] = {}
    for row in station_rows:
        location = row.get("location") or ""
        state = location.split(", ")[-1].strip() if location else "Unknown"
        regions.setdefault(state, []).append(row)

    rank = {"HIGH": 3, "MODERATE": 2, "LOW": 1}
    floor = rank.get((min_severity or "").upper(), 0)
    out: list[dict] = []

    for state, rows in regions.items():
        total = len(rows)
        offline_stations = [r for r in rows if not r.get("online", True)]
        chargers_online = sum(int(r.get("chargers_online") or 0) for r in rows)
        chargers_offline = sum(int(r.get("chargers_offline") or 0) for r in rows)
        chargers_total = chargers_online + chargers_offline
        connectivity_pct = round(100.0 * chargers_online / chargers_total, 1) if chargers_total else 0.0
        offline_share = len(offline_stations) / total if total else 0.0

        if total < MIN_STATIONS_FOR_REGIONAL_CALL:
            severity, status = None, "SINGLE_STATION"
        else:
            severity = _severity_for(offline_share, connectivity_pct)
            status = "DEGRADED" if severity else "HEALTHY"

        if status != "DEGRADED" and not include_healthy:
            continue
        if severity is not None and rank[severity] < floor:
            continue

        offline_ids = sorted(r["station_id"] for r in offline_stations)
        out.append(
            {
                "region": state,
                "status": status,
                "severity": severity,
                "basis": "live_telemetry",
                "station_count": total,
                "stations_offline": len(offline_stations),
                "offline_station_ids": offline_ids,
                "offline_share_pct": round(100.0 * offline_share, 1),
                "chargers_total": chargers_total,
                "chargers_online": chargers_online,
                "chargers_offline": chargers_offline,
                "charger_connectivity_pct": connectivity_pct,
                "stations": sorted(
                    (
                        {
                            "station_id": r["station_id"],
                            "location": r.get("location"),
                            "online": bool(r.get("online", True)),
                            "chargers_online": int(r.get("chargers_online") or 0),
                            "chargers_offline": int(r.get("chargers_offline") or 0),
                        }
                        for r in rows
                    ),
                    key=lambda x: (x["online"], x["station_id"]),
                ),
                "headline": (
                    f"{state}: {len(offline_stations)} of {total} stations offline "
                    f"({offline_ids and ', '.join(offline_ids) or 'none'}); "
                    f"regional charger connectivity {connectivity_pct}%"
                ),
                "note": (
                    "Regional rollup of live station/charger connectivity. A region-wide drop "
                    "points at shared infrastructure (backhaul, grid) rather than one cabinet - "
                    "confirm before dispatching per-station field work."
                ),
            }
        )

    out.sort(key=lambda r: (-(rank.get(r["severity"], 0)), -r["offline_share_pct"], r["region"]))
    return out
