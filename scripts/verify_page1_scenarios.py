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

import collections
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.reference_maintenance import CURATED_INSIGHTS, curated_insights_for  # noqa: E402
from backend import repository as R  # noqa: E402

# The UI pages the RISK-SORTED list 15 rows at a time. An earlier version of
# this script used 25 and the id-ordered lists, and so passed 34/34 while
# asserting positions in a list the product never shows. Both numbers below are
# load-bearing; neither was confirmed until the UI was looked at.
PAGE = 15
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


# Page 1 is defined by the risk-ranked accessor each list is served from, not
# by a list of ids: ids would have to be re-edited every time the data moves,
# and the property that actually matters is "whatever is on page 1 has a
# distinct card", which holds across regeneration.
LISTS = {
    "battery": ("battery_id", R.list_batteries, R.get_battery_risk_list, R.get_battery_detail),
    "charger": ("charger_uid", R.list_charger_scores, R.list_charger_scores, R.get_charger_detail),
    "vehicle": ("asset_id", R.list_vehicles, R.get_vehicle_risk_list, R.get_vehicle_detail),
    "app": ("asset_id", R.list_apps, R.get_app_risk_list, R.get_app_detail),
    # Stations were left out of this table originally, and that omission is
    # exactly why /stations/risk/top shipped returning has_insights=False and
    # insight_count=0 for every row: nothing checked the route the UI reads.
    "station": ("station_id", R.list_station_scores, R.get_station_risk_list, R.get_station_detail),
}
BASELINE_P1 = {"battery": 3, "charger": 3, "vehicle": 11, "app": 5, "station": 8}


