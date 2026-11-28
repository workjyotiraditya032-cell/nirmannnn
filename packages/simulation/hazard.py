"""Synthetic multi-disaster hazard and fragility evaluation.

Supports synthetic_flood, synthetic_earthquake, synthetic_cyclone,
synthetic_wildfire, and synthetic_cyber_blackout profiles.
Note: Deliberately abstract demo functions, not empirical physical models.
"""

from __future__ import annotations

import math

from packages.domain import Asset, AssetType, FloodSource, Scenario


def temporal_factor(source: FloodSource, tick: int, hazard_type: str = "synthetic_flood") -> float:
    """Piecewise temporal envelope customized per synthetic disaster profile."""
    if tick < source.start_tick or tick > source.end_tick:
        return 0.0
    if tick == source.peak_tick:
        return 1.0

    if hazard_type == "synthetic_earthquake":
        # Main shock spike at peak_tick plus decaying aftershock pulse
        if tick < source.peak_tick:
            span = max(1, source.peak_tick - source.start_tick)
            return 0.4 + 0.6 * ((tick - source.start_tick) / span)
        decay = math.exp(-0.35 * (tick - source.peak_tick))
        aftershock = 0.45 if tick == source.peak_tick + 6 else 0.0
        return min(1.0, max(decay, aftershock))

    if hazard_type == "synthetic_wildfire":
        # Wildfire ramps up and stays intense until containment near end_tick
        if tick < source.peak_tick:
            span = max(1, source.peak_tick - source.start_tick)
            return (tick - source.start_tick) / span
        span = max(1, source.end_tick - source.peak_tick)
        rem = (source.end_tick - tick) / span
        return min(1.0, 0.35 + 0.65 * rem)

    if tick < source.peak_tick:
        span = source.peak_tick - source.start_tick
        return (tick - source.start_tick) / span if span > 0 else 1.0
    span = source.end_tick - source.peak_tick
    return (source.end_tick - tick) / span if span > 0 else 0.0


def source_center_at_tick(source: FloodSource, tick: int) -> tuple[float, float]:
    """Interpolate moving hazard center (e.g. cyclone track) across [start_tick, end_tick]."""
    if source.end_center_x is None or source.end_center_y is None:
        return source.center_x, source.center_y
    if tick <= source.start_tick:
        return source.center_x, source.center_y
    if tick >= source.end_tick:
        return source.end_center_x, source.end_center_y
    span = max(1, source.end_tick - source.start_tick)
    u = (tick - source.start_tick) / span
    return (
        source.center_x + u * (source.end_center_x - source.center_x),
        source.center_y + u * (source.end_center_y - source.center_y),
    )


def effective_radius_at_tick(
    source: FloodSource,
    tick: int,
    hazard_type: str,
) -> float:
    """Expanding radius for wildfire/earthquake shockwaves; full radius otherwise."""
    if hazard_type == "synthetic_wildfire":
        span = max(1, source.end_tick - source.start_tick)
        u = max(0.0, min(1.0, (tick - source.start_tick) / span))
        return source.radius * (0.25 + 0.75 * u)
    return source.radius


def evaluate_asset_hazard(asset: Asset, scenario: Scenario, tick: int) -> float:
    """Compute synthetic hazard exposure intensity at an asset's (x, y) position."""
    total = 0.0
    htype = scenario.hazard_type
    for source in scenario.flood_sources:
        t_factor = temporal_factor(source, tick, htype)
        if t_factor <= 0.0:
            continue
        cx, cy = source_center_at_tick(source, tick)
        eff_radius = effective_radius_at_tick(source, tick, htype)
        dx = asset.position.x - cx
        dy = asset.position.y - cy
        dist = math.hypot(dx, dy)
        spatial = max(0.0, 1.0 - dist / max(1e-6, eff_radius))
        if spatial <= 0.0:
            continue

        # Cyber/grid blackout targets power and telecom infrastructure selectively
        type_mult = 1.0
        if htype == "synthetic_cyber_blackout":
            if asset.asset_type in (
                AssetType.POWER_SUBSTATION,
                AssetType.TELECOM_TOWER,
                AssetType.COORDINATION_NODE,
            ):
                type_mult = 1.25
            else:
                type_mult = 0.15

        total += source.peak_intensity * spatial * t_factor * type_mult
    return total


def evaluate_all_hazards(
    assets: list[Asset],
    scenario: Scenario,
    tick: int,
) -> dict[str, float]:
    """Evaluate hazard intensity for all assets in deterministic asset_id order."""
    return {
        asset.asset_id: evaluate_asset_hazard(asset, scenario, tick)
        for asset in sorted(assets, key=lambda a: a.asset_id)
    }


def compute_damage_fraction(
    hazard: float,
    vulnerability_scale: float,
    resistance_threshold: float,
    fragility_draw: float = 0.0,
    damage_reduction_factor: float = 0.0,
) -> float:
    """Monotone synthetic fragility mapping clamped to [0, 1]."""
    if hazard <= 0.0:
        return 0.0
    adjusted_hazard = max(0.0, hazard * (1.0 + fragility_draw))
    raw = vulnerability_scale * max(0.0, adjusted_hazard - resistance_threshold)
    mitigated = raw * max(0.0, 1.0 - damage_reduction_factor)
    return max(0.0, min(1.0, mitigated))
