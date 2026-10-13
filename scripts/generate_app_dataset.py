#!/usr/bin/env python3
"""
Generates the software-asset half of a dataset - app_cohort_master.csv,
app_telemetry.csv, app_exit_events.csv and app_profiles_truth.csv - and writes
them INTO an existing dataset directory alongside the QIS and 2W EV CSVs.

Governed by the V3.0 addendum ("Software Asset Support - Mobile Application as
a Monitored Asset", docs/). Section references below are to that document.

Separate from scripts/generate_vehicle_dataset.py for the same reason that one
is separate from the QIS generator (§30): regenerating software data must never
risk perturbing a working hardware demo. Everything here is aligned to the other
two generators so all asset types score against the same baseline arithmetic:
  - same DATE_START and 91-day window (60-day baseline + 7-day exclude +
    7-day scoring window, per ai/features/baselines.py)
  - same "ramp the degradation over only the final days" principle - a profile
    applied flat across all 91 days is absorbed into the cohort's own baseline
    and scores as perfectly healthy

WHAT A SOFTWARE ASSET IS (§5). The asset is a COHORT - a population of installs
sharing a release-independent execution environment - not the app, not a release
and not an install. The release (app_version) is a time-varying ATTRIBUTE of the
cohort, NOT part of its key: putting the version in the key gives every release a
cold start with no 60-day baseline, so the platform could never score the very
event it exists to detect. Here that decision is visible in the data itself - a
cohort's rows span both releases, and the bad release appears as a step change
against the cohort's own clean history.

Three deliberate elaborations on §7's field list, all permitted by V1.0 §5.2
("additional fields can be added if required"):
  - `rollup_period` - Android rolls up every six hours, iOS daily, because
    MetricKit delivers once per 24h (§9.2). The column makes that asymmetry
    explicit in the data rather than implicit in the row count.

    Six hours rather than the hourly buckets this generator first produced,
    and the reason is worth recording. The feature layer aggregates everything
    to DAILY before anything is scored, so nothing in the platform reads
    sub-daily resolution except §19.4's stability fast lane - whose detection
    window is exactly six hours. Hourly buckets therefore bought nothing any
    consumer used, while costing 317 MB of resident memory in a full
    reset_demo (measured: 572 MB without software assets, 889 MB with, on a
    container that has already been OOM-killed once at 1 GB). Six-hourly
    buckets produce the same daily features, carry the same fast-lane
    resolution, and cut the table by 83%.
  - `version_adoption_share` - §6 defines operational_state as the version "in
    effect for the MAJORITY of the cohort", so a mid-rollout cohort-hour is one
    row carrying the majority version plus the share on it. Degradation scales
    with that share, because only the installs that took the bad release can
    degrade from it.
  - `wifi_session_share` - the concrete numeric realisation of §7's
    `connectivity_type_mix`, which cannot be z-scored as a string.

Metrics a platform genuinely cannot observe are written as EMPTY, not as zero
(§17: the shortfall is carried by confidence, never by silently scoring a
dimension healthy). iOS has no ANR concept and no per-event memory state;
Android has no watchdog termination and cannot distinguish user-requested from
system-stopped exits.

Usage:
    python3 scripts/generate_app_dataset.py
    python3 scripts/generate_app_dataset.py --dataset multi_station --cohorts 60
    python3 scripts/generate_app_dataset.py --installs 90000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from ai.reference import city_for_station  # noqa: E402
from ai.ingestion.schemas import resolve_dataset_file  # noqa: E402
from backend.config import settings  # noqa: E402

# Kept identical to the QIS and 2W EV generators.
DATE_START = pd.Timestamp("2026-07-14 19:00:00")
WINDOW_DAYS = 91
DEGRADE_WINDOW_DAYS = 10
# The last reading must land on the same wall-clock instant every other asset
# type ends on, because ai/features/baselines.py presents that timestamp as the
# dashboard's scored_at (AS_OF_TIME_OF_DAY = 16:00). A software asset two hours
# ahead of the fleet would put the whole demo on two different "as of" times.
WINDOW_END = DATE_START + pd.Timedelta(days=WINDOW_DAYS) - pd.Timedelta(hours=3)  # 2026-10-13 16:00

# Android rollup bucket size. Six hours is §19.4's stability detection window,
# which is the finest granularity anything downstream actually consumes - see
# the module docstring.
ROLLUP_HOURS = 6
BUCKETS_PER_DAY = 24 // ROLLUP_HOURS

COHORT_COUNT = 120          # §4 D5
TOTAL_INSTALLS = 60_000     # fleet-wide install base the cohorts divide up
SESSIONS_PER_INSTALL_DAY = 2.2
SEED = 42

APP_ID = "com.circumcircle.assetintelligence"

# §19.3's exposure floor. Cohorts below this in a detection window are NOT
# SCORED - a state the dashboard must show distinctly from HEALTHY (§24), which
# is why this generator deliberately produces cohorts that fall under it.
EXPOSURE_FLOOR_SESSIONS = 30
FULL_CONFIDENCE_SESSIONS = 200
UNDER_EXPOSURE_COHORTS = 6

# §30: the stable release runs the whole window; the regression is rolled out
# only in the final days, so every cohort has a clean 60-day baseline to be
# judged against and §27's "4.12.0, rolled out 8 days ago" is literally true.
# At 8 days, two days of the rollout land inside the 60-day baseline window
# (which ends 7 days before window end) - 2/60 of the baseline, immaterial.
RELEASE_STABLE = "4.11.0"
RELEASE_BAD = "4.12.0"
BUILD_NUMBERS = {RELEASE_STABLE: 41107, RELEASE_BAD: 41203}
ROLLOUT_DAYS_BEFORE_END = 8
ROLLOUT_CEILING = 0.92      # staged rollouts do not reach 100% inside the window

# Real manufacturers, with shares roughly tracking the Indian Android market.
# A cohort label is an identity, not a claim: this is what Google Play Vitals
# shows a real team, so anonymising it only makes the view harder to read.
#
# The one thing that IS a claim lives below. §9.3's aggressive background
# termination is a real, publicly documented phenomenon in this market, but the
# multiplier here is invented for a synthetic dataset - so it is deliberately
# NOT attached to any named company. It sits on the unattributed OTHER bucket,
# which keeps the device-policy story (rank by manufacturer, recommend a
# battery-optimisation exemption) working end to end without putting a
# fabricated failure rate against a real brand in client-facing output.
ANDROID_BRANDS = {
    "Xiaomi": 0.21, "Samsung": 0.19, "vivo": 0.17,
    "OPPO": 0.13, "realme": 0.12, "Motorola": 0.08, "OTHER": 0.10,
}
IOS_BRAND = "Apple"

# Short codes for the cohort id, so an asset_id stays scannable
# (APP-AND-14-LOWRAM-XI rather than APP-AND-14-LOWRAM-Xiaomi).
BRAND_CODE = {
    "Xiaomi": "XI", "Samsung": "SA", "vivo": "VI",
    "OPPO": "OP", "realme": "RE", "Motorola": "MO", "Apple": "AP",
}
# Too mixed to attribute to one vendor, so it carries no brand in its id.
UNPINNED_BRAND = "OTHER"

AGGRESSIVE_BRAND = UNPINNED_BRAND
AGGRESSIVE_BRAND_MULTIPLIER = 3.4

PLATFORM_SHARE = {"ANDROID": 0.78, "IOS": 0.22}
# A just-released OS major has a tiny population. This is what naturally
# produces the under-exposure cohorts of §24 rather than bolting them on.
ANDROID_OS = {11: 0.06, 12: 0.14, 13: 0.26, 14: 0.34, 15: 0.19, 16: 0.01}
IOS_OS = {16: 0.12, 17: 0.32, 18: 0.55, 19: 0.01}
NEW_OS_MAJORS = {"ANDROID": 16, "IOS": 19}
ANDROID_CLASS = {"LOWRAM": 0.34, "MID": 0.46, "HIGH": 0.20}
IOS_CLASS = {"LOWRAM": 0.10, "MID": 0.48, "HIGH": 0.42}

DEVICE_MODEL_LABEL = {"LOWRAM": "Low-RAM (<3 GB)", "MID": "Mid (3-6 GB)", "HIGH": "High (>6 GB)"}

# Per-cohort severity multiplier on the degradation ramp, cycled across each
# profile cohort. Same reasoning as the 2W EV generator's SEVERITY_TIERS: a
# single uniform severity leaves every degrading asset in a narrow band just
# under the risk threshold, so the fleet has no P1 and the Command Center has
# nothing to rank.
SEVERITY_TIERS = [0.6, 1.0, 1.7, 2.6]

# §11's five scenarios. Most cohorts normal, a minority already drifting, so a
# fresh /demo/reset shows believable variety before anyone calls /demo/inject.
PROFILE_MIX = {
    "normal": 103,
    "memory_oom": 4,        # APP-01
    "anr_blocking": 4,      # APP-02
    "ble_degradation": 3,   # APP-03
    "api_degradation": 3,   # APP-04
    "device_pressure": 3,   # APP-05
}
SCENARIO_IDS = {
    "memory_oom": "APP-01",
    "anr_blocking": "APP-02",
    "ble_degradation": "APP-03",
    "api_degradation": "APP-04",
    "device_pressure": "APP-05",
    "normal": None,
}
# APP-01 and APP-02 are release regressions - they appear WITH the rollout and
# scale with adoption. APP-03/04/05 are environmental and ramp independently of
# it, which is deliberate: if every scenario tracked the release, the platform
# would learn to blame the release for everything and §20's attributed_version
# would be worthless.
RELEASE_DRIVEN = {"memory_oom", "anr_blocking"}

# A driver app's screens, and the screen each failure mode plausibly occurs on.
SCREENS = [
    "HomeScreen", "StationMapScreen", "SwapFlowScanScreen", "SwapFlowConnectScreen",
    "BatteryHandoverScreen", "TripHistoryScreen", "WalletScreen", "ProfileScreen",
]
PROFILE_SCREEN = {
    "memory_oom": "StationMapScreen",
    "anr_blocking": "TripHistoryScreen",
    "ble_degradation": "SwapFlowConnectScreen",
    "api_degradation": "WalletScreen",
    "device_pressure": "SwapFlowScanScreen",
}
TRACE_SIGNATURES = {
    "CRASH_MANAGED": "IllegalStateException at SwapSessionController.onState",
    "CRASH_NATIVE": "SIGSEGV in libble_transport.so",
    "ANR": "Input dispatching timed out in TripHistoryActivity.onCreate",
    "LOW_MEMORY": "OutOfMemoryError at MapTileCache.put",
    "WATCHDOG": "0x8badf00d main thread blocked in SwapSessionController",
    "CPU_LIMIT": "Sustained CPU in LocationStreamWorker",
    "USER_REQUESTED": "",
    "SYSTEM_STOPPED": "",
}

# Healthy fleet baselines. Multipliers by device class where the class genuinely
# changes the physics - a low-RAM device really does crash, stall and hit the
# memory ceiling more often, and that ordering is itself a confirming signal
# when APP-01 degrades LOWRAM cohorts first (§12).
CLASS_FACTOR = {
    "crash":      {"LOWRAM": 1.65, "MID": 1.0, "HIGH": 0.72},
    "anr":        {"LOWRAM": 2.05, "MID": 1.0, "HIGH": 0.68},
    "oom":        {"LOWRAM": 3.10, "MID": 1.0, "HIGH": 0.45},
    "start":      {"LOWRAM": 1.52, "MID": 1.0, "HIGH": 0.76},
    "block":      {"LOWRAM": 1.34, "MID": 1.0, "HIGH": 0.82},
    "pressure":   {"LOWRAM": 3.05, "MID": 1.0, "HIGH": 0.34},
}
BASE_PEAK_RSS_MB = {"LOWRAM": 298.0, "MID": 412.0, "HIGH": 523.0}
BASE_AVAIL_MEM_MB = {"LOWRAM": 430.0, "MID": 1180.0, "HIGH": 2640.0}

BASE = {
    "crash_rate": 0.0022, "anr_rate": 0.00072, "oom_rate": 0.00055,
    "watchdog_rate": 0.00042, "cpu_limit_rate": 0.00011,
    "sys_stopped_rate": 0.0011, "user_requested_rate": 0.0016,
    "handled_per_session": 0.42,
    "cold_start_p50_ms": 980.0, "block_p95_ms": 380.0,
    "slow_frame_rate": 0.035, "frozen_frame_rate": 0.0042,
    "hang_s_per_session": 0.35,
    "cpu_s_per_session": 2.4, "energy_mah_per_hour": 95.0,
    "thermal_share": 0.021, "disk_mb_per_session": 1.1,
    "api_per_session": 11.0, "api_error_rate": 0.0121,
    "api_latency_p95_ms": 640.0, "api_timeout_rate": 0.0038, "retry_rate": 0.020,
    "offline_share": 0.052,
    "ble_success": 0.9655, "ble_disconnect": 0.0305, "ble_gatt_per_attempt": 0.0198,
    "ble_scan_p95_ms": 3800.0,
    "loc_fix_p95_ms": 2600.0, "loc_accuracy_m": 12.0, "permission_denied": 0.031,
    "swap_completion": 0.9550, "force_quit": 0.0205, "session_len_s": 165.0,
    "bg_restricted": 0.041, "low_power_share": 0.122, "wifi_share": 0.168,
}

# The metric each scenario is supposed to move, and which way. Checked on every
# run (see main()): a generator whose scenarios do not separate from their own
# baseline is worse than no generator at all, because the engines would then be
# tuned against data that never contained the pattern they are meant to find.
HEADLINE_METRIC = {
    "memory_oom": ("peak_rss_mb_p95", "up"),
    "anr_blocking": ("main_thread_block_p95_ms", "up"),
    "ble_degradation": ("ble_connect_success_rate", "down"),
    "api_degradation": ("api_error_rate", "up"),
    "device_pressure": ("memory_pressure_critical_share", "up"),
}
# Separation is measured in baseline standard deviations on DAILY aggregates,
# not as a raw ratio, because that is what the platform itself does: scoring
# aggregates telemetry to daily buckets and ai/engines/*_anomaly.py z-scores the
# scoring window against the 60-day baseline. The two units disagree wildly on
# rate metrics - a Bluetooth success rate moving 0.965 -> 0.88 is a ratio of
# only 1.09 but tens of sigma, and judging it by the ratio would hide a signal
# the platform finds trivially. A per-metric check registers at ~1.5 sigma, so
# a demo scenario wants comfortable headroom above that.
MIN_SEPARATION_SIGMA = 3.0

# A driver app's day: swap traffic peaks before the morning shift and again in
# the evening. Normalised to sum to 1.0 across the 24 hours.
DIURNAL = np.array([
    0.012, 0.008, 0.006, 0.006, 0.010, 0.026, 0.058, 0.082,
    0.078, 0.062, 0.050, 0.044, 0.042, 0.040, 0.042, 0.048,
    0.058, 0.074, 0.082, 0.070, 0.052, 0.038, 0.026, 0.018,
])
DIURNAL = DIURNAL / DIURNAL.sum()


def bucket_weight(end_hour: int) -> float:
    """Share of a day's sessions falling in the bucket ENDING at `end_hour`.

    A bucket stamped 16:00 covers 10:00-16:00, so its weight is that slice of
    the hourly curve. Summing the curve rather than resampling it keeps the
    daily total at exactly 1.0 across the four buckets, which is what makes the
    six-hourly and hourly versions produce the same daily features."""
    hours = [(end_hour - k) % 24 for k in range(1, ROLLUP_HOURS + 1)]
    return float(DIURNAL[hours].sum())


# --------------------------------------------------------------------- cohorts


def build_cohort_registry(
    cohort_count: int, total_installs: int, stations: list[str], rng: np.random.Generator
) -> pd.DataFrame:
    """One row per cohort (§5.1), sized by a multiplicative share model.

    The multiplicative model is what gives the fleet a realistic long tail -
    the smallest cohorts (a brand-F high-RAM device on a just-released OS
    major) fall below §19.3's exposure floor by construction rather than by
    being planted, which is the honest way to demonstrate NOT SCORED.
    """
    candidates = []
    for platform, p_share in PLATFORM_SHARE.items():
        os_dist = ANDROID_OS if platform == "ANDROID" else IOS_OS
        cls_dist = ANDROID_CLASS if platform == "ANDROID" else IOS_CLASS
        brands = ANDROID_BRANDS if platform == "ANDROID" else {IOS_BRAND: 1.0}
        plat_code = "AND" if platform == "ANDROID" else "IOS"
        for os_major, os_share in os_dist.items():
            for device_class, cls_share in cls_dist.items():
                for brand, brand_share in brands.items():
                    installs = total_installs * p_share * os_share * cls_share * brand_share
                    if installs < 8:
                        continue
                    # A brand-pinned cohort carries the brand in its id; a
                    # cohort too mixed to attribute to one vendor does not.
                    suffix = "" if brand == UNPINNED_BRAND else f"-{BRAND_CODE[brand]}"
                    candidates.append({
                        "asset_id": f"APP-{plat_code}-{os_major}-{device_class}{suffix}",
                        "platform": platform,
                        "os_major": os_major,
                        "device_class": device_class,
                        "manufacturer": brand,
                        "install_count": int(round(installs)),
                        "_is_new_os": os_major == NEW_OS_MAJORS[platform],
                    })

    candidates.sort(key=lambda c: -c["install_count"])
    small = [c for c in candidates if c["_is_new_os"]][:UNDER_EXPOSURE_COHORTS]
    large = [c for c in candidates if not c["_is_new_os"]][: max(0, cohort_count - len(small))]
    selected = large + small
    if len(selected) < cohort_count:  # --cohorts larger than the cross product
        selected = (large + small)[:cohort_count]

    profiles = _assign_profiles(selected, rng)
    regions = sorted({city_for_station(s) for s in stations})

    rows = []
    # Cycled per profile, not globally. With only three or four cohorts per
    # scenario a global cursor leaves whole scenarios stuck on one tier - the
    # first run put every APP-03 cohort on the weakest tier, which is precisely
    # the scenario §23's cross-asset demo depends on crossing the risk line.
    severity_cursor: dict[str, int] = {}
    for i, c in enumerate(selected):
        profile = profiles[i]
        tier = SEVERITY_TIERS[severity_cursor.get(profile, 0) % len(SEVERITY_TIERS)]
        first_seen = DATE_START - pd.Timedelta(days=int(rng.integers(150, 700)))
        rows.append({
            "asset_id": c["asset_id"],
            "asset_type": "APP_MOBILE",
            "asset_sub_type": c["platform"],
            "app_id": APP_ID,
            "platform": c["platform"],
            "os_major": c["os_major"],
            "device_class": c["device_class"],
            "manufacturer": c["manufacturer"],
            "model": DEVICE_MODEL_LABEL[c["device_class"]],
            "region": regions[i % len(regions)],
            # §6: a software asset has a region but no coordinates. The columns
            # exist so the common asset model keeps one shape across types.
            "latitude": None,
            "longitude": None,
            "install_count": c["install_count"],
            "baseline_app_version": RELEASE_STABLE,
            "installation_date": first_seen.date(),
            # §6: the date the cohort became scorable, not the date it appeared.
            "commissioning_date": (first_seen + pd.Timedelta(days=21)).date(),
            "status": "ACTIVE",
            "_profile": profile,
            "_severity": 0.0 if profile == "normal" else tier,
            "_is_new_os": c["_is_new_os"],
        })
        if profile != "normal":
            severity_cursor[profile] = severity_cursor.get(profile, 0) + 1

    registry = pd.DataFrame(rows)

    # §30: two or three cohorts must carry Bluetooth degradation correlated to
    # SPECIFIC stations, so §23's cross-asset attribution is demonstrable rather
    # than theoretical. Stations are drawn from the dataset's own network.
    registry["_pinned_station"] = None
    ble_rows = registry.index[registry["_profile"] == "ble_degradation"].tolist()
    for n, idx in enumerate(ble_rows):
        registry.loc[idx, "_pinned_station"] = stations[(n * 7) % len(stations)]

    # Release adoption (§30). A staged rollout reaches roughly half the fleet
    # inside the window; the two release-driven profiles always adopt, because
    # a release regression that never shipped to the cohort is not a scenario.
    adopts = rng.random(len(registry)) < 0.55
    adopts |= registry["_profile"].isin(RELEASE_DRIVEN).to_numpy()
    registry["_adopts_bad_release"] = adopts

    return registry


def _assign_profiles(selected: list[dict], rng: np.random.Generator) -> list[str]:
    """Place each scenario on the cohorts where it is physically plausible.

    Random assignment would scatter memory exhaustion onto high-RAM devices and
    aggressive background termination onto a brand that does not do it, which
    makes the dataset's own story incoherent and teaches the engines a
    correlation that does not exist in the field.
    """
    n = len(selected)
    counts = dict(PROFILE_MIX)
    scale = n / sum(PROFILE_MIX.values())
    for name in counts:
        if name != "normal":
            counts[name] = max(1, round(counts[name] * scale))

    profiles = ["normal"] * n
    # Never place a scenario on a cohort too small to show it - a degradation
    # below the exposure floor is unscorable by §19.3 and would look like the
    # platform missing it.
    eligible = [i for i, c in enumerate(selected) if not c["_is_new_os"]]

    def take(tiers: list[list[int]], k: int) -> list[int]:
        """Pick k cohorts, exhausting each preference tier before the next.

        Takes a LIST OF TIERS rather than one concatenated pool. The first
        version concatenated them and then shuffled, which destroyed the very
        preference it was built to express: a device_pressure scenario meant for
        the aggressive-termination bucket's low-RAM cohorts was drawn uniformly
        from every low-RAM cohort instead, and landed on named manufacturers
        that the trait does not belong to. Shuffling happens WITHIN a tier, so
        the choice inside a tier stays arbitrary while the ordering between
        tiers is respected."""
        picked: list[int] = []
        taken: set[int] = set()
        for tier in tiers:
            if len(picked) >= k:
                break
            candidates = [i for i in tier if profiles[i] == "normal" and i not in taken]
            rng.shuffle(candidates)
            for i in candidates:
                if len(picked) >= k:
                    break
                picked.append(i)
                taken.add(i)
        return picked

    lowram = [i for i in eligible if selected[i]["device_class"] == "LOWRAM"]
    aggressive = [i for i in eligible if selected[i]["manufacturer"] == AGGRESSIVE_BRAND]
    android = [i for i in eligible if selected[i]["platform"] == "ANDROID"]

    # APP-05 concentrates on the aggressive-termination brand's low-RAM devices
    # (§9.3), falling back to any low-RAM cohort if that brand has too few.
    for idx in take([[i for i in aggressive if i in lowram], aggressive, lowram], counts["device_pressure"]):
        profiles[idx] = "device_pressure"
    # APP-01 hits the memory ceiling soonest on low-RAM devices (§12).
    for idx in take([lowram, eligible], counts["memory_oom"]):
        profiles[idx] = "memory_oom"
    # APP-02 is Android-primary: iOS has no ANR concept (§8).
    for idx in take([android], counts["anr_blocking"]):
        profiles[idx] = "anr_blocking"
    for idx in take([eligible], counts["ble_degradation"]):
        profiles[idx] = "ble_degradation"
    for idx in take([eligible], counts["api_degradation"]):
        profiles[idx] = "api_degradation"
    return profiles


# ----------------------------------------------------------------- degradation


def ramp_fraction(timestamps: pd.DatetimeIndex, window_end: pd.Timestamp) -> np.ndarray:
    """0 before the degrade window, ramping 0->1 across its final days. Same
    contract as the QIS and 2W EV generators' ramp_fraction()."""
    start = window_end - pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    frac = (timestamps - start) / pd.Timedelta(days=DEGRADE_WINDOW_DAYS)
    return np.clip(np.asarray(frac, dtype=float), 0.0, 1.0)


