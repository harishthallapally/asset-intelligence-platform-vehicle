#!/usr/bin/env python3
"""Verify standalone chargers - units that belong to no station and no dock.

The interesting claim about this asset type is NOT "do the new chargers show
up". It is "does anything else move". Standalone telemetry shares one table
with the station-bound chargers (charger_data), so a single missing filter
would silently fold depot and roadside units into a station's score, a
battery's charging history, or a dock's health - and the resulting numbers
would look entirely plausible.

So the checks below are mostly negative: the other four asset types must be
exactly the size they were, station_dock_master must not know these units
exist, and no standalone row may carry a station, a dock or a battery.

The positive half covers the registry path that only this asset type
exercises: a charger that is commissioned and has never reported is OFFLINE,
not absent, which is the behaviour _build_charger_status() is built around and
which had no test before because every charger used to come from a dock row.

Usage:
    python3 scripts/verify_standalone_chargers.py
    python3 scripts/verify_standalone_chargers.py --base https://...   # live API
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import repository as R  # noqa: E402

# Expected shape of the other asset types. These are the numbers that must NOT
# move: 26 stations, 3,124 packs, 200 vehicles, 120 cohorts, 710 dock assets.
#
# Both modes count the FULL registry for each type, which is what list_apps()
# and GET /apps return. The first live run of this script compared /apps (120,
# NOT_SCORED cohorts included) against get_app_risk_list() (115, scored only)
# and reported a regression that did not exist - two different questions, one
# label.
UNCHANGED = {"station": 26, "battery": 3124, "vehicle": 200, "app": 120}
STANDALONE_TOTAL = 40
STANDALONE_SCORED = 39
DARK_UNIT = "CHG-PNQ-07"
SITES = {"WFD": 8, "BHI": 8, "GGN": 6, "HSR": 5, "CHN": 6, "PNQ": 7}

PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append((PASS if ok else FAIL, name, detail))


def get(base: str, path: str):
    with urllib.request.urlopen(base.rstrip("/") + path, timeout=180) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=None, help="verify a live API instead of the local parquet")
    args = ap.parse_args()

    if args.base:
        chargers = get(args.base, "/chargers/scores")
        chargers = chargers if isinstance(chargers, list) else chargers.get("items", [])
        counts = {
            "station": len(get(args.base, "/stations/risk/top")),
            "battery": len(get(args.base, "/batteries")),
            "vehicle": len(get(args.base, "/vehicles")),
            "app": len(get(args.base, "/apps")),
        }
        detail_of = lambda uid: get(args.base, f"/chargers/{uid}")  # noqa: E731
    else:
        chargers = R.list_charger_scores()
        counts = {
            "station": len(R.list_station_scores()),
            "battery": len(R.list_batteries()),
            "vehicle": len(R.list_vehicles()),
            "app": len(R.list_apps()),
        }
        detail_of = R.get_charger_detail

    sa = [c for c in chargers if c.get("standalone")]
    sb = [c for c in chargers if not c.get("standalone")]
    by_uid = {str(c["charger_uid"]): c for c in chargers}

    # ---------- 1. nothing else moved ----------
    for kind, want in UNCHANGED.items():
        check(f"{kind} population unchanged at {want}", counts[kind] == want, f"{counts[kind]}")

    check("station-bound charger bank is still 390 units",
          len(sb) == 390, f"{len(sb)} station-bound, {len(sa)} standalone")

    if not args.base:
        # The dock asset registry must not have grown a charger. 710 assets =
        # 26 stations x 15 docks + the vehicle/app registries; a standalone
        # charger leaking in here would mean _add_asset_id() matched it.
        am = R._safe_load("asset_master")
        leaked = [a for a in am["asset_id"].astype(str) if a.startswith("CHG-")]
        check("no standalone charger leaked into the dock asset registry",
              not leaked, f"{len(am)} assets, {len(leaked)} starting CHG-")

        sdm = R._safe_load("station_dock_master")
        check("station_dock_master knows nothing about standalone units",
              not sdm["charger_id"].astype(str).str.startswith("CHG-").any(),
              f"{len(sdm)} dock rows")

        cd = R._safe_load("charger_data")
        rows = cd[cd["charger_id"].astype(str).str.startswith("CHG-")]
        bound = rows[rows["station_id"].notna() | rows["dock_id"].notna() | rows["battery_id"].notna()]
        check("every standalone telemetry row is free of station / dock / battery",
              len(rows) > 0 and bound.empty,
              f"{len(rows):,} standalone rows, {len(bound)} carrying a link")

        # Station features are built from this table too - the explicit filter
        # in ai/features/station_engineering.py is what keeps them at 26.
        sf = R._safe_load("station_daily_features")
        bad = [a for a in sf["asset_id"].astype(str).unique() if not a.startswith("QIS")]
        check("station features contain only QIS stations",
              not bad, f"{sf['asset_id'].nunique()} station ids" + (f" | stray: {bad[:4]}" if bad else ""))

    # ---------- 2. the registry path ----------
    check(f"{STANDALONE_TOTAL} standalone units registered",
          len(sa) == STANDALONE_TOTAL, f"{len(sa)}")

    sites = collections.Counter(str(c["charger_uid"]).split("-")[1] for c in sa)
    check("units are spread over the 6 sites as designed",
          dict(sites) == SITES, f"{dict(sorted(sites.items()))}")

    scored = [c for c in sa if c.get("risk_score") is not None]
    check(f"{STANDALONE_SCORED} of {STANDALONE_TOTAL} are scored",
          len(scored) == STANDALONE_SCORED, f"{len(scored)} scored")

    dark = by_uid.get(DARK_UNIT)
    check(f"{DARK_UNIT} is registered, offline and unscored - not missing",
          bool(dark) and dark.get("risk_score") is None and not dark.get("online"),
          f"present={bool(dark)} risk={None if not dark else dark.get('risk_score')} "
          f"online={None if not dark else dark.get('online')}")

    # ---------- 3. identity ----------
    prefixed = [str(c["charger_uid"]) for c in sa if str(c["charger_uid"]).startswith(("QIS", "nan", "<NA>"))]
    check("standalone uids carry no station prefix",
          not prefixed, f"{len(sa)} uids, {len(prefixed)} prefixed" + (f" -> {prefixed[:3]}" if prefixed else ""))

    linked = [str(c["charger_uid"]) for c in sa if c.get("station_id") or c.get("dock_id")]
    check("standalone rows report no station_id and no dock_id",
          not linked, f"{len(linked)} still linked" + (f" -> {linked[:3]}" if linked else ""))

    located = [c for c in sa if c.get("location")]
    check("every standalone unit still has a location of its own",
          len(located) == len(sa), f"{len(located)}/{len(sa)}")

    # Firmware is resolved from telemetry keyed on charger_uid. It read null
    # for every standalone unit until _charger_firmware_by_uid() stopped
    # rebuilding the composite id inline.
    fw = [c for c in scored if c.get("firmware_version")]
    check("firmware resolves for every scored standalone unit",
          len(fw) == len(scored), f"{len(fw)}/{len(scored)}")

    # ---------- 4. each site reads as the fault it was built from ----------
    def issues(prefix: str) -> collections.Counter:
        return collections.Counter(
            str(c.get("likely_issue")) for c in sa if str(c["charger_uid"]).startswith(prefix)
        )

    bhi = issues("CHG-BHI")
    check("Bhiwandi: all 8 units read as an input-supply problem",
          bhi.get("Input supply quality issue") == 8, f"{dict(bhi)}")

    chn = issues("CHG-CHN")
    check("Chennai: all 6 units read as thermal",
          chn.get("Charger thermal risk (overheating)") == 6, f"{dict(chn)}")

    hsr = issues("CHG-HSR")
    check("HSR kiosk: fault/connectivity leads",
          hsr.get("Charger fault / connectivity risk", 0) >= 3, f"{dict(hsr)}")

    # The supply floor is the single strongest claim the Bhiwandi card makes:
    # 8 units at the floor and they are the only 8 in the fleet. Proving the
    # second half by asking each charger for its dimension_scores is 423
    # detail calls, which over HTTP ran for ten minutes and was killed. So the
    # standalone half runs in both modes (40 calls) and the station-bound half
    # reads charger_health_scores directly, which only the local mode has -
    # same assertion, one frame already in memory instead of 384 round trips.
    floor = [str(c["charger_uid"]) for c in scored
             if ((detail_of(str(c["charger_uid"])) or {}).get("dimension_scores") or {})
             .get("supply", 100) <= 10.0]
    check("the 8 standalone units at the supply floor are exactly the Bhiwandi site",
          sorted(floor) == [f"CHG-BHI-{i:02d}" for i in range(1, 9)],
          f"{len(floor)}: {sorted(floor)}")

    if not args.base:
        hc = R._safe_load("charger_health_scores")
        key = "asset_id" if "asset_id" in hc.columns else "charger_uid"
        at_floor = sorted(hc.loc[hc["supply_score"] <= 10.0, key].astype(str))
        bound = [u for u in at_floor if not u.startswith("CHG-")]
        check("no station-bound charger is at the supply floor",
              not bound, f"{len(at_floor)} at the floor fleet-wide, "
              f"{len(at_floor) - len(bound)} standalone")

    # ---------- 5. the signal says what it measures ----------
    sig = [s for s in (detail_of("CHG-BHI-02") or {}).get("detected_signals", [])
           if "supply" in s.lower()]
    check("the supply signal names variability, not a voltage level",
          bool(sig) and "variability" in sig[0],
          sig[0] if sig else "(no supply signal fired)")

    # ---------- 6. page-1 rows carry a card ----------
    ranked = sorted([c for c in chargers if c.get("risk_score") is not None],
                    key=lambda c: -c["risk_score"])[:15]
    on_p1 = [str(c["charger_uid"]) for c in ranked if c.get("standalone")]
    blank = [u for u in on_p1 if not ((detail_of(u) or {}).get("ai_insights") or [])]
    check("every standalone unit on charger page 1 has a card",
          not blank, f"on page 1: {on_p1}" + (f" | blank: {blank}" if blank else ""))

    width = max(len(n) for _, n, _ in results)
    print("-" * (width + 60))
    for status, name, detail in results:
        print(f"  {status}  {name.ljust(width)}  {detail}")
    print("-" * (width + 60))
    failed = sum(1 for s, _, _ in results if s == FAIL)
    print(f"\n  {len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
