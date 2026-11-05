#!/usr/bin/env python3
"""Verify the page-1 curated scenarios added on 2026-11-05.

Two jobs:

1. POSITION. Every asset carrying a curated scenario that was added to be
   visible without paging must actually sit inside the first 25 rows of its
   own list, in the DEFAULT order. The lists were deliberately left unsorted
   (see the note in ai/reference_maintenance.py), so this is the only thing
   keeping that property true - a change to the underlying data or to a list's
   ordering would move assets off page 1 silently.

2. CLAIMS. Every number quoted in those scenarios is re-derived here from the
   served data. The scenarios assert specific denominators ("22 of the 40
   vehicles on 2.2.0", "54 cohorts on 4.11.0, not one affected", "15 of 3,124
   packs at the charging floor"); if the dataset is regenerated and a count
   shifts, the prose becomes false while still reading plausibly. These checks
   fail instead.

Also asserts the P1 counts are untouched: these scenarios were added under an
explicit constraint not to change anything priority-related.

Reads through backend.repository rather than HTTP - it needs the health-score
tables for the fleet-wide dimension-floor counts, which no endpoint exposes in
aggregate. The HTTP surface is covered by scripts/verify_app_scenarios.py.

    python scripts/verify_page1_scenarios.py
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.reference_maintenance import CURATED_INSIGHTS  # noqa: E402
from backend import repository as R  # noqa: E402

PAGE = 25
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


# The assets these scenarios were written onto, by list. Anything here must be
# reachable on page 1; that is the whole point of the exercise.
PAGE1_TARGETS = {
    "battery": ["BAT01972", "BAT02016", "BAT02153"],
    "charger": ["QIS018-CHG05", "QIS018-CHG10", "QIS018-CHG02", "QIS017-CHG13"],
    "vehicle": ["EV-2W-1000", "EV-2W-1010", "EV-2W-1020", "EV-2W-1016", "EV-2W-1011"],
    "app": ["APP-IOS-18-HIGH-AP", "APP-AND-14-MID-XI", "APP-AND-14-LOWRAM-XI", "APP-AND-13-MID-SA"],
}
LISTS = {
    "battery": ("battery_id", R.list_batteries),
    "charger": ("charger_uid", R.list_charger_scores),
    "vehicle": ("asset_id", R.list_vehicles),
    "app": ("asset_id", R.list_apps),
}
BASELINE_P1 = {"battery": 3, "charger": 3, "vehicle": 11, "app": 5, "station": 8}


def main() -> int:
    # ---------- 1. position ----------
    for kind, targets in PAGE1_TARGETS.items():
        key, fn = LISTS[kind]
        ids = [str(r[key]) for r in fn()]
        pos = {a: ids.index(a) + 1 for a in targets if a in ids}
        off = {a: p for a, p in pos.items() if p > PAGE}
        missing = [a for a in targets if a not in pos]
        check(
            f"{kind}: all new scenario assets on page 1",
            not off and not missing,
            f"positions {sorted(pos.values())}"
            + (f" | OFF page 1: {off}" if off else "")
            + (f" | missing: {missing}" if missing else ""),
        )

    # every curated asset is served at least one insight card
    for kind, (key, fn) in LISTS.items():
        rows = fn(insights_only=True)
        got = {str(r[key]) for r in rows}
        want = {a for a in CURATED_INSIGHTS if a in {str(r[key]) for r in fn()}}
        check(
            f"{kind}: insights_only returns every curated asset, inside one page",
            want <= got and len(rows) <= PAGE,
            f"{len(rows)} rows, {len(want)} curated expected, missing {sorted(want - got) or 'none'}",
        )

    # ---------- 2. priorities untouched ----------
    for kind, (key, fn) in LISTS.items():
        n = sum(1 for r in fn() if r.get("priority") == "P1")
        check(f"{kind}: P1 count unchanged", n == BASELINE_P1[kind],
              f"{n} (baseline {BASELINE_P1[kind]})")
    n = sum(1 for r in R.list_station_scores() if r.get("priority") == "P1")
    check("station: P1 count unchanged", n == BASELINE_P1["station"],
          f"{n} (baseline {BASELINE_P1['station']})")

    # ---------- 3. battery claims: the BMS 2.2.1 cohort ----------
    bats = R.list_batteries()
    v221 = [b for b in bats if b.get("firmware_version") == "2.2.1"]
    check("battery: exactly 4 packs on BMS 2.2.1", len(v221) == 4,
          f"{len(v221)} packs: {sorted(b['battery_id'] for b in v221)}")
    check("battery: none of the 2.2.1 packs is HEALTHY",
          all(b.get("health_classification") != "HEALTHY" for b in v221),
          str(Counter(b.get("health_classification") for b in v221)))

    health = R._safe_load("battery_health_scores")
    col = "charging_electrical_score"
    if not health.empty and col in health.columns:
        floor_ids = set(health.loc[health[col] <= 10.0, "battery_id"].astype(str))
        check("battery: 15 of 3,124 packs at the charging floor",
              len(floor_ids) == 15 and len(health) == 3124,
              f"{len(floor_ids)} of {len(health)} at <=10.0")
        in_cohort = [b["battery_id"] for b in v221 if b["battery_id"] in floor_ids]
        check("battery: 3 of the 4 2.2.1 packs are at the charging floor",
              len(in_cohort) == 3, f"{sorted(in_cohort)}")

    # ---------- 4. charger claims: the QIS018 / QIS017 clusters ----------
    ch = R.list_charger_scores()
    scored = [c for c in ch if c.get("risk_score") is not None]
    badn = sum(1 for c in scored if c.get("health_classification") in ("CRITICAL", "AT_RISK"))
    check("charger: fleet CRITICAL/AT_RISK rate is 114 of 384",
          (badn, len(scored)) == (114, 384), f"{badn} of {len(scored)}")

    for sid, want_eff in (("QIS018", 15), ("QIS017", 14)):
        units = [c for c in ch if str(c["charger_uid"]).startswith(sid + "-")]
        eff = [c for c in units if c.get("likely_issue") == "Conversion efficiency loss"]
        check(f"charger: {sid} has {want_eff} of 15 units on conversion-efficiency loss",
              len(units) == 15 and len(eff) == want_eff,
              f"{len(eff)} of {len(units)}")

    fw = {u: (R.get_charger_detail(u) or {}).get("firmware_version")
          for u in [f"QIS018-CHG{i:02d}" for i in range(1, 16)]}
    check("charger: 14 of 15 QIS018 units on 1.4.2, CHG10 the only 1.5.0",
          sum(1 for v in fw.values() if v == "1.4.2") == 14 and fw.get("QIS018-CHG10") == "1.5.0",
          f"{dict(Counter(fw.values()))}, CHG10={fw.get('QIS018-CHG10')}")

    effs = {u: ((R.get_charger_detail(u) or {}).get("dimension_scores") or {}).get("efficiency")
            for u in fw}
    above = sorted((u for u, e in effs.items() if e is not None and e > 10.0),
                   key=lambda u: -effs[u])
    # The scenario on QIS018-CHG02 names all four units above the floor and
    # their scores, so the whole set is asserted, not just the membership. An
    # earlier draft claimed CHG02 was the single least degraded unit; it is
    # second, behind CHG04, and this check is what caught that.
    check("charger: 4 of 15 QIS018 units are above the efficiency floor, CHG02 second",
          len(above) == 4 and above[:2] == ["QIS018-CHG04", "QIS018-CHG02"]
          and round(effs["QIS018-CHG02"], 1) == 21.5
          and round(effs["QIS018-CHG04"], 1) == 23.6,
          f"above floor: {[(u, round(effs[u], 1)) for u in above]}")

    # ---------- 5. vehicle claims: the 2.2.0 cohort ----------
    veh = R.list_vehicles()
    det = {v["asset_id"]: R.get_vehicle_detail(v["asset_id"]) for v in veh}
    by_fw: dict[str, list[str]] = {}
    for a, d in det.items():
        by_fw.setdefault(d.get("firmware_version"), []).append(a)
    for fwv, total, bt, mt in (("2.2.0", 40, 22, 13), ("2.1.0", 155, 3, 3)):
        ids = by_fw.get(fwv, [])
        nbt = sum(1 for a in ids if det[a].get("likely_issue_code") == "battery_thermal")
        nmt = sum(1 for a in ids if det[a].get("likely_issue_code") == "motor_thermal")
        check(f"vehicle: {fwv} is {total} vehicles, {bt} battery-thermal, {mt} motor-thermal",
              (len(ids), nbt, nmt) == (total, bt, mt),
              f"{len(ids)} vehicles, {nbt} battery-thermal, {nmt} motor-thermal")

    check("vehicle: EV-2W-1016 is on 2.1.0, i.e. NOT in the 2.2.0 cohort",
          det.get("EV-2W-1016", {}).get("firmware_version") == "2.1.0",
          f"firmware={det.get('EV-2W-1016', {}).get('firmware_version')}")
    check("vehicle: the three narrated battery-thermal units are all on 2.2.0",
          all(det.get(a, {}).get("firmware_version") == "2.2.0"
              for a in ("EV-2W-1000", "EV-2W-1010", "EV-2W-1020")),
          str({a: det.get(a, {}).get("firmware_version")
               for a in ("EV-2W-1000", "EV-2W-1010", "EV-2W-1020")}))

    dims = (det.get("EV-2W-1011") or {}).get("dimension_scores") or {}
    check("vehicle: EV-2W-1011 loses range with a healthy pack and motor",
          dims.get("battery", 0) > 80 and dims.get("motor", 0) > 90
          and dims.get("energy_efficiency", 100) < 40,
          f"battery={dims.get('battery')} motor={dims.get('motor')} "
          f"energy_efficiency={dims.get('energy_efficiency')}")

    # ---------- 6. app claims: the 4.12.0 release ----------
    apps = [(a["asset_id"], R.get_app_detail(a["asset_id"])) for a in R.list_apps()]
    def hit(d): return d.get("likely_issue_code") in ("anr_blocking", "memory_oom")
    for ver, total, affected in (("4.11.0", 54, 0), ("4.12.0", 66, 7)):
        sub = [(i, d) for i, d in apps if d.get("firmware_version") == ver]
        n = sum(1 for _, d in sub if hit(d))
        check(f"app: {ver} is {total} cohorts with {affected} ANR/OOM",
              (len(sub), n) == (total, affected), f"{len(sub)} cohorts, {n} affected")

    high = [(i, d) for i, d in apps if d.get("device_class") == "HIGH"]
    check("app: no HIGH-device cohort is affected (0 of 39)",
          (sum(1 for _, d in high if hit(d)), len(high)) == (0, 39),
          f"{sum(1 for _, d in high if hit(d))} of {len(high)}")

    for dc, total, affected in (("LOWRAM", 19, 4), ("MID", 30, 3)):
        sub = [(i, d) for i, d in apps
               if d.get("device_class") == dc and d.get("firmware_version") == "4.12.0"]
        n = sum(1 for _, d in sub if hit(d))
        check(f"app: {dc} on 4.12.0 is {total} cohorts with {affected} affected",
              (len(sub), n) == (total, affected), f"{len(sub)} cohorts, {n} affected")

    brand = Counter(); btot = Counter()
    for _, d in apps:
        m = d.get("manufacturer") or "UNKNOWN"
        btot[m] += 1
        if hit(d):
            brand[m] += 1
    check("app: brand split is Samsung 4/16, Motorola 2/15, vivo 1/16, rest 0",
          brand["Samsung"] == 4 and btot["Samsung"] == 16
          and brand["Motorola"] == 2 and btot["Motorola"] == 15
          and brand["vivo"] == 1 and btot["vivo"] == 16
          and sum(v for k, v in brand.items() if k not in ("Samsung", "Motorola", "vivo")) == 0,
          ", ".join(f"{k} {brand[k]}/{btot[k]}" for k in sorted(btot)))

    xi = [(i, d) for i, d in apps if d.get("manufacturer") == "Xiaomi"
          and d.get("device_class") == "LOWRAM" and d.get("firmware_version") == "4.12.0"]
    check("app: both Xiaomi LOWRAM cohorts on 4.12.0 are healthy",
          len(xi) == 2 and all(d.get("health_classification") == "HEALTHY" for _, d in xi),
          str([(i, d.get("health_classification")) for i, d in xi]))

    # ---------- report ----------
    width = max(len(n) for _, n, _ in RESULTS) + 2
    print("-" * (width + 46))
    for ok, name, detail in RESULTS:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<{width}} {detail}")
    print("-" * (width + 46))
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n  {passed}/{len(RESULTS)} checks passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