def main() -> int:
    # ---------- 1. every row of page 1 carries a distinct card ----------
    for kind, (key, listfn, rankfn, detailfn) in LISTS.items():
        top = [str(r[key]) for r in rankfn()][:PAGE]
        heads, blank = {}, []
        for a in top:
            ins = (detailfn(a) or {}).get("ai_insights") or []
            (heads.__setitem__(a, ins[0]["headline"]) if ins else blank.append(a))
        check(f"{kind}: every row on page 1 has a card", not blank,
              f"{len(top) - len(blank)}/{len(top)} filled"
              + (f" | blank: {blank}" if blank else ""))
        dupes = [h for h in set(heads.values()) if list(heads.values()).count(h) > 1]
        check(f"{kind}: no two rows on page 1 share a headline", not dupes,
              f"{len(set(heads.values()))}/{len(heads)} distinct"
              + (f" | repeated: {dupes}" if dupes else ""))
        cats = [(detailfn(a) or {}).get("ai_insights", [{}])[0].get("category") for a in heads]
        # Stations were held to 5 while their cards came only from the engine's
        # templated overlay. Six hand-authored station cards landed 2026-11-06,
        # taking the measured spread to 10, so the exemption is gone and they
        # are held to the general bar like every other list.
        floor = max(4, len(cats) // 2)
        check(f"{kind}: page 1 spans several scenario categories",
              len(set(cats)) >= floor,
              f"{len(set(cats))} distinct categories across {len(cats)} cards")

    # ---------- 2. priorities untouched ----------
    for kind, (key, listfn, rankfn, detailfn) in LISTS.items():
        n = sum(1 for r in listfn() if r.get("priority") == "P1")
        check(f"{kind}: P1 count unchanged", n == BASELINE_P1[kind],
              f"{n} (baseline {BASELINE_P1[kind]})")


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
    # Split by population rather than bumped to a new fleet total. Standalone
    # chargers (2026-11-16) added 40 units, and the useful assertion is that
    # the station-bound bank is EXACTLY where it was - 114 of 384 - because
    # that is what proves the new population changed nothing underneath it.
    sb = [c for c in scored if not c.get("standalone")]
    sa = [c for c in scored if c.get("standalone")]
    badn = sum(1 for c in sb if c.get("health_classification") in ("CRITICAL", "AT_RISK"))
    check("charger: station-bound CRITICAL/AT_RISK rate is unchanged at 114 of 384",
          (badn, len(sb)) == (114, 384), f"{badn} of {len(sb)}")
    bad_sa = sum(1 for c in sa if c.get("health_classification") in ("CRITICAL", "AT_RISK"))
    check("charger: 39 of the 40 standalone units are scored, 16 at risk",
          (bad_sa, len(sa)) == (16, 39), f"{bad_sa} of {len(sa)} scored "
          f"({40 - len(sa)} registry-only)")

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

    # ---------- 6b. the two station list builders must agree ----------
    a = {str(r["station_id"]): r for r in R.list_station_scores()}
    b = {str(r["station_id"]): r for r in R.get_station_risk_list()}
    check("station: /scores and /risk/top carry the same insight metadata",
          a.keys() == b.keys()
          and all(a[s].get("has_insights") == b[s].get("has_insights")
                  and a[s].get("insight_count") == b[s].get("insight_count")
                  for s in a),
          f"{len(a)} stations compared")
    nocard = [s for s in b if not (b[s].get("insight_count") or 0)]
    check("station: every station reports at least one insight on the risk route",
          not nocard, f"{len(b) - len(nocard)}/{len(b)} with insight_count >= 1"
          + (f" | zero: {nocard}" if nocard else ""))

    # ---------- 6c. the card must not be a restatement of the row ----------
    # A telemetry_risk headline is Risk + Priority + Likely Issue in a sentence,
    # all three already columns on the row, so the UI suppresses it and the
    # Asset Background cell renders empty. select_primary_insight() used to
    # return it anyway whenever its severity beat the contextual cards', which
    # blanked QIS016 and QIS017 while each HAD a usable finding. Assert the
    # rule directly: lead with telemetry only when nothing else exists.
    wasted = []
    for sid in [str(r["station_id"]) for r in R.get_station_risk_list()][:PAGE]:
        lead = (R.get_station_detail(sid).get("ai_insights") or [])
        if not lead or lead[0]["category"] != "telemetry_risk":
            continue
        others = [i for i in (R.get_station_detail(sid, include_context=True).get("ai_insights") or [])
                  if i["category"] != "telemetry_risk"]
        if others:
            wasted.append(f"{sid} hides {others[0]['category']}")
    check("station: page 1 never leads with telemetry when a contextual card exists",
          not wasted, f"{PAGE - len(wasted)}/{PAGE} clean"
          + (f" | wasting: {wasted}" if wasted else ""))

    # Six stations had nothing but the telemetry card until cards were written
    # for them on 2026-11-06. The cap was 6 then; it is 0 now, and a card
    # removed or a new station reaching page 1 unwritten will fail here.
    telem_only = [sid for sid in [str(r["station_id"]) for r in R.get_station_risk_list()][:PAGE]
                  if ((R.get_station_detail(sid).get("ai_insights") or [{}])[0].get("category")
                      == "telemetry_risk")]
    check("station: no page-1 row falls back to the telemetry card",
          not telem_only, f"{len(telem_only)}/{PAGE} telemetry-only"
          + (f": {telem_only}" if telem_only else ""))

    # ---------- 6d. the six station cards' claims, re-derived ----------
    sdet = {r["station_id"]: R.get_station_detail(r["station_id"]) for r in R.get_station_risk_list()}
    sdim = {k: (v.get("dimension_scores") or {}) for k, v in sdet.items()}

    env = sorted((v["environment"], k) for k, v in sdim.items() if v.get("environment") is not None)
    check("QIS012: lowest environment in the fleet, and the only one under 60",
          env[0][1] == "QIS012" and env[0][0] < 60 <= env[1][0],
          f"lowest {env[0][1]} {env[0][0]:.1f}, next {env[1][1]} {env[1][0]:.1f}")

    chg = sorted((v["charging"], k) for k, v in sdim.items() if v.get("charging") is not None)
    check("QIS014: only station at the 10.0 charging floor, next worst 43.9",
          chg[0][1] == "QIS014" and chg[0][0] == 10.0 and chg[1][0] > 40,
          f"floor {chg[0][1]} {chg[0][0]:.1f}, next {chg[1][1]} {chg[1][0]:.1f}")

    rel = sorted((v["reliability"], k) for k, v in sdim.items() if v.get("reliability") is not None)
    check("QIS012 / QIS026 are the two lowest on reliability",
          {rel[0][1], rel[1][1]} == {"QIS012", "QIS026"},
          f"{[(k, round(v, 1)) for v, k in rel[:3]]}")

    bank = collections.defaultdict(list)
    for c in R.list_charger_scores():
        bank[str(c.get("charger_uid") or "").split("-CHG")[0]].append(c)
    crit = {k: sum(1 for c in v if c.get("health_classification") == "CRITICAL") for k, v in bank.items()}
    risky = {k: sum(1 for c in v if c.get("health_classification") in {"AT_RISK", "CRITICAL"})
             for k, v in bank.items()}
    check("QIS018: 4 CRITICAL chargers, more than any other station, and 15 of 15 at risk",
          crit.get("QIS018") == 4 and risky.get("QIS018") == len(bank["QIS018"]) == 15
          and max(v for k, v in crit.items() if k != "QIS018") == 1,
          f"QIS018 {crit.get('QIS018')} CRITICAL / {risky.get('QIS018')} of {len(bank['QIS018'])} at risk; "
          f"next highest CRITICAL {max(v for k, v in crit.items() if k != 'QIS018')}")

    check("QIS014: one of five stations with all 15 chargers at risk",
          risky.get("QIS014") == 15
          and len([k for k in bank if risky[k] == len(bank[k]) == 15]) == 5,
          f"all-at-risk stations: {sorted(k for k in bank if risky[k] == len(bank[k]) == 15)}")

    healthy_ish = sum(1 for c in bank["QIS026"]
                      if c.get("health_classification") in {"HEALTHY", "WATCH"})
    check("QIS026: 13 of 15 chargers HEALTHY or WATCH despite the CRITICAL station score",
          healthy_ish == 13 and sdet["QIS026"]["risk_category"] == "CRITICAL",
          f"{healthy_ish}/15 healthy-or-watch, station {sdet['QIS026']['risk_category']}")

    check("QIS025: 1 at-risk charger against QIS026's 2, and within 0.1 on risk",
          risky.get("QIS025") == 1 and risky.get("QIS026") == 2
          # round() before comparing: these are one-decimal scores, and the raw
          # 82.4 - 82.3 is 0.10000000000000142 in binary float.
          and round(abs(sdet["QIS025"]["risk_score"] - sdet["QIS026"]["risk_score"]), 1) <= 0.1,
          f"QIS025 {risky.get('QIS025')} at risk @ {sdet['QIS025']['risk_score']}, "
          f"QIS026 {risky.get('QIS026')} @ {sdet['QIS026']['risk_score']}")

    check("QIS025: charging dimension materially healthier than its twin",
          sdim["QIS025"]["charging"] > 80 > sdim["QIS026"]["charging"],
          f"QIS025 {sdim['QIS025']['charging']:.1f} vs QIS026 {sdim['QIS026']['charging']:.1f}")

    q1 = bank["QIS001"]
    q1_risky = [c["charger_uid"] for c in q1 if c.get("health_classification") in {"AT_RISK", "CRITICAL"}]
    q1_150 = [c["charger_uid"] for c in q1 if c.get("firmware_version") == "1.5.0"]
    check("QIS001: the only 2 at-risk chargers are the only 2 on firmware 1.5.0, station still P4",
          sorted(q1_risky) == sorted(q1_150) == ["QIS001-CHG10", "QIS001-CHG13"]
          and sdet["QIS001"]["priority"] == "P4",
          f"at-risk {sorted(q1_risky)}, on 1.5.0 {sorted(q1_150)}, station {sdet['QIS001']['priority']}")

    # The cards must not move anything: contributes_uplift is False on all six.
    moved = []
    for sid in ["QIS012", "QIS014", "QIS018", "QIS026", "QIS025", "QIS001"]:
        d = sdet[sid]
        if d["risk_score"] != d["composite_risk_score"] or d["priority"] != d["composite_priority"]:
            moved.append(sid)
        if any(i.get("contributes_uplift") for i in curated_insights_for(sid)):
            moved.append(f"{sid}(uplift=True)")
    check("station cards are context only - no composite movement on any of the six",
          not moved, "6/6 inert" + (f" | moved: {moved}" if moved else ""))

    # ---------- 7. claims added with the page-1 cards (2026-11-05) ----------
    v223 = [a for a, d in det.items() if d.get("firmware_version") == "2.2.3"]
    check("vehicle: the 2.2.3 cohort is 5 vehicles and all 5 are P1",
          len(v223) == 5 and all(det[a].get("priority") == "P1" for a in v223),
          f"{len(v223)} vehicles: {sorted(v223)}")
    vtop = [str(v["asset_id"]) for v in R.get_vehicle_risk_list()][:PAGE]
    check("vehicle: all 5 of the 2.2.3 cohort are on page 1",
          set(v223) <= set(vtop), f"on page 1: {sorted(set(v223) & set(vtop))}")

    bfloor = [a for a, d in det.items() if (d.get("dimension_scores") or {}).get("battery", 100) <= 10.0]
    check("vehicle: exactly 1 of 200 has its battery dimension at the floor",
          len(bfloor) == 1 and bfloor[0] == "EV-2W-1099" and len(det) == 200,
          f"{len(bfloor)} of {len(det)}: {bfloor}")
    cfloor = [a for a, d in det.items() if (d.get("dimension_scores") or {}).get("connectivity", 100) <= 10.0]
    check("vehicle: 3 of 200 are at the connectivity floor", len(cfloor) == 3,
          f"{len(cfloor)}: {sorted(cfloor)}")

    import re as _re
    rl = []
    for a, d in det.items():
        for s in (d.get("detected_signals") or []):
            m = _re.search(r"Range estimate decreased from ([\d.]+) km to ([\d.]+) km", s)
            if m:
                f0, t0 = float(m.group(1)), float(m.group(2))
                rl.append((round(100 * (f0 - t0) / f0, 1), a))
    rl.sort(reverse=True)
    check("vehicle: 8 range-loss vehicles, EV-2W-1192 worst at -56.1%, EV-2W-1182 fourth",
          len(rl) == 8 and rl[0] == (56.1, "EV-2W-1192") and rl[3][1] == "EV-2W-1182",
          f"{len(rl)} vehicles, worst {rl[0]}, fourth {rl[3]}")
    check("vehicle: 4 of the 6 worst range losses are on 2.1.0",
          sum(1 for _, a in rl[:6] if det[a].get("firmware_version") == "2.1.0") == 4,
          str([(a, det[a].get("firmware_version")) for _, a in rl[:6]]))

    hb = R._safe_load("battery_health_scores")
    check("battery: 8 of 3,124 packs at the thermal floor",
          int((hb["thermal_score"] <= 10.0).sum()) == 8,
          f"{int((hb['thermal_score'] <= 10.0).sum())} of {len(hb)}")

    hc = R._safe_load("charger_health_scores")
    # Station-bound only, for the same reason as the rate check above: these
    # counts are claims made in curated cards about the QIS charger bank, and
    # pooling the standalone units into them would make a card's "95 of 384"
    # quietly false while the check still passed.
    sb_uids = {str(c["charger_uid"]) for c in ch if not c.get("standalone")}
    hc_sb = hc[hc["asset_id"].astype(str).isin(sb_uids)] if "asset_id" in hc.columns \
        else hc[hc["charger_uid"].astype(str).isin(sb_uids)]
    for col, want, label in (("thermal_score", 2, "thermal"),
                             ("reliability_score", 10, "reliability"),
                             ("efficiency_score", 95, "efficiency")):
        got = int((hc_sb[col] <= 10.0).sum())
        check(f"charger: {want} of 384 station-bound units at the {label} floor",
              got == want and len(hc_sb) == 384, f"{got} of {len(hc_sb)}")

    q26 = {u: R.get_charger_detail(u) for u in
           sorted(str(c["charger_uid"]) for c in ch if str(c["charger_uid"]).startswith("QIS026-"))}
    cls = {u: next(c for c in ch if str(c["charger_uid"]) == u).get("health_classification") for u in q26}
    old = [u for u in q26 if q26[u].get("firmware_version") == "1.4.2"]
    new = [u for u in q26 if q26[u].get("firmware_version") == "1.5.0"]
    check("charger: QIS026 has 13 units on 1.4.2 with none AT_RISK and 2 on 1.5.0 with both AT_RISK",
          len(old) == 13 and len(new) == 2
          and not any(cls[u] == "AT_RISK" for u in old)
          and all(cls[u] == "AT_RISK" for u in new),
          f"1.4.2: {len(old)} ({sorted({cls[u] for u in old})}), 1.5.0: {len(new)} ({sorted({cls[u] for u in new})})")

    adet = {a: d for a, d in apps}
    for code, want, label in (("device_pressure", 3, "device-pressure"),
                              ("api_degradation", 3, "API-degradation"),
                              ("memory_oom", 3, "OOM")):
        g = [a for a, d in adet.items() if d.get("likely_issue_code") == code]
        check(f"app: {want} {label} cohorts fleet-wide", len(g) == want, f"{len(g)}: {sorted(g)}")
    dp = [a for a, d in adet.items() if d.get("likely_issue_code") == "device_pressure"]
    check("app: all device-pressure cohorts are LOWRAM on 4.11.0",
          all(adet[a].get("device_class") == "LOWRAM"
              and adet[a].get("firmware_version") == "4.11.0" for a in dp),
          str([(a, adet[a].get("device_class"), adet[a].get("firmware_version")) for a in sorted(dp)]))
    ap = [a for a, d in adet.items() if d.get("likely_issue_code") == "api_degradation"]
    check("app: all API-degradation cohorts are on 4.11.0",
          all(adet[a].get("firmware_version") == "4.11.0" for a in ap), f"{sorted(ap)}")
    hi = [a for a, d in adet.items() if d.get("device_class") == "HIGH"]
    hif = [a for a in hi if adet[a].get("likely_issue_code")]
    check("app: only 2 of 39 HIGH cohorts carry a finding, both Bluetooth",
          len(hi) == 39 and len(hif) == 2
          and {adet[a].get("likely_issue_code") for a in hif} == {"ble_degradation"},
          f"{len(hif)} of {len(hi)}: {sorted(hif)}")

    arows = {a["asset_id"]: a for a in R.list_apps()}
    mo, sa = arows.get("APP-AND-13-LOWRAM-MO", {}), arows.get("APP-AND-11-LOWRAM-SA", {})
    check("app: APP-AND-13-LOWRAM-MO has twice the sessions and a lower risk than the SA cohort",
          (mo.get("window_sessions"), sa.get("window_sessions")) == (5024.0, 2518.0)
          and mo.get("risk_score", 99) < sa.get("risk_score", 0),
          f"MO {mo.get('window_sessions')} sess / risk {mo.get('risk_score')}, "
          f"SA {sa.get('window_sessions')} sess / risk {sa.get('risk_score')}")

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
