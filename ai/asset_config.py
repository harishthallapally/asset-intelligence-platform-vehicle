"""
Asset model configuration - Phase 1 addendum §11 ("the weights must be
configurable") and §12 ("the platform should not use the same health formula
for every asset").

Reads config/asset_models.json and hands the engines two things:

  - resolve_health_weights(model_id, defaults): the health-dimension weights
    an engine should score with. Config wins; absent config means the engine's
    own in-code defaults, unchanged. That asymmetry is deliberate - the four
    QIS-side engines (dock/battery/charger/station) ship working, tuned
    weights and there is no reason to move them into a file and risk moving
    their scores; the file only has to be ABLE to override them. The 2W EV
    model has no in-code default at all: config is its only definition.

  - asset_models() / active_vehicle_models(): the model registry itself, which
    is what makes "adding a 3W EV is a config block, not a code change" (§23)
    true rather than aspirational, and what GET /vehicles/classes will serve.

Config errors raise at load time rather than being tolerated. A weights dict
whose keys don't match the model's dimensions, or that doesn't total 1.0, is
a typo that would otherwise silently zero out a dimension or rescale every
score in the fleet - both of which look like a real change in asset health
rather than a broken config file.

Cached on the config file's mtime, the same way ai/datastore.py caches
Parquet: editing the JSON is picked up by the very next scoring run with no
restart, which is the whole point of it being configurable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from backend.config import settings

# Tolerance on the "weights must total 1.0" check. Loose enough for the
# rounding a human writing percentages produces (0.3 + 0.2 + 0.15 + 0.15 +
# 0.1 + 0.1 in binary floating point is not exactly 1.0), tight enough that a
# genuine mistake - a dimension left out, or a 0.5 typed as 0.05 - fails.
WEIGHT_SUM_TOLERANCE = 0.001


class AssetConfigError(Exception):
    """Raised on a malformed config/asset_models.json."""


@dataclass(frozen=True)
class VehicleProfile:
    """The physical/operational envelope of one vehicle class.

    `nominal` exists for class normalisation: a 4W EV drawing 130 Wh/km and a
    2W EV drawing 35 Wh/km are both operating normally, so any cross-class
    ranking has to compare each against its OWN class's nominal rather than
    against each other. Phase 1 scores 2W only, but the feature layer divides
    by these values regardless so the metric means the same thing the day a
    second class is switched on."""

    wheel_count: int
    battery_packs: int
    nominal: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetModel:
    model_id: str
    label: str
    active: bool
    asset_type: str | None = None
    asset_sub_type: str | None = None
    health_weights: dict[str, float] | None = None
    vehicle: VehicleProfile | None = None

    @property
    def is_vehicle(self) -> bool:
        return self.vehicle is not None


# path -> (mtime at last read, parsed models). See ai/datastore.py for the
# same pattern over Parquet and why mtime rather than a TTL.
_CONFIG_CACHE: dict[Path, tuple[float, dict[str, AssetModel]]] = {}


def _parse_model(model_id: str, raw: dict) -> AssetModel:
    if not isinstance(raw, dict):
        raise AssetConfigError(f"asset_models['{model_id}'] must be an object, got {type(raw).__name__}")

    weights = (raw.get("health") or {}).get("weights")
    if weights is not None:
        if not isinstance(weights, dict) or not weights:
            raise AssetConfigError(f"asset_models['{model_id}'].health.weights must be a non-empty object")
        for dimension, value in weights.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise AssetConfigError(
                    f"asset_models['{model_id}'].health.weights['{dimension}'] must be a number, got {value!r}"
                )
        total = sum(weights.values())
        if abs(total - 1.0) > WEIGHT_SUM_TOLERANCE:
            raise AssetConfigError(
                f"asset_models['{model_id}'].health.weights must total 1.0, got {total:.4f} "
                f"across {sorted(weights)}"
            )
        weights = {str(k): float(v) for k, v in weights.items()}

    vehicle_raw = raw.get("vehicle")
    vehicle = None
    if vehicle_raw is not None:
        if not isinstance(vehicle_raw, dict):
            raise AssetConfigError(f"asset_models['{model_id}'].vehicle must be an object")
        try:
            vehicle = VehicleProfile(
                wheel_count=int(vehicle_raw["wheel_count"]),
                battery_packs=int(vehicle_raw["battery_packs"]),
                nominal={str(k): float(v) for k, v in (vehicle_raw.get("nominal") or {}).items()},
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AssetConfigError(f"asset_models['{model_id}'].vehicle is malformed: {exc}") from exc

    return AssetModel(
        model_id=model_id,
        label=str(raw.get("label", model_id)),
        active=bool(raw.get("active", True)),
        asset_type=raw.get("asset_type"),
        asset_sub_type=raw.get("asset_sub_type"),
        health_weights=weights,
        vehicle=vehicle,
    )


def _config_path() -> Path:
    return settings.asset_models_config


def asset_models() -> dict[str, AssetModel]:
    """Every configured model, active or not, keyed by model_id.

    A missing config file is not an error - it means "no overrides", and every
    engine that has in-code defaults keeps working exactly as shipped. Only a
    file that EXISTS and is malformed raises; silently ignoring a broken
    config would be far worse than failing, because the symptom would be
    fleet-wide score changes with no obvious cause."""
    path = _config_path()
    if not path.exists():
        _CONFIG_CACHE.pop(path, None)
        return {}

    mtime = path.stat().st_mtime
    cached = _CONFIG_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AssetConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise AssetConfigError(f"{path} must contain a JSON object at the top level")

    models_raw = raw.get("asset_models") or {}
    if not isinstance(models_raw, dict):
        raise AssetConfigError(f"{path}: 'asset_models' must be an object")

    models = {
        model_id: _parse_model(model_id, model_raw)
        for model_id, model_raw in models_raw.items()
        if not model_id.startswith("_")
    }
    _CONFIG_CACHE[path] = (mtime, models)
    return models


def get_asset_model(model_id: str) -> AssetModel | None:
    return asset_models().get(model_id)


def active_vehicle_models() -> list[AssetModel]:
    """Vehicle classes actually in scope, in config order. Phase 1 returns
    only 2W_EV; 3W_EV/4W_EV are configured but inactive (§25)."""
    return [m for m in asset_models().values() if m.is_vehicle and m.active]


def resolve_health_weights(model_id: str, defaults: dict[str, float]) -> dict[str, float]:
    """The weights `model_id` should be scored with.

    Returns `defaults` unchanged when the model is not configured or carries
    no weights block - the normal case for dock/battery/charger/station, and
    the reason this is safe to call from an engine that already works.

    An override must name exactly the same dimensions as `defaults`. Allowing
    a subset would drop a dimension out of the weighted sum, and allowing an
    extra would weight a dimension the engine computes no score for; either
    silently produces a different-but-plausible health score, which is the
    single worst failure mode for a config file nobody is watching."""
    model = get_asset_model(model_id)
    if model is None or model.health_weights is None:
        return defaults

    configured, expected = set(model.health_weights), set(defaults)
    if configured != expected:
        raise AssetConfigError(
            f"asset_models['{model_id}'].health.weights must name exactly the dimensions "
            f"{sorted(expected)}; got {sorted(configured)} "
            f"(missing: {sorted(expected - configured) or 'none'}, "
            f"unexpected: {sorted(configured - expected) or 'none'})"
        )
    return dict(model.health_weights)