def adoption_share(timestamps: pd.DatetimeIndex, window_end: pd.Timestamp, adopts: bool) -> np.ndarray:
    """Share of a cohort running the new release, as a staged rollout S-curve.

    This doubles as the ramp for the release-driven profiles (§12, §13): only
    the installs that actually took 4.12.0 can suffer its regression, so the
    degradation a cohort-level rollup sees is diluted by exactly this share.
    That is also why a mid-rollout regression is hard for a human to spot and
    worth detecting automatically.
    """
    if not adopts:
        return np.zeros(len(timestamps))
    start = window_end - pd.Timedelta(days=ROLLOUT_DAYS_BEFORE_END)
    t = np.clip(np.asarray((timestamps - start) / pd.Timedelta(days=ROLLOUT_DAYS_BEFORE_END), dtype=float), 0.0, 1.0)
    return ROLLOUT_CEILING / (1.0 + np.exp(-9.0 * (t - 0.45))) * (t > 0)


def lagged_ramp(ramp: np.ndarray, lag_fraction: float = 0.35) -> np.ndarray:
    """A ramp that starts later and catches up, for a LAGGING indicator.

    §13's whole predictive claim is that main-thread block duration moves days
    before the ANR rate does. If both ramped together there would be nothing to
    predict, and the demo would be asserting a lead time the data does not have.
    """
    return np.clip((ramp - lag_fraction) / (1.0 - lag_fraction), 0.0, 1.0)


