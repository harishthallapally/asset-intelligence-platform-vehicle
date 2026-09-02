# AI Core Logic

Deep-dive reference for everything under `ai/` — the health, anomaly, risk,
recommendation, scenario-injection, and Copilot logic that POC-03 through
POC-08 of the requirement document ask for. If you just need the shape of
the system, see [`docs/architecture/`](../docs/architecture/) instead; this
document is for anyone who needs to know *why a number came out the way it
did*.

Every engine here runs three times — once per asset type — because a dock's
failure modes, a battery's failure modes, and a station's failure modes
aren't the same thing:

| Asset type | Health/Anomaly/Risk modules | Health dimensions |
|---|---|---|
| Dock/charger (`asset_id`) | `health.py` / `anomaly.py` / `risk.py` | temperature · charging · electrical · connectivity · operational |
| Battery (`battery_id`) | `battery_health.py` / `battery_anomaly.py` / `battery_risk.py` | thermal · cell_balance · capacity · charging_electrical · operational |
| Station (`station_id`) | `station_health.py` / `station_anomaly.py` / `station_risk.py` | throughput · charging · environment · reliability |

All three pipelines share the same math (`compute_dimension_health_scores()`
in `health.py`, `_anomaly_component()` in `anomaly.py`, the risk formula in
`risk.py`) — only the metric lists, weights, and failure-category labels
differ per asset type. This doc explains the math once, against the
dock/charger pipeline, then calls out where a variant diverges.

**Design principle worth stating up front:** every engine here is
rule-based, not a trained/black-box model. That's deliberate, not a
shortcut — §12.1 of the requirement doc bars the Copilot's LLM from ever
computing risk itself, which only works if every number the Copilot explains
is already fully traceable back to a formula. A black-box model would break
that guarantee.

---

## Contents

