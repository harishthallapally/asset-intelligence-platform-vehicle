"""
Human-readable, value-bearing anomaly signal text.

The anomaly engines detect a deviation and label it in plain English
("Battery temperature increasing"). This turns that label into a sentence that
carries the actual numbers behind it - "Battery temperature increased from
32.0C to 45.0C" - using the metric's baseline mean (the "from") and its current
window value (the "to"), so an operator sees the magnitude, not just the
direction.

signal_subject() strips a signal back to its subject ("Battery temperature"),
whether it is a bare label or an enriched sentence, so the risk engines'
likely-issue attribution (which keys on the signal) keeps working after the
text is enriched.
"""

from __future__ import annotations

# metric -> (unit suffix, decimals, is_fraction_pct). is_fraction_pct means the
# stored value is a 0-1 fraction to render as a percentage.
_UNITS: dict[str, tuple[str, int, bool]] = {
    # temperatures
    "battery_temperature_mean": ("C", 1, False),
    "battery_temperature_max": ("C", 1, False),
    "battery_temperature_std": ("C", 1, False),
    "motor_temperature_mean": ("C", 1, False),
    "motor_temperature_max": ("C", 1, False),
    "charger_temperature_mean": ("C", 1, False),
    "charger_temperature_max": ("C", 1, False),
    "hvac_temperature_mean": ("C", 1, False),
    "hvac_temperature_max": ("C", 1, False),
    # percentages already on a 0-100 scale
    "efficiency_mean": ("%", 1, False),
    "efficiency_min": ("%", 1, False),
    "soh_mean": ("%", 1, False),
    "hvac_humidity_mean": ("%", 1, False),
    # rates/shares stored as 0-1 fractions
    "connectivity_uptime": ("%", 0, True),
    "offline_rate": ("%", 0, True),
    "swap_success_rate": ("%", 0, True),
    # electrical
    "cell_voltage_delta_mean": ("V", 3, False),
    "cell_voltage_delta_max": ("V", 3, False),
    "motor_current_mean": ("A", 1, False),
    "motor_current_max": ("A", 1, False),
    "output_current_mean": ("A", 1, False),
    "output_current_std": ("A", 1, False),
    "output_power_mean": ("kW", 2, False),
    "input_voltage_std": ("V", 2, False),
    # energy / range / speed
    "energy_per_km": (" Wh/km", 1, False),
    "range_full_estimate": (" km", 1, False),
    "vehicle_speed_mean": (" km/h", 1, False),
    "vehicle_speed_max": (" km/h", 1, False),
    "distance_km": (" km", 1, False),
    # durations
    "charging_duration_mean": (" s", 0, False),
    "swap_duration_mean": (" s", 0, False),
    "max_gap_minutes": (" min", 0, False),
    # counts (integers, no unit)
    "comm_error_count": ("", 0, False),
    "error_count": ("", 0, False),
    "deep_discharge_count": ("", 0, False),
    "bms_fault_count": ("", 0, False),
    "charger_fault_count": ("", 0, False),
    "fault_count": ("", 0, False),
    "alert_count": ("", 0, False),
    "critical_alert_count": ("", 0, False),
    "warning_alert_count": ("", 0, False),
    "charge_session_count": ("", 0, False),
    "swap_count": ("", 0, False),
    "door_event_count": ("", 0, False),
    "reading_count": ("", 0, False),
    # --- software asset (V3.0 addendum) ---------------------------------------
    # Failure rates are per-session fractions in the 1e-4..1e-2 range, so the
    # default 1 decimal rendered every one of them as "from 0.0 to 0.0" - a
    # sentence that carried the direction and threw away the magnitude, which is
    # the whole point of enriching the label. Rendered as percentages with two
    # decimals instead: a crash rate moving 0.22% -> 0.96% is legible, and
    # three-nines figures like crash-free sessions still resolve.
    "crash_rate": ("%", 2, True),
    "anr_rate": ("%", 2, True),
    "oom_rate": ("%", 2, True),
    "watchdog_rate": ("%", 2, True),
    "cpu_limit_rate": ("%", 2, True),
    "background_termination_rate": ("%", 2, True),
    "handled_exception_rate": ("%", 2, True),
    "frozen_frame_rate": ("%", 2, True),
    "slow_frame_rate": ("%", 2, True),
    "api_error_rate": ("%", 2, True),
    "api_timeout_rate": ("%", 2, True),
    "retry_rate": ("%", 2, True),
    "ble_gatt_error_rate": ("%", 2, True),
    "ble_disconnect_rate": ("%", 2, True),
    "permission_denied_rate": ("%", 2, True),
    "force_quit_rate": ("%", 2, True),
    # Shares that sit in the percent range already read fine at 0 decimals.
    "ble_connect_success_rate": ("%", 1, True),
    "swap_flow_completion_rate": ("%", 1, True),
    "offline_session_share": ("%", 0, True),
    "thermal_throttled_share": ("%", 0, True),
    "memory_pressure_critical_share": ("%", 0, True),
    "background_restricted_share": ("%", 0, True),
    "low_power_mode_share": ("%", 0, True),
    # durations and sizes
    "cold_start_p50_ms": (" ms", 0, False),
    "cold_start_p95_ms": (" ms", 0, False),
    "warm_start_p95_ms": (" ms", 0, False),
    "main_thread_block_p95_ms": (" ms", 0, False),
    "api_latency_p95_ms": (" ms", 0, False),
    "ble_scan_to_connect_p95_ms": (" ms", 0, False),
    "location_fix_p95_ms": (" ms", 0, False),
    "hang_seconds_per_session": (" s", 2, False),
    "session_length_p50_s": (" s", 0, False),
    "peak_rss_mb_p95": (" MB", 0, False),
    "avg_rss_mb": (" MB", 0, False),
    "device_available_mem_mb_p50": (" MB", 0, False),
    "cpu_seconds_per_session": (" s", 2, False),
    "energy_mah_per_hour": (" mAh/h", 1, False),
    "location_accuracy_m_p50": (" m", 1, False),
}