# ------------------------------------------------------------------- telemetry


def generate_telemetry(
    registry: pd.DataFrame, window_end: pd.Timestamp, rng: np.random.Generator
) -> pd.DataFrame:
    """One rollup row per cohort per hour (Android) or per day (iOS).

    Vectorised over each cohort's whole timeline rather than looped per hour:
    the per-row quantities here are independent draws around a moving mean, with
    no carried state (unlike vehicle SOC and odometer, which must be stepped),
    so there is nothing to gain from a time loop.
    """
    # Anchored on WINDOW_END and counted backwards, so the final bucket lands
    # exactly on the platform's 16:00 as-of time rather than wherever a forward
    # range from DATE_START happens to stop. The four buckets of a day end at
    # 04:00 / 10:00 / 16:00 / 22:00 and between them cover all 24 hours.
    sub_daily = pd.date_range(
        end=WINDOW_END, periods=WINDOW_DAYS * BUCKETS_PER_DAY, freq=f"{ROLLUP_HOURS}h"
    )
    # iOS rolls up once a day (§9.2), stamped at the same 16:00 as-of time, so
    # both series land in the same final daily bucket.
    daily = pd.date_range(end=WINDOW_END, periods=WINDOW_DAYS, freq="D")

    chunks = []
    for _, c in registry.iterrows():
        is_android = c["platform"] == "ANDROID"
        ts = sub_daily if is_android else daily
        n = len(ts)
        klass = c["device_class"]
        profile = c["_profile"]
        sev = float(c["_severity"])

        # --- exposure ------------------------------------------------------
        daily_sessions = c["install_count"] * SESSIONS_PER_INSTALL_DAY
        if is_android:
            weight = np.array([bucket_weight(h) for h in ts.hour.to_numpy()])
            expected = daily_sessions * weight
        else:
            expected = np.full(n, daily_sessions)
        # Day-to-day demand noise, shared across the hours of a day so a quiet
        # day is quiet all day rather than hour-by-hour white noise.
        day_idx = (ts - ts[0]).days.to_numpy()
        day_noise = rng.normal(1.0, 0.11, day_idx.max() + 1).clip(0.6, 1.5)[day_idx]
        sessions = rng.poisson(np.clip(expected * day_noise, 0.02, None)).astype(int)

        # --- ramps ---------------------------------------------------------
        env_ramp = ramp_fraction(ts, window_end) * sev
        adopt = adoption_share(ts, window_end, bool(c["_adopts_bad_release"]))
        rel_ramp = adopt * sev if profile in RELEASE_DRIVEN else np.zeros(n)
        on_bad = profile == "memory_oom"
        is_anr = profile == "anr_blocking"
        is_ble = profile == "ble_degradation"
        is_api = profile == "api_degradation"
        is_press = profile == "device_pressure"

        # Per-cohort constant offsets so no two cohorts are identical.
        jit = lambda sd: float(rng.normal(1.0, sd))  # noqa: E731
        f_crash = CLASS_FACTOR["crash"][klass] * jit(0.14)
        f_anr = CLASS_FACTOR["anr"][klass] * jit(0.16)
        f_oom = CLASS_FACTOR["oom"][klass] * jit(0.18)
        f_start = CLASS_FACTOR["start"][klass] * jit(0.09)
        f_block = CLASS_FACTOR["block"][klass] * jit(0.11)
        f_press = CLASS_FACTOR["pressure"][klass] * jit(0.15)
        brand_bg = AGGRESSIVE_BRAND_MULTIPLIER if c["manufacturer"] == AGGRESSIVE_BRAND else 1.0

        # A release that is fine for most cohorts still changes something.
        # Without this, "is on 4.12.0" would be a perfect classifier for "is
        # degrading", and the demo would be detecting a label rather than a
        # signal. Mirrors the 2W EV generator's background error-code rate.
        neutral = 1.0 + adopt * 0.03

        def noisy(mean, sd=0.07, lo=0.0):
            return np.clip(np.asarray(mean, dtype=float) * rng.normal(1.0, sd, n), lo, None)

        # --- stability (§10) ------------------------------------------------
        crash_rate = BASE["crash_rate"] * f_crash * neutral
        crash_rate = crash_rate * (1 + rel_ramp * 1.5 * on_bad) * (1 + rel_ramp * 0.5 * is_anr)
        crash_rate = crash_rate * (1 + env_ramp * 1.25 * is_press)
        oom_rate = BASE["oom_rate"] * f_oom * neutral * (1 + rel_ramp * 8.5 * on_bad)
        # §13: ANR lags the main-thread block signal that predicts it.
        anr_ramp = lagged_ramp(rel_ramp / max(sev, 1e-9)) * sev if is_anr else np.zeros(n)
        anr_rate = BASE["anr_rate"] * f_anr * neutral * (1 + anr_ramp * 4.2)
        wd_rate = BASE["watchdog_rate"] * f_anr * (1 + anr_ramp * 3.0 + env_ramp * 1.4 * is_press)
        cpu_rate = BASE["cpu_limit_rate"] * (1 + env_ramp * 2.0 * is_press)
        sys_rate = BASE["sys_stopped_rate"] * brand_bg * f_press * (1 + env_ramp * 5.0 * is_press)
        usr_rate = BASE["user_requested_rate"] * brand_bg * (1 + env_ramp * 3.5 * is_press)

        draw = lambda rate: rng.binomial(sessions, np.clip(rate, 0, 0.9))  # noqa: E731
        crash_sessions = draw(crash_rate)
        oom_exits = draw(oom_rate)
        anr_sessions = draw(anr_rate) if is_android else np.zeros(n, dtype=int)
        watchdog_exits = draw(wd_rate) if not is_android else np.zeros(n, dtype=int)
        cpu_limit_exits = draw(cpu_rate)
        sys_exits = draw(sys_rate) if is_android else np.zeros(n, dtype=int)
        usr_exits = draw(usr_rate) if is_android else np.zeros(n, dtype=int)

        # --- performance -----------------------------------------------------
        cold_p50 = noisy(BASE["cold_start_p50_ms"] * f_start * neutral * (1 + rel_ramp * 0.22 * on_bad), 0.06)
        block_p95 = noisy(BASE["block_p95_ms"] * f_block * neutral * (1 + rel_ramp * 3.6 * is_anr), 0.09)
        frozen = noisy(BASE["frozen_frame_rate"] * f_block * (1 + rel_ramp * 6.0 * is_anr), 0.12)
        slow = noisy(BASE["slow_frame_rate"] * f_block * (1 + rel_ramp * 1.1 * is_anr), 0.10)
        hang = noisy(BASE["hang_s_per_session"] * f_block * (1 + rel_ramp * 4.0 * is_anr), 0.11)

        # --- resources -------------------------------------------------------
        # APP-05's discriminator against APP-01 (§16): the application's own
        # footprint is explicitly NOT touched by device_pressure.
        peak_rss = noisy(BASE_PEAK_RSS_MB[klass] * neutral * (1 + rel_ramp * 0.45 * on_bad), 0.05)
        cpu_s = noisy(BASE["cpu_s_per_session"] * (1 + rel_ramp * 0.3 * on_bad + env_ramp * 0.25 * is_press), 0.09)
        energy = noisy(BASE["energy_mah_per_hour"] * (1 + rel_ramp * 0.18 * on_bad + env_ramp * 0.3 * is_press), 0.08)
        thermal = noisy(BASE["thermal_share"] * (1 + env_ramp * 3.0 * is_press), 0.14)

        # --- network ---------------------------------------------------------
        api_err = noisy(BASE["api_error_rate"] * (1 + env_ramp * 7.0 * is_api), 0.12)
        api_lat = noisy(BASE["api_latency_p95_ms"] * (1 + env_ramp * 1.8 * is_api), 0.08)
        api_to = noisy(BASE["api_timeout_rate"] * (1 + env_ramp * 9.0 * is_api), 0.15)
        retry = noisy(BASE["retry_rate"] * (1 + env_ramp * 4.0 * is_api), 0.12)
        offline = noisy(BASE["offline_share"] * (1 + env_ramp * 1.5 * is_api + env_ramp * 0.4 * is_press), 0.10)

        # --- peripheral -------------------------------------------------------
        ble_success = np.clip(BASE["ble_success"] * (1 - env_ramp * 0.22 * is_ble) * rng.normal(1.0, 0.012, n), 0.3, 1.0)
        ble_attempts = np.maximum(0, rng.poisson(np.clip(sessions * 0.82 * (1 + env_ramp * 0.9 * is_ble), 0, None)))
        ble_gatt = rng.binomial(ble_attempts, np.clip(BASE["ble_gatt_per_attempt"] * (1 + env_ramp * 6.0 * is_ble), 0, 0.9))
        ble_disc = noisy(BASE["ble_disconnect"] * (1 + env_ramp * 3.2 * is_ble), 0.12)
        ble_scan = noisy(BASE["ble_scan_p95_ms"] * (1 + env_ramp * 1.4 * is_ble), 0.09)
        loc_fix = noisy(BASE["loc_fix_p95_ms"] * (1 + env_ramp * 0.5 * is_ble), 0.10)
        loc_acc = noisy(BASE["loc_accuracy_m"], 0.12)
        perm_denied = noisy(BASE["permission_denied"], 0.10)

        # --- operational -------------------------------------------------------
        completion = np.clip(
            BASE["swap_completion"]
            * (1 - env_ramp * 0.18 * is_ble - env_ramp * 0.10 * is_press - rel_ramp * 0.06 * on_bad)
            * rng.normal(1.0, 0.012, n), 0.2, 1.0,
        )
        swap_started = np.maximum(0, rng.poisson(np.clip(sessions * 0.74, 0, None)))
        swap_completed = rng.binomial(swap_started, completion)
        force_quit = noisy(BASE["force_quit"] * (1 + env_ramp * 1.8 * is_press + rel_ramp * 1.2 * is_anr), 0.11)
        sess_len = noisy(BASE["session_len_s"] * (1 - env_ramp * 0.12 * is_ble), 0.08)

        # --- device environment (§9) ---------------------------------------------
        press = np.clip(
            (0.018 * f_press) * (1 + env_ramp * 4.5 * is_press + rel_ramp * 0.5 * on_bad)
            * rng.normal(1.0, 0.13, n), 0.0, 1.0)
        avail = noisy(BASE_AVAIL_MEM_MB[klass] * (1 - env_ramp * 0.55 * is_press), 0.07)
        bg_restricted = np.clip(
            BASE["bg_restricted"] * brand_bg * (1 + env_ramp * 2.5 * is_press) * rng.normal(1.0, 0.12, n), 0, 1)
        low_power = noisy(BASE["low_power_share"] * (1 + env_ramp * 0.6 * is_press), 0.10)
        wifi_share = noisy(BASE["wifi_share"], 0.10)

        majority_bad = adopt >= 0.5
        version = np.where(majority_bad, RELEASE_BAD, RELEASE_STABLE)
        build = np.where(majority_bad, BUILD_NUMBERS[RELEASE_BAD], BUILD_NUMBERS[RELEASE_STABLE])

        empty = np.full(n, np.nan)
        chunks.append(pd.DataFrame({
            "timestamp": ts,
            "asset_id": c["asset_id"],
            "rollup_period": f"{ROLLUP_HOURS}H" if is_android else "DAILY",
            "app_version": version,
            "version_adoption_share": adopt.round(4),
            "build_number": build,
            "sessions": sessions,
            "users": np.maximum(0, (sessions * 0.42).round().astype(int)),
            "foreground_seconds": (sessions * sess_len * 1.3).round().astype(int),
            "crash_sessions": crash_sessions,
            # §8: iOS has no ANR concept; Android has no watchdog termination.
            # Empty, not zero - the difference between "did not happen" and
            # "cannot be observed" is what §17's confidence is carrying.
            "anr_sessions": anr_sessions if is_android else empty,
            "oom_exits": oom_exits,
            "watchdog_exits": watchdog_exits if not is_android else empty,
            "cpu_limit_exits": cpu_limit_exits,
            "system_stopped_exits": sys_exits if is_android else empty,
            "user_requested_exits": usr_exits if is_android else empty,
            "handled_exception_count": rng.poisson(np.clip(sessions * BASE["handled_per_session"], 0, None)),
            "cold_start_p50_ms": cold_p50.round(1),
            "cold_start_p95_ms": (cold_p50 * 2.1).round(1),
            "warm_start_p95_ms": (cold_p50 * 0.94).round(1),
            "slow_frame_rate": slow.round(5),
            "frozen_frame_rate": frozen.round(5),
            "main_thread_block_p95_ms": block_p95.round(1) if is_android else empty,
            "hang_seconds_per_session": hang.round(3),
            "peak_rss_mb_p95": peak_rss.round(1),
            "avg_rss_mb": (peak_rss * 0.68).round(1),
            "cpu_seconds_per_session": cpu_s.round(3),
            "energy_mah_per_hour": energy.round(2),
            "thermal_throttled_share": thermal.round(5),
            "disk_write_mb_per_session": noisy(BASE["disk_mb_per_session"], 0.12).round(3),
            "api_request_count": rng.poisson(np.clip(sessions * BASE["api_per_session"], 0, None)),
            "api_error_rate": api_err.round(5),
            "api_latency_p95_ms": api_lat.round(1),
            "api_timeout_rate": api_to.round(5),
            "retry_rate": retry.round(5),
            "offline_session_share": offline.round(5),
            "ble_connect_attempts": ble_attempts,
            "ble_connect_success_rate": ble_success.round(5),
            "ble_disconnect_rate": ble_disc.round(5),
            "ble_gatt_error_count": ble_gatt,
            "ble_scan_to_connect_p95_ms": ble_scan.round(1),
            "location_fix_p95_ms": loc_fix.round(1),
            "location_accuracy_m_p50": loc_acc.round(2),
            "permission_denied_rate": perm_denied.round(5),
            "swap_flow_started": swap_started,
            "swap_flow_completed": swap_completed,
            "swap_flow_completion_rate": completion.round(5),
            "force_quit_rate": force_quit.round(5),
            "session_length_p50_s": sess_len.round(1),
            "memory_pressure_critical_share": press.round(5),
            "device_available_mem_mb_p50": avail.round(1),
            # §9.2: Android-only. iOS exposes no background-restriction state.
            "background_restricted_share": bg_restricted.round(5) if is_android else empty,
            "low_power_mode_share": low_power.round(5),
            "wifi_session_share": wifi_share.round(5),
            # §7 / §23: the cross-asset join key, populated only where the
            # cohort's Bluetooth activity concentrates on one station.
            "station_id": c["_pinned_station"],
        }))

    return pd.concat(chunks, ignore_index=True).sort_values(["asset_id", "timestamp"]).reset_index(drop=True)


