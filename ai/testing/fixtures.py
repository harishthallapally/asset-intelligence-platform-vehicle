"""
Synthetic daily-feature fixtures for validating the health/anomaly engines
against a KNOWN pattern, independent of the real sample CSVs.

Why this exists: the real sample dataset (single station, no injected
failure) scores every asset HEALTHY/LOW-anomaly, which is correct but makes
it impossible to eyeball whether the scoring engines actually flag a
degrading asset. These fixtures hand-build a daily_features frame shaped
exactly like ai.features.engineering.build_asset_daily_features's output,
for a "normal" asset and a "degrading" asset, using the four POC-02 failure
scenarios as the degradation pattern. Not a replacement for the real Failure
Scenario Engine (POC-02) / Demo Orchestration (step 8) — just a lightweight
way to sanity-check steps 3+ while those don't exist yet.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# Baseline "normal" operating ranges, from requirements §5.3
NORMAL_RANGES = {
    "charger_temperature_mean": (28.0, 34.0),
    "charging_duration_mean": (3900.0, 4500.0),  # 65-75 min in seconds
    "output_current_mean": (9.0, 11.0),
    "efficiency_mean": (94.0, 98.0),
    "battery_temperature_mean": (28.0, 33.0),
    "cell_voltage_delta_mean": (0.03, 0.08),
    "offline_rate": (0.0, 0.02),
    "swap_success_rate": (0.96, 1.0),
    "alert_count": (0, 1),
    "fault_count": (0, 0),
}

# Per-scenario end-state drift, applied as a linear ramp over the degrade
# window on top of the normal baseline (POC-02 §6.1-6.4 signal lists).
SCENARIO_DRIFT = {
    "cooling": {
        "charger_temperature_mean": (30.0, 40.0),
        "charger_temperature_std": (0.5, 3.0),
        "charging_duration_mean": (4080.0, 5400.0),
        "output_current_std": (0.3, 1.8),
    },
    "charging": {
        "output_current_std": (0.3, 2.2),
        "charging_duration_mean": (4080.0, 5100.0),
        "efficiency_mean": (96.0, 88.0),
        "fault_count": (0, 3),
    },
    "connectivity": {
        "offline_rate": (0.01, 0.35),
        "alert_count": (0, 4),
    },
    "station_performance": {
        "swap_success_rate": (0.98, 0.80),
        "charging_duration_mean": (4080.0, 4900.0),
        "alert_count": (0, 3),
        "critical_alert_count": (0, 2),
    },
}


def _normal_series(days: int, rng: np.random.Generator) -> dict[str, np.ndarray]:
    series: dict[str, np.ndarray] = {}
    for metric, (lo, hi) in NORMAL_RANGES.items():
        mid = (lo + hi) / 2
        spread = (hi - lo) / 4 if hi > lo else 0.0
        series[metric] = rng.normal(mid, spread, size=days).clip(min=0)
    series["charger_temperature_std"] = rng.normal(0.6, 0.15, size=days).clip(min=0.05)
    series["output_current_std"] = rng.normal(0.4, 0.1, size=days).clip(min=0.05)
    series["charger_temperature_max"] = series["charger_temperature_mean"] + rng.normal(2.0, 0.3, size=days)
    series["charging_duration_max"] = series["charging_duration_mean"] + rng.normal(300, 50, size=days)
    series["efficiency_min"] = series["efficiency_mean"] - rng.normal(2.0, 0.5, size=days)
    series["battery_temperature_max"] = series["battery_temperature_mean"] + rng.normal(2.0, 0.3, size=days)
    series["soh_mean"] = rng.normal(93.0, 1.0, size=days)
    series["swap_duration_mean"] = rng.normal(230, 20, size=days)
    series["critical_alert_count"] = np.zeros(days)
    return series


def build_synthetic_daily_features(
    asset_id: str,
    total_days: int = 60,
    degrade_days: int = 5,
    scenario: str | None = None,
    seed: int = 42,
) -> pd.DataFrame:
    """
    Build a daily_features-shaped frame for one synthetic asset:
    `total_days - degrade_days` days of normal noise, followed by a linear
    ramp toward the scenario's failure-state values over `degrade_days`.

    scenario=None returns a purely normal asset (control case).
    """
    rng = np.random.default_rng(seed)
    stable_days = total_days - degrade_days
    dates = pd.date_range(end=pd.Timestamp.today().normalize(), periods=total_days, freq="D")

    series = _normal_series(total_days, rng)

    if scenario is not None:
        drift = SCENARIO_DRIFT[scenario]
        ramp = np.linspace(0.0, 1.0, degrade_days)
        for metric, (start_val, end_val) in drift.items():
            base = series.get(metric, np.full(total_days, start_val))
            degraded = start_val + (end_val - start_val) * ramp
            base = base.copy()
            base[stable_days:] = degraded + rng.normal(0, abs(end_val - start_val) * 0.03, size=degrade_days)
            series[metric] = base

    df = pd.DataFrame(series)
    df.insert(0, "date", dates)
    df.insert(0, "asset_id", asset_id)
    return df


def build_validation_dataset() -> pd.DataFrame:
    """One normal control asset + one asset per POC-02 scenario."""
    frames = [build_synthetic_daily_features("QIS-TEST-NORMAL", scenario=None, seed=1)]
    for i, scenario in enumerate(SCENARIO_DRIFT, start=2):
        frames.append(
            build_synthetic_daily_features(f"QIS-TEST-{scenario.upper()}", scenario=scenario, seed=i)
        )
    return pd.concat(frames, ignore_index=True)