0. [Shared foundation — features, baselines, and the z-score](#0-shared-foundation--features-baselines-and-the-z-score)
1. [Asset Health Engine (POC-03)](#1-asset-health-engine-poc-03)
2. [Anomaly Detection Engine (POC-04)](#2-anomaly-detection-engine-poc-04)
3. [Predictive Risk Engine (POC-05)](#3-predictive-risk-engine-poc-05)
4. [Recommendation Engine (POC-06)](#4-recommendation-engine-poc-06)
5. [Failure Scenario Engine (POC-02)](#5-failure-scenario-engine-poc-02)
6. [AI Operations Copilot (POC-08)](#6-ai-operations-copilot-poc-08)
7. [Worked example, start to finish](#7-worked-example-start-to-finish)

---

## 0. Shared foundation — features, baselines, and the z-score

Every engine below is downstream of the same three-stage feature pipeline
(`ai/features/`), which itself sits on four raw tables joined through
`station_dock_master` (`ai/ingestion/schemas.py`): `charger_data`,
`battery_data`, `swap_records`, and `peripheral_data`. The join key is
**`(station_id, dock_id)`, never `dock_id` alone** — `dock_id` is only
unique *within* a station (every station has a "D01"), so a bare `dock_id`
join silently merges unrelated docks together the moment a second station
exists (`ai/features/engineering.py`, `_add_asset_id()`).

`ai/features/engineering.py` aggregates raw telemetry into one row per
`(asset_id, date)` — means, maxes, stds, rates, and counts (e.g.
`charger_temperature_mean`, `offline_rate`, `fault_count`). Everything
downstream reads these daily features, never the raw rows.

`ai/features/baselines.py` then turns daily history into three things:

- **`compute_baselines()`** — mean and std per metric per asset, over a
  trailing **60-day window that excludes the most recent 7 days**. This is
  "what normal looks like for *this specific asset*" — not a fleet-wide
  standard, and not influenced by whatever is happening right now (that's
  the point of the 7-day exclusion: a live problem can't drag its own
  baseline toward itself).
- **`compute_latest_window()`** — a 7-day trailing average: "what's
  happening right now."
- **`compute_trends()`** — a 7-day OLS slope per metric: "which direction,
  and how fast." Computed with the closed-form least-squares sum
  (`(nΣxy − ΣxΣy) / (nΣx² − (Σx)²)`) rather than a per-asset regression call,
  for the same reason noted below — it's the difference between one
  vectorized groupby and thousands of individual model fits.

Comparing "right now" against "this asset's own recent normal" (rather than
a fixed absolute threshold) is what requirement §8 means by detecting
"behaviour that deviates from an asset's normal operating baseline" — the
example there (37°C/82min/11.8A, none of which alone crosses a hard
threshold, but which together are abnormal) only works because the
comparison is per-asset and per-metric, via a **z-score**:

```
z = (current − baseline_mean) / baseline_std
```

implemented once in `ai/engines/scoring_utils.py` and reused by every
engine below. One edge case matters: if an asset's baseline std is exactly
0 (a metric that's been perfectly flat for 60 days), dividing by zero is
replaced with `z = ±1.0` (or `0.0` if current equals the mean) — a flat
history still produces a meaningful signal instead of `NaN` or `∞`.

*Performance note, because it shaped how this code is written:* the
scalar version of every formula below (`z_score()`, `deviation_penalty()`)
exists for readability and is what the docstrings/examples describe. The
engines that actually run at fleet scale (`health.py`,
`compute_baselines()`) call **vectorized** twins
(`z_score_vectorized()`, `deviation_penalty_vectorized()`) that compute the
same result as one pandas column operation across every asset at once,
instead of a Python loop calling the scalar version per asset per metric.
Profiling found the naive per-row version to be the dominant cost behind a
slow dashboard at multi-station scale (it's called seven times over just by
the battery health trend chart) — see the comments in `health.py` and
`baselines.py` for the full story, including a specific trap (pandas
silently falling back to slow per-group Python execution for *any* custom
`lambda` inside `.agg()`, even though it looks vectorized) that cost more
than the loop itself did.

---

## 1. Asset Health Engine (POC-03)

**File:** `ai/engines/health.py` (shared engine); `battery_health.py`,
`station_health.py` (per-asset-type weights/checks).

**Purpose:** a single 0–100 "how good is this asset right now" score,
built from weighted dimensions, each backed by one or more raw metric
checks.

### 1.1 Weights and checks, per asset type

**Dock/charger** (`HEALTH_WEIGHTS`, requirements §7.1's own worked weights):

| Dimension | Weight | Checks (metric → direction) |
|---|---|---|
| Temperature | 25% | `charger_temperature_mean` → high_bad · `battery_temperature_mean` → high_bad |
| Charging | 25% | `charging_duration_mean` → high_bad · `efficiency_mean` → low_bad |
| Electrical | 20% | `output_current_std` → either · `cell_voltage_delta_mean` → high_bad |
| Connectivity | 10% | `offline_rate` → high_bad |
| Operational | 20% | `swap_success_rate` → low_bad · `alert_count` → high_bad · `fault_count` → high_bad |

**Battery** (`BATTERY_HEALTH_WEIGHTS`) — no connectivity dimension (that's
the dock's concern), but a dedicated cell-balance and capacity dimension,
because those map directly to the failure modes a swap operator actually
cares about (cell imbalance, capacity loss):

| Dimension | Weight | Checks |
|---|---|---|
| Thermal | 25% | `battery_temperature_mean` → high_bad |
| Cell balance | 20% | `cell_voltage_delta_mean` → high_bad |
| Capacity | 20% | `soh_mean` → low_bad |
| Charging/electrical | 20% | `efficiency_mean` → low_bad · `output_current_std` → either |
| Operational | 15% | `swap_success_rate` → low_bad · `bms_fault_count` → high_bad |

**Station** (`STATION_HEALTH_WEIGHTS`) — maps to §6.4's "Station Performance
Degradation" scenario plus an HVAC-derived environment dimension no other
engine touches:

| Dimension | Weight | Checks |
|---|---|---|
| Throughput | 35% | `swap_count` → low_bad · `swap_success_rate` → low_bad |
| Charging | 20% | `charging_duration_mean` → high_bad · `charger_fault_count` → high_bad |
| Environment | 20% | `hvac_temperature_mean` → high_bad · `hvac_humidity_mean` → high_bad |
| Reliability | 25% | `alert_count` → high_bad · `critical_alert_count` → high_bad |

### 1.2 The math

Each check has a **direction** that says which side of the baseline is bad:

- `high_bad` — only a value *above* baseline costs points (temperature, duration, alert counts)
- `low_bad` — only a value *below* baseline costs points (efficiency, swap success, SOH)
- `either` — deviation in *either* direction costs points (current variability — both "too stable to be real" and "erratic" are suspicious)

Each check turns its z-score into a 0–100 **sub-score** via
`deviation_penalty()`:

```
effective = max(0, z)         if high_bad
effective = max(0, -z)        if low_bad
effective = |z|                if either

penalty = min(100, effective × 15)     # every σ above baseline costs 15 points
sub_score = clamp(100 − penalty, 0, 100)
```

So a metric sitting exactly at baseline scores 100 (no penalty); a metric
~6.7σ into "bad" territory bottoms out at 0. A **dimension score** is the
mean of its checks' sub-scores (or 100 if none of its checks have data for
that asset — a dimension the system can't evaluate doesn't get penalized
for it). The **overall health score** is the weighted sum of dimension
scores, divided by the sum of weights (always 1.0 in this codebase, so this
is a plain weighted average, not a renormalization):

```
health_score = Σ(dimension_score × weight)
```

### 1.3 Classification

```
90–100  HEALTHY
75–89   WATCH        (requirement §7.2's "Normal / Watch")
50–74   AT_RISK
 0–49   CRITICAL
```

Thresholds live in `classify_health()` (`scoring_utils.py`) and are the
single source of truth §7.2 asks to keep "configurable."

### 1.4 Contributing signals

Any individual check whose `|z| ≥ 1.5` gets a human-readable line (e.g.
*"charger temperature mean elevated (+2.3σ)"*), and every fired line for an
asset is joined into `contributing_signals` — this is the text the Asset
360 screen and the Copilot both surface as "why this score." No fired
checks → `"No significant deviations"`.

---

## 2. Anomaly Detection Engine (POC-04)

**File:** `ai/engines/anomaly.py` (shared logic via `_anomaly_component()`);
`battery_anomaly.py`, `station_anomaly.py` (per-asset-type checks).

**Purpose:** requirement §8's example directly — catch a *pattern* of small
deviations across several metrics that, together, are abnormal, even when
no single metric alone crosses a hard threshold.

### 2.1 How it differs from the Health Engine

These two engines look similar (both compare current values to a per-asset
baseline via z-scores) but answer different questions, and it's worth being
precise about the difference:

|  | Health Engine | Anomaly Engine |
|---|---|---|
| Question | "How good is this asset **right now**?" | "How **unusual** is this asset's recent behavior?" |
| Structure | Grouped into weighted dimensions | Every check is an independent, equally-weighted signal |
| Time | Current 7-day window only | Current window **and** 7-day trend slope |
| Output | 0–100 score + classification | 0–100 score + severity + a fired-signal list |

The anomaly score is trend-aware in a way the health score isn't — a metric
that's still inside a "healthy" range but *moving* fast enough shows up
here via `TREND_SIGNALS` before it would ever pull the health score down.

### 2.2 Checks (dock/charger — `ANOMALY_CHECKS`)

| Metric | Direction | Fires as |
|---|---|---|
| `charger_temperature_mean` | high_bad | "Temperature increasing" |
| `charging_duration_mean` | high_bad | "Charging duration increasing" |
| `output_current_std` | either | "Current variability increasing" |
| `efficiency_mean` | low_bad | "Charging efficiency decreasing" |
| `offline_rate` | high_bad | "Connectivity degradation" |
| `alert_count` | high_bad | "Alert frequency increasing" |
| `swap_success_rate` | low_bad | "Swap success declining" |
| `fault_count` | high_bad | "Fault events increasing" |

Plus five **trend signals** (`TREND_SIGNALS`), each keyed off a metric's
7-day OLS slope crossing its own calibrated threshold — e.g.
`charger_temperature_mean_slope ≥ 0.05` fires *"Temperature trend rising"*;
`efficiency_mean_slope ≤ −0.5` fires *"Efficiency trend declining."*

Battery and station anomaly checks follow the identical pattern over their
own metrics (`BATTERY_ANOMALY_CHECKS` / `STATION_ANOMALY_CHECKS` — see the
Predictive Risk category tables in §3.4 for the full per-asset-type list).

### 2.3 The math

For every check, `_anomaly_component(z, direction)` computes:

```
component = max(0, z)      if high_bad
component = max(0, -z)     if low_bad
component = |z|             if either
```

— i.e. the same "effective deviation" as the health engine's penalty
calculation, but left as a raw z-equivalent instead of converted to a
0–100 sub-score. A check **fires** (gets added to `detected_signals`) once
its component reaches `z_threshold = 1.5`. Trend signals fire independently
off their own slope threshold and contribute `|slope / threshold|` as their
component.

Every check that has valid data for the asset — fired or not — contributes
its component to a simple mean, scaled to 0–100:

```
anomaly_score = clamp(min(100, mean(all components) × 20))
```

This averaging is deliberate and worth understanding: because *every*
check counts (not just the ones that fired), a problem isolated to one or
two metrics gets diluted by the rest of the asset's normal-looking
telemetry. That's intentional — it keeps a single noisy metric from
spiking the score alone — but it also means the anomaly score for a
narrow, single-subsystem issue reads lower than you might expect from the
fired signals alone (see §7's worked example for a concrete case).

### 2.4 Severity

```
81–100  CRITICAL
61–80   HIGH
31–60   MEDIUM
 0–30   LOW
```

`classify_anomaly_severity()` in `scoring_utils.py`.

---

## 3. Predictive Risk Engine (POC-05)

**File:** `ai/engines/risk.py` (weights, priority/window maps, and the
dock-level failure-category logic — reused directly by `battery_risk.py`
and `station_risk.py`, which only redefine the category tables).

**Purpose:** turn a health score and an anomaly score into a forward-looking
risk %, a named likely issue, a prediction window, and a field priority —
explicitly framed per §9.3 as an **early warning**, never a confirmed
failure. `risk_note` carries that exact wording on every row all the way
through the API and the Copilot, so it can't get softened or dropped
downstream.

### 3.1 The risk formula

```
health_deficit = 100 − health_score
risk_score = clamp(0.6 × anomaly_score + 0.4 × health_deficit)
```

The 60/40 split (`RISK_WEIGHTS`) is deliberate: the anomaly score already
folds in both current-state deviation *and* recent trend/velocity (§2), so
it carries the larger weight for "is this getting worse." The health score
anchors the estimate to the asset's overall condition, so a single-day
spike on an otherwise healthy asset can't spike risk on its own — it has to
also show up as a sustained health deficit.

### 3.2 Risk category, priority, and prediction window

Risk uses the identical 0–100 banding as anomaly severity, then maps
straight through to a priority and a prediction window (§9.2's
configurable thresholds):

| Risk score | Category | Priority | Prediction window |
|---|---|---|---|
| 81–100 | CRITICAL | P1 | 48 hours |
| 61–80 | HIGH | P2 | 72 hours |
| 31–60 | MODERATE | P3 | 7 days |
| 0–30 | LOW | P4 | No immediate risk — continue monitoring |

The prediction window is a static per-band lookup for this POC
(`PREDICTION_WINDOW_MAP`) rather than a modeled time-to-failure — a
documented simplification, not a hidden one.

### 3.3 Likely-issue attribution — the most intricate piece

Given a risk-worthy asset, which of the four (dock/station) or five
(battery) failure categories is actually responsible? This is a
**deficit-weighted vote across health dimensions**, sharpened by a boost
from unambiguous anomaly signals. Concretely, for the dock/charger engine:

1. **Per-dimension deficit** — `deficit = max(0, 100 − dimension_score)`
   for each of the five health dimensions.
2. **Per-category score** — each failure category maps to a weighted
   combination of dimensions (`CATEGORY_DIMENSION_WEIGHTS`):

   | Category | Dimension weights |
   |---|---|
   | Cooling | temperature 0.7 · electrical 0.3 |
   | Charging | charging 0.7 · electrical 0.3 |
   | Connectivity | connectivity 1.0 |
   | Station performance | operational 1.0 |

   Electrical (current fluctuation) is a genuinely shared signal between
   cooling and charging failures per §6.1/§6.2, so it contributes to both
   at a lower weight rather than owning a category of its own.
   `category_score = Σ(dimension_deficit × weight)`.

3. **Unambiguous-signal boost** — a flat **+25** added to a category if a
   specific anomaly signal known to belong to *only* that category fired
   (`UNAMBIGUOUS_SIGNAL_CATEGORY`, e.g. `"Temperature increasing"` → +25 to
   `cooling`). This exists to correct a real distortion: a *dimension*
   score can be diluted by an unrelated metric sharing that dimension —
   e.g. the temperature dimension is `charger_temperature_mean` **and**
   `battery_temperature_mean` averaged together, so a charger-only spike
   gets pulled toward 100 by the untouched battery reading. The anomaly
   engine's per-metric signal isn't diluted that way, so it's used to
   correct the dimension-level vote rather than replace it.
4. **Pick a winner** — `best_category = argmax(category_scores)`. If its
   score is below `MIN_CATEGORY_DEFICIT = 5.0`, nothing is named
   (`"No dominant issue identified — asset within normal operating
   envelope"`) rather than forcing a low-confidence guess.
5. **`likely_issue_signal_share`** — `best_score / total_of_all_category_scores`,
   reported alongside the label. This is explicitly **a proportion of rule
   inputs, not a statistical confidence interval** — it says "cooling
   accounted for 60% of the combined deficit signal," not "we are 60%
   confident this is cooling." The distinction matters because this number
   reaches the Copilot, which is barred from overstating certainty (§12.3).

If the asset's `risk_category` is `LOW`, this whole procedure is skipped —
naming a specific subsystem off noise-level deviations would be false
precision on an asset that isn't actually at risk.

### 3.4 Failure categories by asset type

**Dock/charger** (`CATEGORY_LABELS` in `risk.py`) — the four §6 scenarios
directly: `cooling`, `charging`, `connectivity`, `station_performance`.

**Battery** (`battery_risk.py`) — five categories mapped to the battery
health dimensions:

| Category | Dimension weights | Unambiguous signal |
|---|---|---|
| Thermal (overheating) | thermal 0.8 · charging_electrical 0.2 | "Battery temperature increasing" |
| Cell voltage imbalance | cell_balance 0.8 · capacity 0.2 | "Cell voltage imbalance increasing" |
| Capacity / SOH degradation | capacity 0.8 · cell_balance 0.2 | "State of health declining" |
| Charging / current anomaly | charging_electrical 0.8 · thermal 0.2 | "Charging efficiency decreasing" |
| Swap / BMS reliability | operational 1.0 | "Swap success declining" |

**Station** (`station_risk.py`) — four categories mapped to §6.4:

| Category | Dimension weights | Unambiguous signal |
|---|---|---|
| Throughput / swap performance | throughput 0.8 · reliability 0.2 | "Station throughput declining" / "Swap success declining" |
| Station-wide charging | charging 0.8 · environment 0.2 | "Charging duration increasing" |
| Environmental (HVAC) | environment 0.8 · charging 0.2 | "Station temperature increasing" |
| Reliability (alert/fault) | reliability 1.0 | "Error events increasing" |

---

## 4. Recommendation Engine (POC-06)

**File:** `ai/engines/recommendations.py` (dock/charger); `battery_recommendations.py`,
`station_recommendations.py` reuse its `SLA_MAP`/`IMPACT_MAP` and only swap
the checklist. `field_actions.py` for §10.3's "Create Field Action."

**Purpose:** pure lookup/derivation over the risk engine's output — this
module computes nothing new, by design, keeping "ML/rules produce
structured results" (§12.1) confined to the engines above it.

### 4.1 Priority → SLA → business impact

Priority comes straight from the risk engine (§3.2); this only attaches the
field-facing wording §10.2 expects:

| Priority | SLA | Business impact |
|---|---|---|
| P1 | Within 12 hours | High |
| P2 | Within 24 hours | Medium |
| P3 | Within 3 days | Low |
| P4 | Routine monitoring — no immediate action required | Low |

Business impact is a **coarse proxy off priority**, not a modeled score —
that would need asset/station criticality data this POC doesn't have.
Documented here so it's never mistaken for something more precise later.

### 4.2 Suggested checks

One checklist per failure category, each ending on *"Review recent error
codes"* per §10.1's "Historical Patterns" input. The dock/charger cooling
checklist is modeled directly on §10.2's own worked example:

> Inspect cooling fan · Check thermal sensor · Inspect cooling
> path/airflow · Check charging module for heat-related wear · Review
> recent error codes

Battery and station checklists follow the same shape over their own
categories (e.g. battery `cell_imbalance` → *"Run a cell-balancing cycle,
inspect BMS cell-balancing circuit, check individual cell voltages..."*;
station `environment` → *"Inspect HVAC system — compressor, fan,
thermostat..."*). An asset with no dominant issue gets a single-item
checklist: *"No action required — operating within normal parameters."*

### 4.3 Field Action creation (§10.3)

`create_field_action()` freezes a recommendation row into a persisted
record: a generated `action_id` (`FA-` + 8 hex chars), the priority/SLA/
checklist/risk numbers *as they were at creation time* (so a later re-score
doesn't retroactively change a field engineer's work order), and
`status = "UNASSIGNED"` — actual engineer assignment is explicitly out of
scope for Phase 1. Backed by a flat Parquet file
(`data/processed/field_actions.parquet`) — adequate for a single-demo-
instance POC; would need a real database (§13.1) once this is multi-user.

---

## 5. Failure Scenario Engine (POC-02)

**File:** `ai/demo/scenarios.py` (signal definitions), `ai/demo/orchestration.py`
(applies them). This is the mechanism behind `POST /demo/inject` — repeatable,
controlled degradation for the demo, per §6/§14.

**The core idea:** injection is defined **relative to the real asset's own
baseline**, not as fixed absolute values, so the same scenario definition
works regardless of which real asset is picked or what its normal operating
range happens to be. This is the same design choice that makes the anomaly
engine per-asset rather than fleet-wide (§0) — it has to be, or an injected
"HIGH severity" scenario would look wildly different in effect from one
asset to the next.

### 5.1 Scenario → metrics

`SCENARIO_METRICS` maps each of the four §6 scenarios to the metrics it
pushes, and which direction:

| Scenario | Metrics pushed |
|---|---|
| Cooling | `charger_temperature_mean` ↑ (unambiguous) · `charging_duration_mean` ↑ · `output_current_std` (either) |
| Charging | `efficiency_mean` ↓ (unambiguous) · `charging_duration_mean` ↑ · `output_current_std` (either) · `fault_count` ↑ |
| Connectivity | `offline_rate` ↑ (unambiguous) · `alert_count` ↑ |
| Station performance | `swap_success_rate` ↓ (unambiguous) · `charging_duration_mean` ↑ · `alert_count` ↑ · `critical_alert_count` ↑ |

### 5.2 Severity as a sigma multiplier

§6.5 gives severity as a named control (Low/Medium/High); each level is a
**sigma multiplier** applied to the asset's own baseline std
(`SEVERITY_SIGMA`):

```
LOW = 5.0σ    MEDIUM = 6.5σ    HIGH = 10.0σ    CRITICAL = 14.0σ
```

Two details make this land correctly in practice rather than in theory:

- **Window dilution.** Injection ramps in linearly across the scenario
  duration, and the scoring window averages over the whole period — so
  only the *final* day actually hits full severity, and the 7-day
  window-average lands at roughly half the nominal sigma. The multipliers
  above are calibrated (empirically, via `scripts/demo_apply_pack.py`) so
  each tier still reliably lands in its intended risk band *after* that
  dilution — LOW still clears the ~1.5σ anomaly-signal threshold (visible,
  but the mildest tier), HIGH is unambiguous.
- **Minimum effective std (`METRIC_STD_FLOOR`).** A real asset whose 60-day
  history happens to be unusually flat has a near-zero std — multiplying
  sigma by ~0 would produce an invisible injection. Each metric has a floor
  std (e.g. `charging_duration_mean`: 30 seconds, `offline_rate`: 0.02) so
  every asset gets a meaningful, visible shift regardless of its own
  history.

Injected values are clamped to their metric's physically valid range
(`METRIC_CLAMP` — a rate can't exceed 1.0, a count can't go negative, cell
voltage delta caps at 0.6V) and duration is bounded to 1–7 days
(`MIN/MAX_DURATION_DAYS`) — capped at 7 specifically so the injected days
stay within `compute_baselines()`'s 7-day exclusion window and never
pollute the asset's *own* recomputed baseline.

### 5.3 Why CRITICAL needs a wider metric set

This is a real, empirically-confirmed subtlety, not a theoretical concern.
The health score is a *weighted average across dimensions*
(§1), and each `SCENARIO_METRICS` list above touches only **one** metric
per dimension. The **other** metric sharing that dimension — e.g.
`battery_temperature_mean`, the cooling scenario's untouched sibling in the
temperature dimension — stays at baseline and pulls the dimension average
back up, which structurally caps the overall health score well above the
CRITICAL (<50) line **no matter how high the sigma goes** on the touched
metric alone.

`CRITICAL_SCENARIO_METRICS` fixes this by also touching each affected
dimension's sibling metric at `severity="CRITICAL"` only — e.g. cooling at
CRITICAL also nudges `battery_temperature_mean` (temperature's sibling),
`efficiency_mean` (charging's sibling), and `cell_voltage_delta_mean`
(electrical's sibling), so the *whole* dimension moves, not just half of
it. This needed care in one specific way: the added metrics are chosen to
avoid anything in `UNAMBIGUOUS_SIGNAL_CATEGORY` (§3.3) that belongs to a
*different* category — e.g. the station-performance CRITICAL set
deliberately excludes `offline_rate` and `efficiency_mean`, because firing
either would silently relabel the scenario's `likely_issue` to
connectivity or charging instead of the intended station-performance
category (confirmed empirically for both before being excluded).

### 5.4 Battery-level injection

`inject_scenario()` and `GET/POST /demo/*` also accept `kind="battery"`, so
a real `battery_id` (e.g. `BAT00994`) can be injected the same way a dock
can — `POST /demo/inject {"asset_id": "BAT00994", "scenario": "charging",
"kind": "battery"}`. `BATTERY_SCENARIO_METRICS` remaps the same four codes
onto battery-appropriate metrics instead of the dock's, since a battery
carries no charger temperature or `offline_rate` of its own:

| Code | Battery metrics touched | `battery_risk.py` category |
|---|---|---|
| `cooling` | `battery_temperature_mean`, `output_current_std` | Thermal (overheating) |
| `charging` | `efficiency_mean`, `charging_duration_mean`, `output_current_std`, `charger_fault_count` | Charging / current anomaly |
| `connectivity` | `bms_fault_count`, `swap_success_rate` | Swap / BMS reliability |
| `station_performance` | `soh_mean`, `cell_voltage_delta_mean` | State of health / capacity degradation |

`station_performance` is repurposed here for capacity/SOH fade — a real
battery failure mode with no dock or station equivalent, reusing the code
rather than forking the API's scenario vocabulary per asset type.

The per-battery equivalent of the Asset 360 telemetry chart is
`GET /batteries/{battery_id}/telemetry` (`get_battery_telemetry()` in
`backend/repository.py`) — it didn't exist before battery injection did,
since there was nothing asset-type-specific to chart per battery until now.

**Known limitation, `severity="CRITICAL"` only:** `likely_issue` for the
`charging` and `connectivity` codes can come back mislabeled as capacity
degradation. Root cause is in `ai/engines/battery_risk.py`'s
`compute_likely_issue()`, not the injection logic: crossing the health<50
line needs a second dimension pushed hard enough that it *also* fires that
dimension's own unambiguous anomaly signal (there's no push strong enough to
matter for the health average but too weak to trigger the signal), which
hands that dimension's own category a fully-boosted score — and under
battery's single-check dimensions that score ties the intended category's,
with `max()` breaking the tie toward whichever category is defined earlier
in `CATEGORY_DIMENSION_WEIGHTS` (never `charging_anomaly` or `operational`,
both defined last). `health_score`, `anomaly_score`, and `risk_score` are
unaffected at every severity — confirmed via
`scripts/validate_battery_degradation_scenario.py`, which also confirms
`HIGH` (the default, and what a demo should use) is correct for all four
codes on any battery. See `BATTERY_CRITICAL_SCENARIO_METRICS`'s docstring in
`ai/demo/scenarios.py` for the full derivation.

---

## 6. AI Operations Copilot (POC-08)

**File:** `ai/copilot/llm.py`.

### 6.1 The one-hop architecture (§12.1)

```
User → Copilot → Tool/API Layer → Operational Data → ML/Rules
     → Structured Result → LLM → Explanation
```

Everything left of "Structured Result" has already happened by the time
this module runs — `backend/repository.py` assembles a context dict from
the engines in §1–§4 before the LLM ever sees a question. `ai/copilot/llm.py`
is only the **last hop**: turn that already-computed, already-traceable
context into a grounded natural-language explanation. It has no access to
raw telemetry, no ability to query anything itself, and no code path that
lets it compute a score — it can only narrate numbers it's handed.

### 6.2 Guardrails (§12.3), enforced in the system prompt

The system prompt is explicit and enumerated, not just "be helpful":

- Use only the data in the JSON context — never invent telemetry, events,
  signals, or scores that aren't present in it.
- Never claim a confirmed or guaranteed failure — preserve the
  early-warning distinction in wording ("early signs suggest," not "this
  asset will fail").
- If the context doesn't contain what's needed, say so rather than
  guessing.
- When citing a number, name the field it came from (e.g. *"anomaly_score:
  42, driven by rising charging duration"*) — so the source data behind
  the answer is always visible, per §12.3's "show source data" requirement.
- Stay concise and operational — the audience is a field team, not a
  general chat user.

### 6.3 Asset resolution

`extract_asset_ids()` matches a regex against the platform's real
`QIS-<station>-<dock>` asset-id scheme (and the requirement doc's own
illustrative `QIS-128` style) **case-insensitively against the actual asset
registry** — so a question that names an asset ID that doesn't exist simply
resolves to nothing, rather than the Copilot guessing at what was meant.

### 6.4 Degrading gracefully

If `ANTHROPIC_API_KEY` isn't configured, `explain()` returns
`{"answer": None, "llm_used": False}` rather than failing the request — the
structured context is already useful on its own (it's real computed data),
and the Copilot's job is to add explanation *on top of* it, not gate access
to it. The same graceful-`None` pattern applies if the LLM call itself
fails, or if the model's `stop_reason` is `"refusal"`.

---

## 7. Worked example, start to finish

A single asset, walked through every engine in order, with the actual
formulas above applied to illustrative (hand-picked, internally consistent)
numbers — not pulled from a real fixture, but arithmetically exact so you
can re-derive every downstream number from the ones before it.

**Setup — asset `QIS-045-12`, a cooling-degradation case.** Baseline (mean,
std) from the asset's own trailing 60 days, vs. its current 7-day window:

| Metric | Baseline mean | Baseline std | Current | z |
|---|---|---|---|---|
| `charger_temperature_mean` | 32.0 | 2.0 | 42.0 | **+5.0** |
| `battery_temperature_mean` (sibling, untouched) | 30.0 | 2.0 | 31.0 | +0.5 |
| `charging_duration_mean` | 70 min | 5 | 95 min | **+5.0** |
| `efficiency_mean` (sibling, untouched) | 90 | 2 | 89.2 | −0.4 |
| `output_current_std` | 0.5 | 0.1 | 1.0 | **+5.0** |
| `cell_voltage_delta_mean` (sibling, untouched) | 0.02 | 0.005 | 0.021 | +0.2 |
| `offline_rate`, `alert_count`, `swap_success_rate`, `fault_count` | — | — | at baseline | ≈0 |

### Health Engine

| Dimension | Checks → sub-scores | Dimension score |
|---|---|---|
| Temperature (25%) | temp: `penalty=min(100,5×15)=75`→**25** · battery temp: `penalty=7.5`→**92.5** | (25+92.5)/2 = **58.75** |
| Charging (25%) | duration: **25** · efficiency: `penalty=0.4×15=6`→**94** | (25+94)/2 = **59.5** |
| Electrical (20%) | current std: **25** · cell delta: **97** | (25+97)/2 = **61** |
| Connectivity (10%) | untouched | **100** |
| Operational (20%) | untouched | ≈**97.5** |

```
health_score = 58.75×.25 + 59.5×.25 + 61×.20 + 100×.10 + 97.5×.20
             = 14.69 + 14.88 + 12.2 + 10 + 19.5 = 71.3
```
→ **71.3, AT_RISK** (50–74).

### Anomaly Engine

Fired checks (component ≥ 1.5): temperature (5.0), charging duration (5.0),
current variability (5.0) — plus their three matching trend slopes, all
ramping upward and also firing (components ≈1.7–1.8 each). Averaged across
**all eleven** dock-level checks (most sitting near 0 since they're
untouched by this scenario — see §2.3 on dilution):

```
mean(components) ≈ 1.82   →   anomaly_score = clamp(1.82 × 20) ≈ 36.4
```
→ **36.4, MEDIUM** severity (31–60).

### Predictive Risk Engine

```
health_deficit = 100 − 71.3 = 28.7
risk_score = clamp(0.6 × 36.4 + 0.4 × 28.7) = clamp(21.84 + 11.48) = 33.3
```
→ **33.3, MODERATE** (31–60) → **P3** → prediction window **7 days**.

**Likely issue:** deficits are temperature 41.25, charging 40.5,
electrical 39, operational ≈2.5. Category scores:
`cooling = 41.25×.7 + 39×.3 = 40.6`, `charging = 40.5×.7 + 39×.3 = 40.05`.
The "Temperature increasing" anomaly signal fired and is unambiguous for
cooling → **+25**, making `cooling = 65.6` vs `charging = 40.05` — cooling
wins clearly. `likely_issue_signal_share = 65.6 / (65.6+40.05+0+2.5) ≈ 0.60`.

→ **"Cooling subsystem degradation," 60% signal share.**

### Recommendation Engine

P3 → SLA **"Within 3 days"** → business impact **Low** → checklist:
*Inspect cooling fan · Check thermal sensor · Inspect cooling path/airflow
· Check charging module for heat-related wear · Review recent error
codes.*

(A HIGH- or CRITICAL-severity injection — or the same drift continuing for
several more days — pushes anomaly and risk further up the bands, through
P2/P1 territory, exactly as §5.2/§5.3 describe.)

### Copilot

Asked *"Why is QIS-045-12 at risk?"*, the Copilot receives this entire
computed context as JSON and is only allowed to narrate it — something like
*"QIS-045-12 is at MODERATE risk (33.3%), driven mainly by rising charger
temperature (+5σ vs. its own baseline) and increasing charging duration.
The pattern points to cooling subsystem degradation (~60% signal share).
This is an early-warning estimate, not a confirmed failure — recommended
within 3 days: inspect the cooling fan and thermal sensor first."* — every
number in that sentence traces back to a line in this document.