# Words a signal label / sentence can end its subject with. Stripped to recover
# the bare subject for attribution matching.
_TRAILING_VERBS = {
    "increasing", "increased", "decreasing", "decreased", "declining", "declined",
    "degrading", "degraded", "rising", "rose", "dropping", "dropped",
    "worsening", "worsened", "unstable",
}


def _fmt(value: float, unit: str, decimals: int, is_fraction: bool) -> str:
    v = value * 100.0 if is_fraction else value
    return f"{v:.{decimals}f}{unit}"


# offline_rate is stored as a 0-1 fraction, but it is LABELLED two different
# ways across the engines. The charger engine frames it as "Charger
# connectivity" - the inverse of the stored value - so there it must render as
# the complement (a rising offline_rate reads as connectivity DROPPING). The
# vehicle engine frames it directly as "Offline periods", where the raw rate is
# what the reader wants (offline periods rising from 0% to 25%). So the
# complement is chosen by the LABEL's wording, not by the metric alone -
# complementing an "offline periods" label would make it contradict its own
# direction.
_COMPLEMENT_METRICS = {"offline_rate"}
_COMPLEMENT_SUBJECT_WORDS = ("connectivity", "uptime", "online")


def _wants_complement(metric: str, subject: str) -> bool:
    return metric in _COMPLEMENT_METRICS and any(
        w in subject.lower() for w in _COMPLEMENT_SUBJECT_WORDS
    )


def describe_signal(label: str, metric: str, current: float, baseline_mean: float) -> str:
    """Enrich a fired anomaly label with the from -> to values behind it.

    Falls back to the bare label if the numbers are unusable. The subject is the
    label minus its trailing direction word, so the sentence reads naturally and
    signal_subject() can still recover it."""
    try:
        cur, base = float(current), float(baseline_mean)
    except (TypeError, ValueError):
        return label
    subject = _strip_trailing_verb(label)
    if _wants_complement(metric, subject):
        cur_pct, base_pct = (1.0 - cur) * 100.0, (1.0 - base) * 100.0
        verb = "increased" if cur_pct >= base_pct else "decreased"
        return f"{subject} {verb} from {base_pct:.0f}% to {cur_pct:.0f}%"
    unit, decimals, is_fraction = _UNITS.get(metric, ("", 1, False))
    verb = "increased" if cur >= base else "decreased"
    return f"{subject} {verb} from {_fmt(base, unit, decimals, is_fraction)} to {_fmt(cur, unit, decimals, is_fraction)}"


def _strip_trailing_verb(text: str) -> str:
    words = text.split()
    if words and words[-1].lower() in _TRAILING_VERBS:
        return " ".join(words[:-1])
    return text


def signal_subject(signal: str) -> str:
    """The bare subject of a signal, whether a plain label or an enriched
    sentence - so attribution that keyed on the old label still matches.
    "Battery temperature increasing" and "Battery temperature increased from
    32.0C to 45.0C" both reduce to "battery temperature"."""
    head = signal.split(" from ", 1)[0]  # drop the "... from A to B" tail
    return _strip_trailing_verb(head).strip().lower()