# ----------------------------------------------------------------- exit events


EXIT_COLUMNS = [
    ("crash_sessions", "CRASH_MANAGED"),
    ("oom_exits", "LOW_MEMORY"),
    ("anr_sessions", "ANR"),
    ("watchdog_exits", "WATCHDOG"),
    ("cpu_limit_exits", "CPU_LIMIT"),
    ("system_stopped_exits", "SYSTEM_STOPPED"),
    ("user_requested_exits", "USER_REQUESTED"),
]


def generate_exit_events(
    telemetry: pd.DataFrame, registry: pd.DataFrame, rng: np.random.Generator
) -> pd.DataFrame:
    """Explode the rollup counts into individual labelled termination events (§8).

    NORMAL exits are deliberately not materialised. Every session that does not
    appear here ended normally, and the session count in app_telemetry.csv is
    already the denominator - writing twelve million NORMAL rows would add no
    information and dwarf the dataset.
    """
    meta = registry.set_index("asset_id")
    rows = []
    for count_col, reason in EXIT_COLUMNS:
        counts = telemetry[count_col].fillna(0).to_numpy()
        counts = np.nan_to_num(counts, nan=0.0).astype(int)
        if counts.sum() == 0:
            continue
        idx = np.repeat(telemetry.index.to_numpy(), counts)
        if len(idx) == 0:
            continue
        src = telemetry.loc[idx]
        n = len(src)
        asset_ids = src["asset_id"].to_numpy()
        info = meta.loc[asset_ids]
        profile = info["_profile"].to_numpy()
        klass = info["device_class"].to_numpy()

        # Spread events across the period each rollup COVERS, so the event
        # stream is not a comb of identical timestamps. Backwards from the row's
        # stamp, not forwards: a bucket labelled 16:00 covers the six hours
        # leading up to 16:00, and spreading forwards pushed events up to a day
        # past the window end - which would put exit records after the
        # dashboard's own scored_at and outside every scoring window that reads
        # them.
        span = np.where(
            src["rollup_period"].to_numpy() == f"{ROLLUP_HOURS}H", ROLLUP_HOURS * 3600, 86400
        )
        offset_ns = (rng.random(n) * span * 1e9).astype("int64")
        ts = src["timestamp"].to_numpy() - offset_ns.astype("timedelta64[ns]")
        ts = np.maximum(ts, np.datetime64(DATE_START))

        # The screen a failure occurs on is the screen its scenario implicates;
        # everything else is scattered, so screen_name is evidence rather than
        # a label of the answer.
        scattered = rng.choice(SCREENS, n)
        implicated = np.array([PROFILE_SCREEN.get(p, "") for p in profile])
        use_implicated = (implicated != "") & (rng.random(n) < 0.62)
        screen = np.where(use_implicated, implicated, scattered)

        rss_base = np.array([BASE_PEAK_RSS_MB[k] for k in klass])
        avail_base = np.array([BASE_AVAIL_MEM_MB[k] for k in klass])
        is_android = info["platform"].to_numpy() == "ANDROID"

        rows.append(pd.DataFrame({
            "timestamp": ts,
            "asset_id": asset_ids,
            "app_version": src["app_version"].to_numpy(),
            "platform": info["platform"].to_numpy(),
            "os_version": info["os_major"].to_numpy(),
            "device_brand": info["manufacturer"].to_numpy(),
            "device_class": klass,
            "exit_reason": reason,
            "exit_sub_reason": _sub_reason(reason, profile),
            "importance_at_exit": np.where(rng.random(n) < 0.78, "FOREGROUND", "CACHED"),
            "foreground": rng.random(n) < 0.78,
            # §9.2: memory state at termination is an Android-only signal.
            "rss_at_exit_mb": np.where(
                is_android,
                (rss_base * np.where(reason == "LOW_MEMORY", 1.42, 1.04) * rng.normal(1.0, 0.09, n)).round(1),
                np.nan),
            "available_mem_at_exit_mb": np.where(
                reason == "LOW_MEMORY",
                (avail_base * rng.uniform(0.04, 0.16, n)).round(1),
                (avail_base * rng.normal(0.9, 0.2, n)).clip(30).round(1)),
            "thermal_state": rng.choice(["NOMINAL", "FAIR", "SERIOUS", "CRITICAL"], n, p=[0.74, 0.17, 0.07, 0.02]),
            "low_power_mode": rng.random(n) < 0.14,
            "session_duration_s": (rng.gamma(2.0, 80.0, n)).round(1),
            "screen_name": screen,
            "main_thread_blocked_ms": np.where(
                reason == "ANR", rng.normal(6800, 1500, n).clip(5000).round(0),
                np.where(is_android, rng.normal(420, 160, n).clip(0).round(0), np.nan)),
            "ble_session_active": (profile == "ble_degradation") & (rng.random(n) < 0.55),
            "station_id": src["station_id"].to_numpy(),
            "trace_signature": TRACE_SIGNATURES[reason],
        }))

    events = pd.concat(rows, ignore_index=True).sort_values("timestamp").reset_index(drop=True)
    events.insert(0, "exit_id", [f"EXIT-{i:07d}" for i in range(1, len(events) + 1)])
    return events


