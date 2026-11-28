"""Service-loss, cascade-size, critical-service availability, and recovery metrics."""

from __future__ import annotations

from packages.domain import (
    DEFAULT_RECOVERY_CONSECUTIVE_TICKS,
    DEFAULT_RECOVERY_TARGET,
    RELATIVE_IMPROVEMENT_EPSILON,
    Asset,
    Intervention,
    RunMetrics,
    Scenario,
)


def compute_critical_service_availability(
    assets: list[Asset],
    delivered_by_asset: dict[str, float],
) -> float:
    """Compute weighted availability across assets marked critical_service=True."""
    critical = [a for a in assets if a.critical_service]
    if not critical:
        critical = assets
    denom = sum(a.criticality_weight for a in critical)
    if denom <= 0.0:
        return 1.0
    num = sum(a.criticality_weight * delivered_by_asset[a.asset_id] for a in critical)
    return max(0.0, min(1.0, num / denom))


def compute_run_metrics(
    assets: list[Asset],
    scenario: Scenario,
    tick_delivered_history: list[dict[str, float]],
    directly_damaged_assets: set[str],
    degraded_assets: set[str],
    interventions: list[Intervention] | None = None,
    recovery_target: float = DEFAULT_RECOVERY_TARGET,
    recovery_consecutive_ticks: int = DEFAULT_RECOVERY_CONSECUTIVE_TICKS,
) -> RunMetrics:
    """Compute WSL, NWSL, cascade size, CSA series, and recovery time from run history."""
    dt = scenario.tick_seconds / 60.0
    total_weight = sum(a.criticality_weight for a in assets)
    wsl = 0.0
    csa_series: list[float] = []

    for tick_map in tick_delivered_history:
        for asset in assets:
            x_i = tick_map[asset.asset_id]
            wsl += asset.criticality_weight * (1.0 - x_i) * dt
        csa_series.append(round(compute_critical_service_availability(assets, tick_map), 6))

    max_possible_wsl = total_weight * len(tick_delivered_history) * dt
    nwsl = (wsl / max_possible_wsl) if max_possible_wsl > 0.0 else 0.0
    nwsl = max(0.0, min(1.0, nwsl))

    cascade_assets = degraded_assets - directly_damaged_assets
    cascade_size = len(cascade_assets)

    csa_final = csa_series[-1] if csa_series else 1.0
    csa_min = min(csa_series) if csa_series else 1.0

    # Recovery time: first tick after disruption where CSA(t) >= target for K consecutive ticks
    disruption_idx: int | None = None
    for idx, val in enumerate(csa_series):
        if val < recovery_target:
            disruption_idx = idx
            break

    recovery_time: int | None = None
    recovery_censored = False
    if disruption_idx is None:
        recovery_time = 0
        recovery_censored = False
    else:
        k = min(recovery_consecutive_ticks, max(1, len(csa_series) - disruption_idx))
        found: int | None = None
        for idx in range(disruption_idx + 1, len(csa_series) - k + 1):
            if all(csa_series[j] >= recovery_target for j in range(idx, idx + k)):
                found = idx
                break
        if found is not None:
            recovery_time = found
            recovery_censored = False
        else:
            recovery_time = None
            recovery_censored = True

    total_resource_cost = sum(item.resource_cost for item in (interventions or []))

    return RunMetrics(
        weighted_service_loss=round(wsl, 6),
        normalized_weighted_service_loss=round(nwsl, 6),
        cascade_size=cascade_size,
        critical_service_availability_final=csa_final,
        critical_service_availability_min=csa_min,
        critical_service_availability_series=csa_series,
        recovery_time=recovery_time,
        recovery_time_censored=recovery_censored,
        total_resource_cost=total_resource_cost,
    )


def compute_relative_improvement(baseline_nwsl: float, intervention_nwsl: float) -> float | None:
    """Compute relative NWSL improvement only if baseline is above epsilon."""
    abs_imp = baseline_nwsl - intervention_nwsl
    if baseline_nwsl <= RELATIVE_IMPROVEMENT_EPSILON:
        return None
    return round(abs_imp / baseline_nwsl, 6)
