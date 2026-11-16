"""Pydantic response/request models for the API (POC-07/08 screens)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AssetSummary(BaseModel):
    """One row of the Command Center risk list / Network view / asset list.

    Shaped as the common asset model (Phase 1 addendum §4, ai/asset_model.py)
    so a QIS dock and a 2W EV are the same object to every consumer that only
    wants to list, filter or rank assets. The registry block is identical
    across asset types; `station_id` is a QIS extension and is null for
    vehicles. §4's `risk_level` is served as the pre-existing `risk_category`,
    and §4's `operational_state` as `operational_status` - the same values
    under the names the API already publishes.
    """

    asset_id: str
    # The pack currently in this dock, and its charge. A dock is a location
    # that holds a charge rather than a thing that has one, so these are null
    # when the bay is empty - a real state, not missing data.
    current_battery_id: str | None = None
    soc_percent: float | None = None
    soc_status: str | None = None  # READY | USABLE | LOW | CRITICAL
    asset_type: str | None = None
    asset_sub_type: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    installation_date: str | None = None
    commissioning_date: str | None = None
    manufacture_date: str | None = None
    warranty_months: float | None = None
    warranty_status: str | None = None  # IN_WARRANTY | EXPIRING_SOON | EXPIRED
    firmware_version: str | None = None
    status: str | None = None
    operational_status: str | None = None
    last_seen: str | None = None
    station_id: str | None = None
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None  # when this row's score was last computed


class DimensionScores(BaseModel):
    temperature: float | None = None
    charging: float | None = None
    electrical: float | None = None
    connectivity: float | None = None
    operational: float | None = None


class AssetWarranty(BaseModel):
    """General equipment warranty (time-based) for any asset type. A 2W EV
    additionally carries a battery_warranty (distance + time)."""

    start: str | None = None
    end: str | None = None
    months: float | None = None
    days_remaining: int | None = None
    status: str | None = None
    as_of: str | None = None


class AssetDetail(AssetSummary):
    """Asset 360 screen: summary + health breakdown + risk/recommendation detail."""

    dimension_scores: DimensionScores | None = None
    detected_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None
    warranty: AssetWarranty | None = None


class BatterySummary(BaseModel):
    """One row of a battery risk list / 'Top At Risk Batteries' table.
    Battery-level scoring (ai/engines/battery_*.py) is a separate pipeline
    from the dock-level asset scoring above - a battery moves between docks
    via swaps, so its health follows the battery_id, not whichever dock it's
    currently plugged into. See ai/features/battery_engineering.py."""

    battery_id: str
    # State of charge. Operational state, never a health input - a pack at 15%
    # is discharged, not degraded (see backend/repository.py's SOC section).
    soc_percent: float | None = None
    soc_status: str | None = None  # READY | USABLE | LOW | CRITICAL
    firmware_version: str | None = None
    manufacture_date: str | None = None
    warranty_months: float | None = None
    warranty_status: str | None = None  # IN_WARRANTY | EXPIRING_SOON | EXPIRED
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None  # when this row's score was last computed
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class BatteryDimensionScores(BaseModel):
    thermal: float | None = None
    cell_balance: float | None = None
    capacity: float | None = None
    charging_electrical: float | None = None
    operational: float | None = None


class BatteryDetail(BatterySummary):
    dimension_scores: BatteryDimensionScores | None = None
    detected_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None
    ai_insights: list[AIInsight] = []


class TelemetryPoint(BaseModel):
    date: str
    charger_temperature_mean: float | None = None
    charging_duration_mean: float | None = None
    output_current_mean: float | None = None
    efficiency_mean: float | None = None
    offline_rate: float | None = None
    swap_success_rate: float | None = None
    alert_count: float | None = None


class BatteryTelemetryPoint(BaseModel):
    """Battery equivalent of TelemetryPoint, for a single battery's Asset
    360-style trend chart (POC-07 §11 Screen 3, at battery granularity).
    Different field set from TelemetryPoint - a battery has no charger
    temperature or offline_rate of its own (those are the dock/charger's
    telemetry) but does have cell-balance and state-of-health, which no dock
    metric captures. See get_battery_telemetry() in backend/repository.py."""

    date: str
    battery_temperature_mean: float | None = None
    charging_duration_mean: float | None = None
    efficiency_mean: float | None = None
    output_current_std: float | None = None
    soh_mean: float | None = None
    cell_voltage_delta_mean: float | None = None
    swap_success_rate: float | None = None


class EventItem(BaseModel):
    timestamp: str | None = None
    category: str
    severity: str | None = None
    description: str | None = None


class OperationsSummary(BaseModel):
    """Command Center KPI row."""

    total_assets: int
    healthy: int
    at_risk: int
    critical: int
    predicted_risk: int
    active_incidents: int
    offline: int


class RiskListItem(BaseModel):
    """Predictive Operations screen row - one scored asset of ANY type.

    `asset_type` is STATION | CHARGER | DOCK | BATTERY, and `asset_id` is
    that type's own key (station_id, charger_uid "<station>-<charger>",
    asset_id, or battery_id). `station_id`/`location` are resolved for every
    type so a row is dispatchable on its own - a bare battery id tells a field
    team nothing."""

    asset_type: str
    asset_id: str
    station_id: str | None = None
    location: str | None = None
    risk_score: float
    risk_category: str
    likely_issue: str | None = None
    business_impact: str | None = None
    priority: str
    prediction_window: str | None = None
    scored_at: str | None = None  # when this row's score was last computed


class RecommendationItem(BaseModel):
    asset_id: str
    priority: str
    sla: str
    business_impact: str
    likely_issue: str | None = None
    suggested_checks: list[str]
    risk_score: float
    risk_category: str


class FieldActionCreateRequest(BaseModel):
    asset_id: str


class FieldActionResponse(BaseModel):
    action_id: str
    asset_id: str
    likely_issue_code: str | None = None
    likely_issue: str | None = None
    priority: str
    sla: str
    business_impact: str
    suggested_checks: list[str]
    risk_score: float
    risk_category: str
    status: str
    created_at_utc: str


class CopilotContextRequest(BaseModel):
    question: str
    asset_id: str | None = None


class CopilotContextResponse(BaseModel):
    """
    Structured data only — NOT a natural-language answer. Per POC-08
    architecture (§12.1) the LLM must never compute risk itself; this is the
    "Tool/API Layer -> Structured Result" step. See CopilotAskResponse for
    the LLM-explained version.
    """

    question: str
    asset_id: str | None = None
    context: dict[str, Any]
    note: str


class CopilotAskRequest(BaseModel):
    question: str
    asset_id: str | None = None  # omit to auto-resolve from the question text


class DemoScenario(BaseModel):
    code: str
    label: str


class DatasetInfo(BaseModel):
    """A named raw-CSV dataset under data/raw_datasets/ - a genuinely
    different source, not a variant of the same one (that's /demo/inject)."""

    name: str
    path: str


class DemoResetRequest(BaseModel):
    # Omit (or leave null) to use settings.default_dataset ("normal_operations").
    dataset: str | None = None


class DemoResetResponse(BaseModel):
    reset_at_utc: str
    dataset: str | None = None
    raw_data_dir: str
    asset_count: int
    cleared_field_actions: bool
    health_summary: dict[str, int]
    risk_summary: dict[str, int]
    battery_count: int
    battery_health_summary: dict[str, int]
    battery_risk_summary: dict[str, int]
    station_count: int
    station_health_summary: dict[str, int]
    station_risk_summary: dict[str, int]
    # reset_demo() has returned these since 2W EV shipped, but the response
    # model never declared them, so FastAPI filtered them out of every reply.
    # Declared now alongside the software ones rather than left behind.
    vehicle_count: int = 0
    vehicle_health_summary: dict[str, int] = {}
    vehicle_risk_summary: dict[str, int] = {}
    app_cohort_count: int = 0
    app_health_summary: dict[str, int] = {}
    # §24: reported beside the health summary, not inside it.
    app_not_scored_count: int = 0
    app_risk_summary: dict[str, int] = {}


class DemoInjectRequest(BaseModel):
    """§22's scenario-engine inputs: Asset Type, Asset ID, Scenario, Severity,
    Start Date, Duration."""

    asset_id: str  # dock asset_id "QIS-001-05" | battery_id "BAT00994" | vehicle "EV-2W-1028"
    scenario: str  # dock: cooling|charging|connectivity|station_performance
    #              # vehicle: battery_thermal|battery_performance|motor_thermal|connectivity
    severity: str = "HIGH"  # LOW | MEDIUM | HIGH | CRITICAL
    duration_days: int = 5  # 1-7, clamped server-side
    kind: str = "dock"  # dock (default) | battery | vehicle - see inject_scenario()
    # ISO date. Omit to use the asset's most recent `duration_days`, which is
    # what a live demo wants; set it to stage a scenario that began earlier.
    start_date: str | None = None


class DemoInjectResponse(BaseModel):
    asset_id: str
    kind: str
    scenario: str
    scenario_label: str
    severity: str
    duration_days: int
    window_start: str
    window_end: str
    # False when the placed window falls entirely outside the 7-day scoring
    # window, so the injection is recorded but moves no current score.
    visible_in_scoring_window: bool
    metrics_perturbed: list[str]
    health_score: float
    health_classification: str
    anomaly_score: float
    anomaly_severity: str
    risk_score: float
    risk_category: str
    likely_issue: str | None = None
    priority: str


class DemoApplyPackRequest(BaseModel):
    csv_path: str | None = None  # defaults to data/demo/scenario_pack.csv


class DemoApplyPackResponse(BaseModel):
    applied: list[DemoInjectResponse]
    errors: list[dict[str, str]]


class CopilotAskResponse(BaseModel):
    """
    Full Copilot answer (§12.2): a natural-language explanation grounded in
    `context`, which is always returned alongside it so the source data is
    visible (§12.3's "show source data behind recommendations" guardrail).
    `answer` is null (not an error) when no LLM is configured or the call
    failed — `context` on its own is still a valid, useful response.
    """

    question: str
    resolved_asset_ids: list[str]
    answer: str | None
    llm_used: bool
    note: str
    context: dict[str, Any]


# ---------------------------------------------------------------------------
# Fleet-wide: stations, chargers, battery fleet summary, alerts, failure
# reasons, and the Command Center dashboard aggregator.
# ---------------------------------------------------------------------------


class ChargerStatus(BaseModel):
    charger_id: str
    # Fleet-unique "<station_id>-<charger_id>" - charger_id alone repeats
    # across stations, so this is the key /chargers/{charger_uid} expects.
    charger_uid: str | None = None
    dock_id: str | None = None
    station_id: str | None = None
    location: str | None = None  # "City, State", or the site address for a standalone unit
    # ---- standalone chargers (no station, no dock) ----
    # True for a unit at a fleet depot, customer site, roadside kiosk or yard
    # rather than in a station's dock. station_id and dock_id are null on
    # those rows, so render off this flag rather than off a missing station.
    standalone: bool = False
    site_code: str | None = None       # WFD / BHI / GGN / HSR / CHN / PNQ
    site_name: str | None = None       # "Bhiwandi Logistics Park"
    site_type: str | None = None       # fleet_depot | customer_site | roadside_kiosk | logistics_yard | plant
    commissioned_date: str | None = None
    rated_power_kw: float | None = None
    online: bool
    faulty: bool
    last_seen: str | None = None

    # The asset's own predictive score (see the *_scores endpoints for the
    # same fields standalone). Null for an asset the engine could not score.
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class ChargersSummary(BaseModel):
    total: int
    online: int
    offline: int
    faulty: int


class StationOverview(BaseModel):
    station_id: str
    location: str | None = None  # "City, State" - see ai/reference.py
    dock_count: int
    chargers_online: int
    chargers_offline: int
    online: bool
    # Mean of THIS station's docks' scores - a rollup of its parts. Distinct
    # from `health_score` below, which is the station engine's own score for
    # the station as a single asset. They will not match and neither is
    # derived from the other.
    avg_health_score: float | None = None
    healthy_docks: int
    watch_docks: int
    at_risk_docks: int
    critical_docks: int
    high_risk_docks: int

    # The asset's own predictive score (see the *_scores endpoints for the
    # same fields standalone). Null for an asset the engine could not score.
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None


class StationDimensionScores(BaseModel):
    throughput: float | None = None
    charging: float | None = None
    environment: float | None = None
    reliability: float | None = None


class AIInsight(BaseModel):
    """One non-telemetry finding attached to a station. `category` is
    maintenance_due | seasonal_recurrence | frequent_failure |
    regional_connectivity | seasonal_climate; `basis` says where it came from
    so it is never mistaken for a measured deviation."""

    category: str
    label: str
    severity: str  # HIGH | MODERATE | LOW
    basis: str
    # False = shown on the page but deliberately does not move the composite
    # priority, because its horizon is months out (e.g. the winter projection).
    contributes_uplift: bool = True
    headline: str
    detail: str | None = None
    recommended_action: str | None = None
    note: str | None = None


class StationCompositeRisk(BaseModel):
    """Telemetry risk plus the AI-insight overlay. The plain risk_score /
    risk_category / priority fields alongside these stay purely
    telemetry-derived - see ai/engines/station_insights.py."""

    insight_count: int = 0
    risk_uplift: float = 0.0
    composite_risk_score: float | None = None
    composite_risk_category: str | None = None
    composite_priority: str | None = None
    composite_prediction_window: str | None = None
    composite_escalated: bool = False
    uplift_reasons: list[str] = []


class StationScoreSummary(BaseModel):
    """One row of the station risk-ranked list - the station's own
    predictive score (ai/engines/station_*.py), as opposed to StationOverview
    above which is a physical rollup of that station's docks/chargers."""

    station_id: str
    location: str | None = None  # "City, State" - see ai/reference.py
    # Charge position on site. A station can be in perfect health and still
    # have nothing charged to hand out, which no health score can say.
    batteries_on_site: int | None = None
    batteries_ready: int | None = None
    average_soc_percent: float | None = None
    min_soc_percent: float | None = None
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None  # when this row's score was last computed
    # Composite = telemetry risk + the AI-insight overlay. Present on the list
    # as well as the detail so two screens can never disagree on priority.
    insight_count: int = 0
    # LOW-severity, non-escalating insights hidden from ai_insights - fetch
    # them with ?include_context=true on the station detail.
    context_insight_count: int = 0
    risk_uplift: float = 0.0
    composite_risk_score: float | None = None
    composite_risk_category: str | None = None
    composite_priority: str | None = None
    composite_prediction_window: str | None = None
    composite_escalated: bool = False
    uplift_reasons: list[str] = []
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class StationScoreDetail(StationScoreSummary):
    dimension_scores: StationDimensionScores | None = None
    # Telemetry anomaly signals ONLY - the non-telemetry findings live in
    # ai_insights/insight_signals below, deliberately not merged in here.
    detected_signals: list[str] = []
    ai_insights: list[AIInsight] = []
    insight_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None


class StationsSummary(BaseModel):
    total: int
    online: int
    offline: int


class BatteryFleetSummary(BaseModel):
    """Overall Health Score + Asset Health Distribution + AI Risk Summary,
    all computed at battery granularity. `maintenance_due` is intentionally
    absent - no maintenance-schedule data source exists yet (see
    high_risk_count/predicted_failure_count docstring in repository.py)."""

    # Charge position of the fleet. `ready_count` is the actionable one: how
    # many units are at or above the swap-ready threshold right now. SOC never
    # feeds a health score - see backend/repository.py's SOC section.
    average_soc_percent: float | None = None
    min_soc_percent: float | None = None
    ready_count: int = 0
    low_count: int = 0
    critical_count: int = 0
    unknown_soc_count: int = 0
    overall_health_score: float | None = None
    overall_health_classification: str | None = None
    total: int
    healthy: int
    watch: int
    at_risk: int
    critical: int
    offline: int
    high_risk_count: int
    predicted_failure_count: int


class FleetAlert(BaseModel):
    timestamp: str | None = None
    category: str  # CHARGER_FAULT | BMS_FAULT | STATION_ALERT | SWAP_FAILURE
    severity: str
    entity_type: str  # charger | battery | station
    entity_id: str | None = None
    station_id: str | None = None
    description: str | None = None


class FailureReason(BaseModel):
    reason: str
    count: int
    percent: float


class DistributionBucket(BaseModel):
    count: int
    percent: float


class AssetTypeHealthDistribution(BaseModel):
    """One asset class's slice of AssetHealthDistribution.by_asset_type -
    e.g. the "battery" entry from get_battery_health_distribution()."""

    total: int
    healthy: DistributionBucket
    warning: DistributionBucket
    critical: DistributionBucket
    offline: DistributionBucket
    # V3.0 addendum §24. Counted in that type's own `total` but deliberately
    # outside its three health bands: a cohort below §19.3's exposure floor is
    # one the platform cannot see, which is not the same claim as "healthy" and
    # must never render as one. Defaults to an empty bucket because only the
    # software asset type can currently be in this state - and software is
    # reported beside the pooled fleet total rather than inside it, so the
    # top-level bucket is always zero (see get_fleet_health_distribution()).
    not_scored: DistributionBucket = DistributionBucket(count=0, percent=0.0)


class AssetHealthDistribution(BaseModel):
    """Dashboard 'Asset Health Distribution' donut, pooled across every
    asset class in the sample data (battery, charger, station) - see
    get_fleet_health_distribution() in backend/repository.py.
    `by_asset_type` carries the per-class counts behind the pooled total."""

    total: int
    as_of: str | None = None  # when the underlying scores were last computed
    healthy: DistributionBucket
    warning: DistributionBucket
    critical: DistributionBucket
    offline: DistributionBucket
    not_scored: DistributionBucket = DistributionBucket(count=0, percent=0.0)
    by_asset_type: dict[str, AssetTypeHealthDistribution]


class RiskSummaryMetric(BaseModel):
    count: int
    percent: float
    note: str | None = None


class AssetTypeRiskSummary(BaseModel):
    """One asset class's slice of AIRiskSummary.by_asset_type - e.g. the
    "battery" entry from get_battery_risk_summary(). Unlike the top-level
    metric, no per-metric `note` here - see AIRiskSummary.maintenance_due
    for the single explanatory note covering every asset type."""

    total: int
    high_risk_assets: DistributionBucket
    maintenance_due: DistributionBucket
    predicted_failures: DistributionBucket


class AIRiskSummary(BaseModel):
    """Dashboard 'AI Risk Summary (Next 24 Hrs)' tile, pooled across every
    asset class in the sample data (battery, charger, station) - see
    get_fleet_risk_summary() in backend/repository.py. `maintenance_due` is
    an approximation, not a real maintenance-schedule figure - see its
    `note`. `by_asset_type` carries the per-class counts behind the pooled
    total."""

    total: int
    window: str
    as_of: str | None = None  # when the underlying scores were last computed
    high_risk_assets: RiskSummaryMetric
    maintenance_due: RiskSummaryMetric
    predicted_failures: RiskSummaryMetric
    by_asset_type: dict[str, AssetTypeRiskSummary]


class BatteryHealthTrendPoint(BaseModel):
    """One day of the 'Battery Health Trend (Overall)' line chart. See
    get_battery_health_trend() in backend/repository.py."""

    date: str
    total: int
    healthy_count: int
    healthy_percent: float | None = None
    warning_count: int
    warning_percent: float | None = None
    critical_count: int
    critical_percent: float | None = None


class PredictiveWarning(BaseModel):
    """One row of the cross-fleet Predictive Warnings feed - spans every
    asset type in the sample data (Station, Dock, Charger, Battery), not
    just batteries/chargers. See get_predictive_warnings() in
    backend/repository.py."""

    asset_type: str  # STATION | DOCK | CHARGER | BATTERY
    asset_id: str
    location: str | None = None
    risk_score: float
    risk_category: str
    priority: str
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None  # when this row's score was last computed


class DashboardCommandCenter(BaseModel):
    """Everything Screen 1 needs in one call. A thin bundle over the
    individual endpoints below it, not a separate computation - see
    get_dashboard_command_center() in backend/repository.py."""

    asset_counts: "AssetTypeCounts"
    stations: StationsSummary
    chargers: ChargersSummary
    batteries: BatteryFleetSummary
    vehicles: "VehicleFleetSummary"
    apps: "AppFleetSummary"
    asset_health_distribution: AssetHealthDistribution
    ai_risk_summary: AIRiskSummary
    battery_health_trend: list[BatteryHealthTrendPoint]
    top_critical_alerts: list[FleetAlert]
    top_at_risk_batteries: list[BatterySummary]
    top_at_risk_vehicles: list["VehicleSummary"]
    top_at_risk_apps: list["AppSummary"]
    top_failure_reasons: list[FailureReason]


# ---------------------------------------------------------------------------
# Charger scoring (ai/engines/charger_*.py) - the charger UNIT's own score,
# distinct from ChargerStatus above (raw comms/fault state) and from the
# dock-level asset score. See ai/features/charger_engineering.py for why the
# two are deliberately separate engines despite charger:dock being 1:1.
# ---------------------------------------------------------------------------


class ChargerDimensionScores(BaseModel):
    thermal: float | None = None
    power_delivery: float | None = None
    efficiency: float | None = None
    supply: float | None = None
    reliability: float | None = None


class ChargerCurrentBattery(BaseModel):
    battery_id: str
    charger_status: str | None = None
    charging_soc_percent: float | None = None
    last_seen: str | None = None
    health_score: float | None = None
    health_classification: str | None = None


class ChargerBatteryHistoryEntry(BaseModel):
    battery_id: str
    charger_status: str | None = None
    charging_soc_percent: float | None = None
    last_seen: str | None = None


class ChargerScoreSummary(BaseModel):
    """One row of the charger risk-ranked list.

    `charger_uid` is the fleet-unique key the scoring engines use:
    "<station_id>-<charger_id>" for a charger in a station's dock, because
    `charger_id` alone repeats across stations - and the bare `charger_id` for
    a STANDALONE charger, which belongs to no station and whose id is already
    fleet-unique. See the `standalone` field below."""

    charger_uid: str
    charger_id: str | None = None
    station_id: str | None = None
    dock_id: str | None = None
    location: str | None = None  # "City, State", or the site address for a standalone unit
    # ---- standalone chargers (no station, no dock) ----
    # True for a unit at a fleet depot, customer site, roadside kiosk or yard
    # rather than in a station's dock. station_id and dock_id are null on
    # those rows, so render off this flag rather than off a missing station.
    standalone: bool = False
    site_code: str | None = None       # WFD / BHI / GGN / HSR / CHN / PNQ
    site_name: str | None = None       # "Bhiwandi Logistics Park"
    site_type: str | None = None       # fleet_depot | customer_site | roadside_kiosk | logistics_yard | plant
    commissioned_date: str | None = None
    rated_power_kw: float | None = None
    firmware_version: str | None = None
    manufacture_date: str | None = None
    warranty_months: float | None = None
    warranty_status: str | None = None  # IN_WARRANTY | EXPIRING_SOON | EXPIRED
    online: bool = False
    faulty: bool = False
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class ChargerScoreDetail(ChargerScoreSummary):
    # False for a charger that has never produced a telemetry row - it is
    # registered and counted (as offline) but has no baseline to score
    # against, so every score field above is null by fact, not by error.
    scored: bool = True
    dimension_scores: ChargerDimensionScores | None = None
    detected_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None
    current_battery: ChargerCurrentBattery | None = None


# ---------------------------------------------------------------------------
# Battery <-> station / dock / charger linkage
# ---------------------------------------------------------------------------
    ai_insights: list[AIInsight] = []

class BatteryPlacement(BaseModel):
    station_id: str | None = None
    location: str | None = None
    dock_id: str | None = None
    charger_id: str | None = None
    charger_uid: str | None = None
    battery_status: str | None = None
    soc_percent: float | None = None
    soh_percent: float | None = None
    last_seen: str | None = None


class LinkedChargerHealth(BaseModel):
    charger_uid: str
    health_score: float | None = None
    health_classification: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    online: bool = False
    faulty: bool = False


class LinkedBatteryHealth(BaseModel):
    health_score: float | None = None
    health_classification: str | None = None


class SwapHistoryEntry(BaseModel):
    swap_id: str | None = None
    timestamp: str | None = None
    station_id: str | None = None
    location: str | None = None
    dock_id: str | None = None
    charger_id: str | None = None
    charger_uid: str | None = None
    swap_status: str | None = None
    failure_reason: str | None = None
    # ACCEPTED = this pack came in and went onto a charger;
    # RELEASED = this pack was handed out to the rider.
    role: str | None = None


class BatteryLinkage(BaseModel):
    battery_id: str
    battery_health: LinkedBatteryHealth | None = None
    current_placement: BatteryPlacement
    # The charger this battery is sitting on, scored - so "the battery is
    # degrading" can be read against "...on a charger that is also degrading".
    current_charger_health: LinkedChargerHealth | None = None
    recent_swaps: list[SwapHistoryEntry] = []


class StationBattery(BaseModel):
    battery_id: str
    dock_id: str | None = None
    charger_id: str | None = None
    charger_uid: str | None = None
    battery_status: str | None = None
    soc_percent: float | None = None
    soh_percent: float | None = None
    health_score: float | None = None
    health_classification: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    last_seen: str | None = None

# ---------------------------------------------------------------------------
# 2W EV (Phase 1 addendum)
# ---------------------------------------------------------------------------


class VehicleSummary(BaseModel):
    """One row of a 2W EV list or of §17's cross-asset risk table.

    Carries the common asset model's registry block (so a vehicle row and a
    QIS row line up in one table) plus the derived scores. `scenario_id` is
    §7-§10's own EV-01..EV-04 label, so a dashboard can name the scenario
    rather than describe it, and `confidence`/`confidence_band` are §13's
    required risk output."""

    asset_id: str
    # State of charge. Operational state, never a health input - a pack at 15%
    # is discharged, not degraded (see backend/repository.py's SOC section).
    battery_soc: float | None = None
    soc_status: str | None = None  # READY | USABLE | LOW | CRITICAL
    asset_type: str | None = None
    asset_sub_type: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    registration_number: str | None = None
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    home_station_id: str | None = None
    firmware_version: str | None = None
    manufacture_date: str | None = None
    delivery_date: str | None = None
    warranty_months: float | None = None
    warranty_status: str | None = None
    status: str | None = None
    operational_status: str | None = None
    last_seen: str | None = None
    health_score: float | None = None
    health_classification: str | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    likely_issue_code: str | None = None
    scenario_id: str | None = None
    confidence: float | None = None
    confidence_band: str | None = None
    prediction_window: str | None = None
    scored_at: str | None = None
    battery_warranty_status: str | None = None  # IN_WARRANTY | EXPIRING_SOON | EXPIRED
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class BatteryWarranty(BaseModel):
    """Battery warranty for a 2W EV - the standard "N months OR X km,
    whichever comes first". `limiting_factor` names which limit binds
    (time / distance); `as_of` is the fleet's latest data date the status was
    judged against, not wall-clock now. Registry + odometer arithmetic, not a
    SoH/RUL degradation model (§25)."""

    start: str | None = None
    end: str | None = None
    months: float | None = None
    distance_km: float | None = None
    odometer_km: float | None = None
    distance_remaining_km: float | None = None
    days_remaining: int | None = None
    status: str | None = None
    limiting_factor: str | None = None
    as_of: str | None = None


class VehicleDimensionScores(BaseModel):
    """§11's six health dimensions."""

    battery: float | None = None
    motor: float | None = None
    energy_efficiency: float | None = None
    vehicle_performance: float | None = None
    connectivity: float | None = None
    operational: float | None = None


class VehicleTelemetrySnapshot(BaseModel):
    """§18's live Asset 360 panel values - the most recent raw reading."""

    timestamp: str | None = None
    vehicle_status: str | None = None
    battery_soc: float | None = None
    battery_voltage: float | None = None
    battery_current: float | None = None
    battery_temperature: float | None = None
    motor_temperature: float | None = None
    motor_current: float | None = None
    motor_rpm: float | None = None
    vehicle_speed: float | None = None
    vehicle_odometer: float | None = None
    charging_status: str | None = None
    energy_consumption: float | None = None
    range_estimate: float | None = None
    gps_latitude: float | None = None
    gps_longitude: float | None = None
    connectivity_status: str | None = None
    error_code: str | None = None


class VehicleDetail(VehicleSummary):
    """§18/§19's 2W EV Asset 360.

    `telemetry_profile` names the panels this asset type expects, so §18's
    "Asset 360 must dynamically change based on asset type" is answered by
    data rather than by a hardcoded per-type template in the client."""

    dimension_scores: VehicleDimensionScores | None = None
    detected_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    recommended_action: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None
    warranty: AssetWarranty | None = None
    battery_warranty: BatteryWarranty | None = None
    ai_insights: list[AIInsight] = []
    latest_telemetry: VehicleTelemetrySnapshot | None = None
    telemetry_profile: list[str] = []


class VehicleTelemetryPoint(BaseModel):
    """One day of §19's trend charts, from the same daily aggregates the
    engines scored."""

    date: str | None = None
    battery_temperature_mean: float | None = None
    battery_temperature_max: float | None = None
    battery_soc_mean: float | None = None
    motor_temperature_mean: float | None = None
    motor_current_mean: float | None = None
    energy_consumption_total: float | None = None
    energy_per_km: float | None = None
    range_full_estimate: float | None = None
    distance_km: float | None = None
    vehicle_speed_mean: float | None = None
    connectivity_uptime: float | None = None
    reading_count: float | None = None
    error_count: float | None = None


class VehicleFleetSummary(BaseModel):
    # Charge position of the fleet. `ready_count` is the actionable one: how
    # many units are at or above the swap-ready threshold right now. SOC never
    # feeds a health score - see backend/repository.py's SOC section.
    average_soc_percent: float | None = None
    min_soc_percent: float | None = None
    ready_count: int = 0
    low_count: int = 0
    critical_count: int = 0
    unknown_soc_count: int = 0
    total: int
    healthy: int
    watch: int
    at_risk: int
    critical: int
    offline: int
    high_risk_count: int
    predicted_failure_count: int
    average_health_score: float | None = None
    as_of: str | None = None
    battery_warranty: dict[str, int] = {}


class AppFleetSummary(BaseModel):
    """§24's software block on the Command Center. Shaped like
    VehicleFleetSummary so the dashboard can render asset types side by side,
    plus the figures that only mean something for a software asset."""

    total: int
    healthy: int
    watch: int
    at_risk: int
    critical: int
    # §19.3 / §24 - cohorts below the exposure floor. Its own number, never
    # folded into `healthy`.
    not_scored: int
    high_risk_count: int
    predicted_failure_count: int
    average_health_score: float | None = None
    as_of: str | None = None
    # §9.2's observability asymmetry made visible: an iOS cohort reports less
    # than an Android one, and the split is what tells a reader how much of the
    # fleet that applies to.
    by_platform: dict[str, int] = {}
    total_installs: int = 0
    # §20 - named risks pinned to a specific release: a cohort with both an
    # identified issue and a release that changed inside the scoring window.
    # Not the count of cohorts that merely took the new build.
    release_attributed: int = 0


class AppSummary(BaseModel):
    """One row of a software cohort list, or of §25's cross-asset risk table.

    Carries the common asset model's registry block - so a cohort row and a QIS
    row line up in one table - plus the derived scores and the four fields that
    only exist for a software asset:

      `window_sessions` / `exposure_confidence` - §19.3. A health score computed
      from 900 sessions and one computed from 90,000 are not the same claim, and
      the exposure has to travel beside the score rather than behind a drill-down.
      `attributed_version` - §20, the release this risk is pinned to.
      `affected_station_ids` - §23, semicolon-separated; correlation, not cause.
    """

    asset_id: str
    asset_type: str | None = None
    asset_sub_type: str | None = None
    app_id: str | None = None
    platform: str | None = None
    os_major: float | None = None
    device_class: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    install_count: float | None = None
    # The cohort's current release (see build_app_cohort_assets()).
    firmware_version: str | None = None
    location: str | None = None
    status: str | None = None
    operational_status: str | None = None
    last_seen: str | None = None
    health_score: float | None = None
    health_classification: str | None = None  # ... | NOT_SCORED (§19.3)
    window_sessions: float | None = None
    exposure_confidence: float | None = None
    anomaly_score: float | None = None
    anomaly_severity: str | None = None
    risk_score: float | None = None
    risk_category: str | None = None
    priority: str | None = None
    likely_issue: str | None = None
    likely_issue_code: str | None = None
    scenario_id: str | None = None  # APP-01 .. APP-05
    confidence: float | None = None
    confidence_band: str | None = None
    prediction_window: str | None = None
    attributed_version: str | None = None
    affected_station_ids: str | None = None
    top_exit_screen: str | None = None
    top_exit_reason: str | None = None
    scored_at: str | None = None
    # True when this asset carries a curated scenario or an incident-derived
    # pattern - the findings worth singling out, not the always-computed
    # overlay every station gets. Lets a list badge the rows worth opening,
    # and pairs with the `insights_only` filter on the list endpoint. See
    # repository._insight_asset_ids() (and list_station_scores() for how
    # stations, whose overlay is universal, are scoped to the same meaning).
    has_insights: bool = False



class AppDimensionScores(BaseModel):
    """§17's six health dimensions. A dimension is null where the platform
    cannot supply its metrics at all (§9.2) - not zero, which would read as a
    failing score rather than an unobservable one."""

    stability: float | None = None
    performance: float | None = None
    resources: float | None = None
    network: float | None = None
    peripheral: float | None = None
    operational: float | None = None


class AppExitBreakdown(BaseModel):
    """§8's labelled terminations for one cohort over the scoring window.
    `by_reason` is keyed on the normalised cross-platform enum, so Android and
    iOS rows are comparable."""

    total: int
    window_days: int
    by_reason: dict[str, int] = {}
    by_screen: dict[str, int] = {}
    foreground_share: float | None = None


class AppDetail(AppSummary):
    """§26/§27's software Asset 360."""

    dimension_scores: AppDimensionScores | None = None
    contributing_signals: list[str] = []
    detected_signals: list[str] = []
    sla: str | None = None
    business_impact: str | None = None
    # §22 - the action class and the team that owns it.
    action_class: str | None = None
    owner: str | None = None
    recommended_action: str | None = None
    suggested_checks: list[str] = []
    risk_note: str | None = None
    exit_breakdown: AppExitBreakdown | None = None
    telemetry_profile: list[str] = []
    # Curated scenarios only - a cohort has no service log, so unlike the
    # battery/charger/vehicle details this never carries incident-derived
    # findings. See get_app_detail().
    ai_insights: list[AIInsight] = []


class AppTrendPoint(BaseModel):
    """One day of §27's trend panel. Served from the daily features the engines
    actually scored, so the chart and the score agree."""

    date: str | None = None
    sessions: float | None = None
    crash_rate: float | None = None
    anr_rate: float | None = None
    oom_rate: float | None = None
    background_termination_rate: float | None = None
    cold_start_p95_ms: float | None = None
    main_thread_block_p95_ms: float | None = None
    frozen_frame_rate: float | None = None
    peak_rss_mb_p95: float | None = None
    thermal_throttled_share: float | None = None
    api_error_rate: float | None = None
    api_latency_p95_ms: float | None = None
    ble_connect_success_rate: float | None = None
    ble_gatt_error_rate: float | None = None
    swap_flow_completion_rate: float | None = None
    memory_pressure_critical_share: float | None = None


class AppLinkage(BaseModel):
    """§23's cross-asset view from the software side - the stations this
    cohort's Bluetooth failures were touching, with each station's own score.

    `correlation_note` is part of the payload rather than a UI string on
    purpose: §23 forbids presenting this as proven causation, and a caveat that
    lives in one client is a caveat the next client does not have."""

    asset_id: str
    likely_issue: str | None = None
    scenario_id: str | None = None
    affected_station_ids: list[str] = []
    stations: list[dict[str, Any]] = []
    correlation_note: str


class VehicleClassProfile(BaseModel):
    """One configured vehicle class from config/asset_models.json (§11/§23).
    `active` false means the platform defines the class but this deployment
    does not score it - §25 keeps Phase 1 to 2W."""

    model_id: str
    label: str
    asset_type: str | None = None
    asset_sub_type: str | None = None
    active: bool
    wheel_count: int
    battery_packs: int
    nominal: dict[str, float] = {}
    health_weights: dict[str, float] | None = None
    asset_count: int = 0


class VehicleLinkage(BaseModel):
    """§6 "Location / station proximity" - where the vehicle is based and how
    that station is itself doing."""

    asset_id: str
    home_station_id: str | None = None
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    home_station: dict[str, Any] | None = None


class AssetTypeCounts(BaseModel):
    """§16's Command Center header - TOTAL ASSETS plus the per-family split."""

    total: int
    by_asset_type: dict[str, int]


class FirmwareVersionStat(BaseModel):
    firmware_version: str
    asset_count: int
    at_risk_count: int
    at_risk_rate: float
    avg_risk_score: float
    flagged: bool


class FirmwareVersionBreakdown(BaseModel):
    asset_type: str
    total_assets: int
    baseline_at_risk_rate: float
    distinct_versions: int
    flagged_versions: list[str]
    versions: list[FirmwareVersionStat]


class FirmwareFlag(BaseModel):
    asset_type: str
    firmware_version: str


class FirmwareVersionRisk(BaseModel):
    """The 'is this a bad firmware rollout?' rollup - at-risk rate per software
    version, with any over-represented version flagged."""

    as_of: str | None = None
    flagged: list[FirmwareFlag]
    by_asset_type: list[FirmwareVersionBreakdown]


class SeasonalAlert(BaseModel):
    """Forward-looking cold-weather warning. NOT a telemetry finding: `basis`
    is always "seasonal_projection" and `note` says so explicitly. The climate
    numbers come from a location reference table; the observed/projected charge
    durations come from this station's own recent data."""

    station_id: str
    location: str | None = None
    city: str | None = None
    severity: str  # HIGH | MODERATE | LOW
    basis: str
    driver: str
    as_of: str
    onset_date: str
    days_until_onset: int
    expected_winter_min_c: float
    expected_charge_time_increase_pct: float
    expected_usable_capacity_drop_pct: float
    observed_charge_duration_sec: float | None = None
    projected_charge_duration_sec: float | None = None
    headline: str
    suggested_checks: list[str] = []
    note: str


class MaintenanceDueItem(BaseModel):
    """Preventive-maintenance status. `basis` is always "service_schedule" -
    this comes from the service calendar, not from telemetry."""

    station_id: str
    location: str | None = None
    status: str  # OVERDUE | DUE_SOON | ON_SCHEDULE
    severity: str | None = None  # HIGH | MODERATE | LOW (null when ON_SCHEDULE)
    basis: str
    as_of: str
    last_service_date: str
    service_interval_days: int
    next_due_date: str
    days_overdue: int
    days_until_due: int
    days_since_last_service: int
    vendor: str | None = None
    headline: str
    note: str


class RecurrenceIncident(BaseModel):
    date: str
    category: str | None = None
    downtime_hours: float | None = None
    root_cause: str | None = None


class RecurrenceAlert(BaseModel):
    """A pattern read out of the station's incident history. `pattern` is
    "seasonal_recurrence" (the same season broke it in multiple years) or
    "frequent_failure" (a high failure rate, projected forward by MTBF).
    `basis` is always "incident_history"; the live_* fields carry current
    telemetry so history and live signal can be compared."""

    station_id: str
    location: str | None = None
    pattern: str
    severity: str
    basis: str
    as_of: str
    headline: str
    note: str
    live_health_score: float | None = None
    live_health_classification: str | None = None
    live_risk_score: float | None = None
    live_risk_category: str | None = None
    # seasonal_recurrence only
    season: str | None = None
    recurrence_years: list[int] | None = None
    recurrence_count: int | None = None
    inside_season_window: bool | None = None
    season_window_start: str | None = None
    season_window_end: str | None = None
    days_into_season_window: int | None = None
    days_remaining_in_season_window: int | None = None
    prior_incidents: list[RecurrenceIncident] | None = None
    # frequent_failure only
    incident_count: int | None = None
    observed_span_days: int | None = None
    observed_span_months: int | None = None
    mtbf_days: float | None = None
    shortest_gap_days: int | None = None
    longest_gap_days: int | None = None
    last_incident_date: str | None = None
    days_since_last_incident: int | None = None
    next_expected_date: str | None = None
    days_until_next_expected: int | None = None
    dominant_root_cause: str | None = None
    dominant_root_cause_share: float | None = None
    total_downtime_hours: float | None = None


class RegionStation(BaseModel):
    station_id: str
    location: str | None = None
    online: bool
    chargers_online: int
    chargers_offline: int


class RegionalConnectivity(BaseModel):
    """Connectivity grouped by region, so an area-wide outage reads
    differently from one failed cabinet. Derived entirely from live telemetry."""

    region: str
    status: str  # DEGRADED | HEALTHY | SINGLE_STATION
    severity: str | None = None
    basis: str
    station_count: int
    stations_offline: int
    offline_station_ids: list[str] = []
    offline_share_pct: float
    chargers_total: int
    chargers_online: int
    chargers_offline: int
    charger_connectivity_pct: float
    stations: list[RegionStation] = []
    headline: str
    note: str