def _sub_reason(reason: str, profile: np.ndarray) -> np.ndarray:
    """The platform-reported detail beneath the normalised reason (§8)."""
    table = {
        "CRASH_MANAGED": "UNCAUGHT_EXCEPTION",
        "CRASH_NATIVE": "SIGSEGV",
        "ANR": "INPUT_DISPATCH_TIMEOUT",
        "LOW_MEMORY": "SYSTEM_LMK",
        "WATCHDOG": "MAIN_THREAD_UNRESPONSIVE",
        "CPU_LIMIT": "SUSTAINED_CPU",
        "SYSTEM_STOPPED": "BACKGROUND_POLICY",
        "USER_REQUESTED": "FORCE_STOP",
    }
    return np.full(len(profile), table.get(reason, ""))


# ------------------------------------------------------------------------ main


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", default="multi_station_cloud", help="Dataset directory to add software assets to.")
    parser.add_argument("--cohorts", type=int, default=COHORT_COUNT)
    parser.add_argument("--installs", type=int, default=TOTAL_INSTALLS, help="Fleet-wide install base to divide across cohorts.")
    args = parser.parse_args()

    out_dir = settings.datasets_dir / args.dataset
    if not out_dir.is_dir():
        raise SystemExit(f"No such dataset directory: {out_dir}")
    # Gzipped or plain - the QIS half may be either (see resolve_dataset_file).
    dock_master_path = resolve_dataset_file(out_dir, "station_dock_master.csv")
    if dock_master_path is None:
        raise SystemExit(f"{out_dir} has no station_dock_master.csv - not a dataset directory.")

    stations = sorted(pd.read_csv(dock_master_path)["station_id"].unique().tolist())
    rng = np.random.default_rng(SEED)
    window_end = WINDOW_END

    registry = build_cohort_registry(args.cohorts, args.installs, stations, rng)
    telemetry = generate_telemetry(registry, window_end, rng)
    events = generate_exit_events(telemetry, registry, rng)

    master_cols = [c for c in registry.columns if not c.startswith("_")]
    registry[master_cols].to_csv(out_dir / "app_cohort_master.csv.gz", index=False)
    telemetry.to_csv(out_dir / "app_telemetry.csv.gz", index=False)
    events.to_csv(out_dir / "app_exit_events.csv.gz", index=False)

    # Ground truth for validation only. Deliberately NOT in
    # ai/ingestion/schemas.py's CSV_FILES or OPTIONAL_CSV_FILES, so the platform
    # never ingests it and cannot score against the answer key - same contract
    # as vehicle_profiles_truth.csv.
    # Measured over the last seven CALENDAR days, which is the window
    # ai/features/app_pipeline.py actually scores on. An earlier version used a
    # rolling 7x24h span ending at window_end; because the window ends at 16:00
    # that reaches back into an eighth day, and it disagreed with the engine on
    # two borderline cohorts - the generator calling them scorable while the
    # platform correctly did not.
    scoring_start = (window_end.normalize() - pd.Timedelta(days=6))
    recent = telemetry[telemetry["timestamp"] >= scoring_start]
    daily_sessions = recent.groupby("asset_id")["sessions"].sum() / 7.0
    truth = registry[["asset_id", "_profile", "_severity", "_adopts_bad_release", "_pinned_station"]].rename(
        columns={"_profile": "profile", "_severity": "severity",
                 "_adopts_bad_release": "adopts_bad_release", "_pinned_station": "pinned_station_id"})
    truth["scenario_id"] = truth["profile"].map(SCENARIO_IDS)
    truth["sessions_per_day"] = truth["asset_id"].map(daily_sessions).round(1)
    # Reported against the 6-hour stability detection window of §19.4, which is
    # the window the exposure floor is actually applied in.
    truth["window_sessions"] = (truth["sessions_per_day"] * 7).round()
    truth["below_exposure_floor"] = truth["window_sessions"] < EXPOSURE_FLOOR_SESSIONS * 28
    truth.to_csv(out_dir / "app_profiles_truth.csv", index=False)

    files = ["app_cohort_master.csv.gz", "app_telemetry.csv.gz", "app_exit_events.csv.gz"]
    size_mb = sum((out_dir / f).stat().st_size for f in files) / 1024**2
    print(f"Wrote software-asset data into {out_dir} ({size_mb:.1f} MB)")
    print(f"  app_cohort_master.csv: {len(registry):>8} rows")
    print(f"  app_telemetry.csv:     {len(telemetry):>8} rows")
    print(f"  app_exit_events.csv:   {len(events):>8} rows")
    print(f"  window: {telemetry['timestamp'].min()} -> {telemetry['timestamp'].max()} ({WINDOW_DAYS}d)")

    plat = registry["platform"].value_counts().to_dict()
    rollup = telemetry["rollup_period"].value_counts().to_dict()
    print(f"\n  platforms: {plat}   rollups: {rollup}")
    print(f"  installs: {registry['install_count'].sum():,} across {len(registry)} cohorts "
          f"(largest {registry['install_count'].max():,}, smallest {registry['install_count'].min():,})")

    adopted = int(registry["_adopts_bad_release"].sum())
    print(f"\n  release: {RELEASE_STABLE} fleet-wide; {RELEASE_BAD} rolled out to {adopted}/{len(registry)} cohorts "
          f"over the final {ROLLOUT_DAYS_BEFORE_END} days")

    print("\n  baked-in profiles:")
    for name, count in registry["_profile"].value_counts().items():
        tiers = sorted(float(v) for v in registry[registry["_profile"] == name]["_severity"].unique())
        spread = "" if name == "normal" else f"   {SCENARIO_IDS[name]}  severity {tiers}"
        print(f"    {name:18} {count:>4}{spread}")

    under = truth[truth["below_exposure_floor"]]
    print(f"\n  below §19.3 exposure floor ({EXPOSURE_FLOOR_SESSIONS * 28:,} sessions / 7d window): "
          f"{len(under)} cohorts -> must render as NOT SCORED, never HEALTHY")
    for _, r in under.iterrows():
        print(f"    {r['asset_id']:28} {r['sessions_per_day']:>8.1f} sessions/day")

    pinned = truth[truth["pinned_station_id"].notna()]
    print(f"\n  §23 cross-asset join: {len(pinned)} Bluetooth cohorts pinned to stations")
    for _, r in pinned.iterrows():
        print(f"    {r['asset_id']:28} -> {r['pinned_station_id']}")

    # Separation check. Every scenario is asserted against its own baseline on
    # every run, rather than trusted: these magnitudes are the one thing a
    # tuning change silently breaks, and a scenario that no longer separates
    # looks exactly like a platform that failed to detect it.
    baseline_cut = WINDOW_END - pd.Timedelta(days=7)
    baseline_from = baseline_cut - pd.Timedelta(days=60)

    def separation(asset_id: str, metric: str, direction: str):
        """Replicate the platform's own comparison: daily aggregate, 60-day
        baseline ending 7 days before the window, z-scored scoring window."""
        rows = telemetry.loc[telemetry["asset_id"] == asset_id, ["timestamp", metric]]
        daily = rows.set_index("timestamp")[metric].resample("D").mean().dropna()
        base = daily[(daily.index >= baseline_from) & (daily.index < baseline_cut)]
        tail = daily[daily.index >= baseline_cut]
        if len(base) < 2 or tail.empty or base.std() == 0 or base.mean() == 0:
            return None
        z = (tail.mean() - base.mean()) / base.std()
        ratio = tail.mean() / base.mean()
        return (base.mean(), tail.mean(), ratio, z if direction == "up" else -z)

    weak = []
    print("\n  scenario separation (60-day daily baseline -> 7-day scoring window):")
    for profile, (metric, direction) in HEADLINE_METRIC.items():
        cohorts = registry.loc[registry["_profile"] == profile, ["asset_id", "_severity"]]
        print(f"    {SCENARIO_IDS[profile]}  {metric} ({direction})")
        for _, c in cohorts.iterrows():
            result = separation(c["asset_id"], metric, direction)
            if result is None:
                continue
            base, tail, ratio, z = result
            flag = "" if z >= MIN_SEPARATION_SIGMA else "   <-- WEAK"
            if flag:
                weak.append(c["asset_id"])
            print(f"      {c['asset_id']:28} sev {float(c['_severity']):>3.1f}  "
                  f"{base:>9.4g} -> {tail:>9.4g}   x{ratio:>5.2f}   {z:>6.1f} sigma{flag}")

    # APP-05's whole diagnostic value is that it looks like APP-01 except for
    # this one quantity, so the generator has to prove it actually held it flat.
    press_ids = registry.loc[registry["_profile"] == "device_pressure", "asset_id"]
    for asset_id in press_ids:
        rows = telemetry.loc[telemetry["asset_id"] == asset_id, ["timestamp", "peak_rss_mb_p95"]]
        base = rows.loc[rows["timestamp"] < baseline_cut, "peak_rss_mb_p95"].mean()
        tail = rows.loc[rows["timestamp"] >= baseline_cut, "peak_rss_mb_p95"].mean()
        drift = abs(tail - base) / base
        status = "flat" if drift < 0.05 else f"DRIFTED {drift:.0%} - APP-05 no longer separable from APP-01"
        print(f"\n  APP-05 discriminator on {asset_id}: own peak_rss {base:.0f} -> {tail:.0f} MB ({status})")

    if weak:
        print(f"\n  {len(weak)} cohort(s) below {MIN_SEPARATION_SIGMA} sigma - raise that profile's "
              f"multiplier or severity tier before relying on this dataset: {', '.join(weak)}")
    else:
        print(f"\n  all scenario cohorts separate at >= {MIN_SEPARATION_SIGMA} sigma.")

if __name__ == "__main__":
    main()
