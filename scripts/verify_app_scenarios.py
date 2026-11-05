#!/usr/bin/env python3
"""Verify the software (app) asset type end to end.

Two independent checks, because "the insight is on the page" is the weaker one:

  1. GROUND TRUTH - app_profiles_truth.csv records which cohorts had a fault
     injected and which scenario it was. That file is deliberately NOT in
     ai/ingestion/schemas.py's CSV_FILES or OPTIONAL_CSV_FILES, so the platform
     never ingests it and cannot score against the answer key. Comparing the
     two is therefore a real test: detection rate on the planted cohorts, and
     false positives on the untouched ones.

  2. CURATED CLAIMS - every curated software scenario asserts something
     checkable from /apps alone (a rate, a count, a station attribution). Each
     assertion is re-derived here from the API response rather than trusted.

Usage:
    python3 scripts/verify_app_scenarios.py                  # production
    python3 scripts/verify_app_scenarios.py --base http://localhost:8000
    python3 scripts/verify_app_scenarios.py --truth path/to/app_profiles_truth.csv
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import urllib.request
from pathlib import Path

# Running this as `python scripts/verify_app_scenarios.py` puts scripts/ on
# sys.path, not the repo root, so the `ai.reference_maintenance` import below
# fails. The sibling verifier does the same thing; keep them consistent.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_BASE = "https://asset-intelligence-platform-production-9fac.up.railway.app"
DEFAULT_TRUTH = Path("data/raw_datasets/multi_station_cloud/app_profiles_truth.csv")

# Planted profile -> the likely_issue_code the platform should land on.
PROFILE_TO_CODE = {
    "memory_oom": "memory_oom",
    "anr_blocking": "anr_blocking",
    "ble_degradation": "ble_degradation",
    "api_degradation": "api_degradation",
    "device_pressure": "device_pressure",
}

PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append((PASS if ok else FAIL, name, detail))


def get(base: str, path: str):
    with urllib.request.urlopen(base.rstrip("/") + path, timeout=180) as r:
        return json.load(r)


def read_truth(path: Path) -> list[dict]:
    import csv

    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--truth", type=Path, default=DEFAULT_TRUTH)
    args = ap.parse_args()

    print(f"base:  {args.base}")
    cohorts = get(args.base, "/apps")
    if not isinstance(cohorts, list):
        cohorts = cohorts.get("items", [])
    by_id = {c["asset_id"]: c for c in cohorts}
    print(f"apps:  {len(cohorts)} cohorts\n")

    at_risk = {"P1", "P2", "P3"}
    risky = [c for c in cohorts if c.get("priority") in at_risk]

    # ---------- 1. ground truth ----------
    if args.truth.exists():
        truth = read_truth(args.truth)
        planted = [t for t in truth if t["profile"] != "normal"]
        normal = [t for t in truth if t["profile"] == "normal"]

        hits = 0
        misses = []
        for t in planted:
            c = by_id.get(t["asset_id"])
            want = PROFILE_TO_CODE.get(t["profile"])
            got = (c or {}).get("likely_issue_code")
            if c and got == want:
                hits += 1
            else:
                misses.append(f"{t['asset_id']} planted={t['profile']} got={got}")
        check(
            "ground truth: planted cohorts detected",
            hits >= len(planted) - 1,
            f"{hits}/{len(planted)} correct" + (f" | missed: {'; '.join(misses)}" if misses else ""),
        )

        fp = [t["asset_id"] for t in normal
              if by_id.get(t["asset_id"], {}).get("priority") in {"P1", "P2"}]
        check(
            "ground truth: no false positives on untouched cohorts",
            not fp,
            f"{len(fp)}/{len(normal)} untouched cohorts flagged P1/P2" + (f" -> {fp}" if fp else ""),
        )
    else:
        check("ground truth", False, f"truth file not found at {args.truth} (run from the repo root)")

    # ---------- 2. curated claims ----------
    def code(c):
        return (c or {}).get("likely_issue_code")

    # backend_attribution on APP-IOS-18-MID-AP: API degradation, no version implicated.
    c = by_id.get("APP-IOS-18-MID-AP")
    check(
        "APP-IOS-18-MID-AP: backend, no release implicated",
        bool(c) and code(c) == "api_degradation" and not c.get("attributed_version"),
        f"code={code(c)} attributed_version={(c or {}).get('attributed_version')!r}",
    )

    # cross_asset_attribution on APP-IOS-17-HIGH-AP: BLE pinned to QIS001.
    c = by_id.get("APP-IOS-17-HIGH-AP")
    check(
        "APP-IOS-17-HIGH-AP: BLE attributed to QIS001",
        bool(c) and code(c) == "ble_degradation" and "QIS001" in str(c.get("affected_station_ids")),
        f"code={code(c)} stations={(c or {}).get('affected_station_ids')!r}",
    )

    # release_not_implicated: every iOS cohort on 4.12.0 is clear of a release regression.
    ios = [c for c in cohorts if c.get("platform") == "IOS" and c.get("attributed_version") == "4.12.0"]
    bad = [c["asset_id"] for c in ios if code(c) in {"memory_oom", "anr_blocking"}]
    check(
        "iOS on 4.12.0 carries no ANR/OOM regression",
        bool(ios) and not bad,
        f"{len(ios)} iOS cohorts on 4.12.0, {len(bad)} with ANR/OOM" + (f" -> {bad}" if bad else ""),
    )

    # release_regression breadth: ANR spans LOWRAM + MID, never HIGH.
    anr = [c for c in cohorts if code(c) == "anr_blocking"]
    anr_classes = collections.Counter(c.get("device_class") for c in anr)
    check(
        "ANR on 4.12.0: LOWRAM + MID, no HIGH",
        bool(anr) and anr_classes.get("HIGH", 0) == 0 and anr_classes.get("MID", 0) > 0,
        f"{len(anr)} cohorts {dict(anr_classes)}",
    )

    # os_version_correlation: Android 11-12 materially worse than 13-15.
    andro = [c for c in cohorts if c.get("platform") == "ANDROID"]

    def rate(sel):
        g = [c for c in andro if c.get("os_major") in sel]
        r = [c for c in g if c.get("priority") in at_risk]
        return len(r), len(g), (100.0 * len(r) / len(g) if g else 0.0)

    o_r, o_n, o_pct = rate({11, 11.0, 12, 12.0})
    n_r, n_n, n_pct = rate({13, 13.0, 14, 14.0, 15, 15.0})
    check(
        "Android 11-12 at-risk rate exceeds 13-15 by >=2x",
        o_pct >= 2 * n_pct and n_n > 0,
        f"11-12: {o_r}/{o_n} ({o_pct:.0f}%) vs 13-15: {n_r}/{n_n} ({n_pct:.0f}%)",
    )

    # device_class_correlation: every OOM cohort is LOWRAM.
    oom = [c for c in cohorts if code(c) == "memory_oom"]
    oom_classes = collections.Counter(c.get("device_class") for c in oom)
    check(
        "every OOM cohort is LOWRAM",
        bool(oom) and set(oom_classes) == {"LOWRAM"},
        f"{len(oom)} cohorts {dict(oom_classes)}",
    )

    # pattern_replication: BLE cohorts each pinned to a different single station.
    ble = [c for c in cohorts if code(c) == "ble_degradation"]
    stations = [str(c.get("affected_station_ids")) for c in ble]
    check(
        "BLE cohorts map one-to-one onto distinct stations",
        len(ble) >= 3 and len(set(stations)) == len(ble),
        f"{len(ble)} cohorts -> {sorted(set(stations))}",
    )

    # below_exposure_floor: NOT_SCORED cohorts exist and carry no risk number.
    ns = [c for c in cohorts if c.get("health_classification") == "NOT_SCORED"]
    leaked = [c["asset_id"] for c in ns if c.get("risk_score") is not None]
    check(
        "NOT_SCORED cohorts expose no risk score",
        bool(ns) and not leaked,
        f"{len(ns)} NOT_SCORED, {len(leaked)} leaking a score" + (f" -> {leaked}" if leaked else ""),
    )

    # ---------- 3. the curated scenarios are actually served ----------
    # Derived from the source of truth rather than hardcoded: this list was a
    # literal of nine ids, so the four cohorts added on 2026-11-05 were silently
    # left unguarded and the check still reported a confident "9/9".
    from ai.reference_maintenance import CURATED_INSIGHTS
    expected = sorted(k for k in CURATED_INSIGHTS if k.startswith("APP-"))
    served, empty = [], []
    for a in expected:
        d = get(args.base, f"/apps/{a}")
        (served if (d.get("ai_insights") or []) else empty).append(a)
    check(
        "all curated software scenarios are served",
        not empty,
        f"{len(served)}/{len(expected)} carry ai_insights" + (f" | empty: {empty}" if empty else ""),
    )

    # The negative-control scenario must sit on a cohort with NO planted fault.
    # It previously sat on one where a fault WAS planted and missed, which made
    # a false negative look like evidence of a clean release.
    if args.truth.exists():
        tr = {t["asset_id"]: t["profile"] for t in read_truth(args.truth)}
        anchor_id = "APP-IOS-17-LOWRAM-AP"
        check(
            "negative control is an untouched cohort",
            tr.get(anchor_id) == "normal",
            f"{anchor_id} planted profile = {tr.get(anchor_id)!r} (must be 'normal')",
        )

    # ---------- report ----------
    width = max(len(n) for _, n, _ in results)
    print("-" * (width + 58))
    for status, name, detail in results:
        print(f"  {status}  {name.ljust(width)}  {detail}")
    print("-" * (width + 58))
    failed = sum(1 for s, _, _ in results if s == FAIL)
    print(f"\n  {len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
