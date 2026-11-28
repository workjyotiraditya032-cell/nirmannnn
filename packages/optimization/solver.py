"""Defense and recovery intervention optimization via CP-SAT, exact search, and greedy."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from ortools.sat.python import cp_model

from packages.domain import (
    AssetType,
    DistrictModel,
    Intervention,
    InterventionType,
    ResourcePool,
    Scenario,
    SolverStatus,
)
from packages.simulation import SimulationResult, simulate


@dataclass(frozen=True)
class CandidateAction:
    action_id: str
    type: InterventionType
    target_asset_id: str
    start_tick: int
    duration_ticks: int
    resource_cost: int
    repair_crews_required: int = 0
    mobile_generators_required: int = 0
    temporary_pumps_required: int = 0
    effect: dict[str, float] = field(default_factory=dict)

    def to_intervention(self) -> Intervention:
        return Intervention(
            intervention_id=self.action_id,
            type=self.type,
            target_asset_id=self.target_asset_id,
            start_tick=self.start_tick,
            duration_ticks=self.duration_ticks,
            resource_cost=self.resource_cost,
            effect=dict(self.effect),
        )


@dataclass
class OptimizationOutput:
    solver_name: str
    solver_status: SolverStatus
    is_optimal: bool
    selected_actions: list[CandidateAction]
    selected_interventions: list[Intervention]
    objective_value: float
    baseline_nwsl: float
    optimized_nwsl: float
    resources_consumed: ResourcePool
    greedy_baseline_nwsl: float
    greedy_selected_action_ids: list[str]
    notes: list[str] = field(default_factory=list)


def is_pool_feasible(
    actions: list[CandidateAction] | tuple[CandidateAction, ...], pool: ResourcePool
) -> bool:
    """Check whether a set of actions satisfies all ResourcePool constraints."""
    cost = sum(a.resource_cost for a in actions)
    crews = sum(a.repair_crews_required for a in actions)
    gens = sum(a.mobile_generators_required for a in actions)
    pumps = sum(a.temporary_pumps_required for a in actions)
    return (
        cost <= pool.budget_units
        and crews <= pool.repair_crews
        and gens <= pool.mobile_generators
        and pumps <= pool.temporary_pumps
    )


def compute_resources_consumed(actions: list[CandidateAction]) -> ResourcePool:
    return ResourcePool(
        repair_crews=sum(a.repair_crews_required for a in actions),
        mobile_generators=sum(a.mobile_generators_required for a in actions),
        temporary_pumps=sum(a.temporary_pumps_required for a in actions),
        budget_units=sum(a.resource_cost for a in actions),
    )


def build_default_defense_catalog(
    model: DistrictModel,
    scenario: Scenario,
) -> list[CandidateAction]:
    """Generate deterministic candidate protective/backup actions from the district catalog."""
    catalog: list[CandidateAction] = []
    horizon = scenario.horizon_ticks
    for asset in sorted(model.assets, key=lambda a: a.asset_id):
        if asset.asset_type == AssetType.POWER_SUBSTATION:
            catalog.append(
                CandidateAction(
                    action_id=f"DEF-PROTECT-{asset.asset_id}",
                    type=InterventionType.PROTECT_ASSET,
                    target_asset_id=asset.asset_id,
                    start_tick=0,
                    duration_ticks=horizon,
                    resource_cost=4,
                    effect={"resistance_boost": 1.1, "damage_reduction": 0.8},
                )
            )
            catalog.append(
                CandidateAction(
                    action_id=f"DEF-TEMP-{asset.asset_id}",
                    type=InterventionType.TEMPORARY_SERVICE,
                    target_asset_id=asset.asset_id,
                    start_tick=1,
                    duration_ticks=max(1, horizon - 1),
                    resource_cost=5,
                    mobile_generators_required=1,
                    effect={"service_boost": 0.75},
                )
            )
        elif asset.asset_type == AssetType.WATER_PUMP:
            catalog.append(
                CandidateAction(
                    action_id=f"DEF-BACKUP-{asset.asset_id}",
                    type=InterventionType.DEPLOY_BACKUP,
                    target_asset_id=asset.asset_id,
                    start_tick=0,
                    duration_ticks=horizon,
                    resource_cost=3,
                    mobile_generators_required=1,
                    effect={"additional_inventory": 24.0, "max_output_boost": 0.25},
                )
            )
            catalog.append(
                CandidateAction(
                    action_id=f"DEF-PUMP-{asset.asset_id}",
                    type=InterventionType.TEMPORARY_SERVICE,
                    target_asset_id=asset.asset_id,
                    start_tick=2,
                    duration_ticks=max(1, horizon - 2),
                    resource_cost=4,
                    temporary_pumps_required=1,
                    effect={"service_boost": 0.75},
                )
            )
        elif asset.asset_type in (AssetType.HOSPITAL, AssetType.COORDINATION_NODE):
            catalog.append(
                CandidateAction(
                    action_id=f"DEF-BACKUP-{asset.asset_id}",
                    type=InterventionType.DEPLOY_BACKUP,
                    target_asset_id=asset.asset_id,
                    start_tick=0,
                    duration_ticks=horizon,
                    resource_cost=3,
                    mobile_generators_required=1,
                    effect={"additional_inventory": 18.0, "max_output_boost": 0.35},
                )
            )
    return catalog


def build_default_recovery_catalog(
    model: DistrictModel,
    scenario: Scenario,
    baseline_result: SimulationResult,
) -> list[CandidateAction]:
    """Generate deterministic candidate repair/access-clearing actions for damaged assets."""
    catalog: list[CandidateAction] = []
    # Find earliest tick each asset became damaged or degraded
    first_damage_tick: dict[str, int] = {}
    for ev in baseline_result.events:
        if ev.asset_id and ev.event_type in (
            "direct_damage",
            "asset_unavailable",
            "asset_degraded",
        ):
            if ev.asset_id not in first_damage_tick:
                first_damage_tick[ev.asset_id] = ev.tick

    for asset in sorted(model.assets, key=lambda a: a.asset_id):
        if asset.asset_id not in first_damage_tick:
            continue
        dmg_tick = first_damage_tick[asset.asset_id]
        start_t = min(max(1, dmg_tick + 2), max(1, scenario.horizon_ticks - 4))
        if asset.asset_type == AssetType.ROAD_SEGMENT:
            catalog.append(
                CandidateAction(
                    action_id=f"REC-CLEAR-{asset.asset_id}",
                    type=InterventionType.CLEAR_ACCESS,
                    target_asset_id=asset.asset_id,
                    start_tick=start_t,
                    duration_ticks=4,
                    resource_cost=2,
                    repair_crews_required=1,
                    effect={"damage_repair": 1.0},
                )
            )
        else:
            catalog.append(
                CandidateAction(
                    action_id=f"REC-REPAIR-{asset.asset_id}",
                    type=InterventionType.REPAIR_ASSET,
                    target_asset_id=asset.asset_id,
                    start_tick=start_t,
                    duration_ticks=6,
                    resource_cost=3,
                    repair_crews_required=1,
                    effect={"damage_repair": 1.0},
                )
            )
    return catalog


def _marginal_benefits(
    actions: list[CandidateAction],
    model: DistrictModel,
    scenario: Scenario,
    seed: int,
    baseline_nwsl: float,
) -> dict[str, float]:
    benefits: dict[str, float] = {}
    for action in actions:
        res = simulate(
            model=model,
            scenario=scenario,
            interventions=[action.to_intervention()],
            seed=seed,
        )
        benefits[action.action_id] = max(
            0.0, baseline_nwsl - res.metrics.normalized_weighted_service_loss
        )
    return benefits


def greedy_select_actions(
    actions: list[CandidateAction],
    pool: ResourcePool,
    benefits: dict[str, float],
) -> list[CandidateAction]:
    """Deterministic greedy baseline sorted by benefit-per-cost descending, then action_id."""
    ranked = sorted(
        actions,
        key=lambda a: (
            -(benefits.get(a.action_id, 0.0) / max(1, a.resource_cost)),
            -benefits.get(a.action_id, 0.0),
            a.action_id,
        ),
    )
    chosen: list[CandidateAction] = []
    seen_targets: set[tuple[str, str]] = set()
    for action in ranked:
        key = (action.target_asset_id, action.type.value)
        if key in seen_targets:
            continue
        candidate = [*chosen, action]
        if is_pool_feasible(candidate, pool):
            chosen.append(action)
            seen_targets.add(key)
    return chosen


def exact_small_action_search(
    actions: list[CandidateAction],
    pool: ResourcePool,
    model: DistrictModel,
    scenario: Scenario,
    seed: int,
    max_actions: int = 3,
) -> OptimizationOutput:
    """Exact combinatorial search evaluating each feasible subset with the simulator."""
    baseline = simulate(model=model, scenario=scenario, interventions=[], seed=seed)
    baseline_nwsl = baseline.metrics.normalized_weighted_service_loss
    benefits = _marginal_benefits(actions, model, scenario, seed, baseline_nwsl)
    greedy_actions = greedy_select_actions(actions, pool, benefits)
    greedy_res = simulate(
        model=model,
        scenario=scenario,
        interventions=[a.to_intervention() for a in greedy_actions],
        seed=seed,
    )

    capped_k = min(max_actions, len(actions))
    best_subset: list[CandidateAction] = []
    best_nwsl = baseline_nwsl

    for k in range(1, capped_k + 1):
        for subset in combinations(actions, k):
            if not is_pool_feasible(subset, pool):
                continue
            res = simulate(
                model=model,
                scenario=scenario,
                interventions=[a.to_intervention() for a in subset],
                seed=seed,
            )
            nwsl = res.metrics.normalized_weighted_service_loss
            if nwsl < best_nwsl - 1e-9:
                best_nwsl = nwsl
                best_subset = list(subset)

    exhaustive = max_actions >= len(actions)
    status = SolverStatus.OPTIMAL if exhaustive else SolverStatus.FEASIBLE
    return OptimizationOutput(
        solver_name="exact_small_action_search",
        solver_status=status,
        is_optimal=(status == SolverStatus.OPTIMAL),
        selected_actions=best_subset,
        selected_interventions=[a.to_intervention() for a in best_subset],
        objective_value=round(best_nwsl, 6),
        baseline_nwsl=baseline_nwsl,
        optimized_nwsl=best_nwsl,
        resources_consumed=compute_resources_consumed(best_subset),
        greedy_baseline_nwsl=greedy_res.metrics.normalized_weighted_service_loss,
        greedy_selected_action_ids=[a.action_id for a in greedy_actions],
        notes=[
            "Evaluated candidate subsets directly with deterministic simulator."
            + ("" if exhaustive else f" Search capped at max_actions={max_actions}.")
        ],
    )


def optimize_with_cpsat(
    actions: list[CandidateAction],
    pool: ResourcePool,
    model: DistrictModel,
    scenario: Scenario,
    seed: int,
    max_time_seconds: float = 3.0,
    resource_penalty_weight: float = 0.002,
) -> OptimizationOutput:
    """Select discrete interventions using OR-Tools CP-SAT with simulator-derived scores."""
    baseline = simulate(model=model, scenario=scenario, interventions=[], seed=seed)
    baseline_nwsl = baseline.metrics.normalized_weighted_service_loss
    benefits = _marginal_benefits(actions, model, scenario, seed, baseline_nwsl)

    greedy_actions = greedy_select_actions(actions, pool, benefits)
    greedy_res = simulate(
        model=model,
        scenario=scenario,
        interventions=[a.to_intervention() for a in greedy_actions],
        seed=seed,
    )

    if not actions:
        return OptimizationOutput(
            solver_name="ortools_cp_sat",
            solver_status=SolverStatus.OPTIMAL,
            is_optimal=True,
            selected_actions=[],
            selected_interventions=[],
            objective_value=0.0,
            baseline_nwsl=baseline_nwsl,
            optimized_nwsl=baseline_nwsl,
            resources_consumed=compute_resources_consumed([]),
            greedy_baseline_nwsl=greedy_res.metrics.normalized_weighted_service_loss,
            greedy_selected_action_ids=[],
            notes=["Empty candidate action catalog."],
        )

    cp = cp_model.CpModel()
    choose = {a.action_id: cp.new_bool_var(f"choose_{a.action_id}") for a in actions}

    cp.add(sum(a.resource_cost * choose[a.action_id] for a in actions) <= pool.budget_units)
    cp.add(sum(a.repair_crews_required * choose[a.action_id] for a in actions) <= pool.repair_crews)
    cp.add(
        sum(a.mobile_generators_required * choose[a.action_id] for a in actions)
        <= pool.mobile_generators
    )
    cp.add(
        sum(a.temporary_pumps_required * choose[a.action_id] for a in actions)
        <= pool.temporary_pumps
    )

    # At most one action of the same type per asset
    by_target_type: dict[tuple[str, str], list[CandidateAction]] = {}
    for a in actions:
        by_target_type.setdefault((a.target_asset_id, a.type.value), []).append(a)
    for group in by_target_type.values():
        if len(group) > 1:
            cp.add(sum(choose[a.action_id] for a in group) <= 1)

    # Integer-scaled objective from simulator marginal benefits minus resource penalty
    scale = 10000
    cp.maximize(
        sum(
            (
                int(round(benefits[a.action_id] * scale))
                - int(round(resource_penalty_weight * a.resource_cost * scale))
            )
            * choose[a.action_id]
            for a in actions
        )
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    solver.parameters.num_search_workers = 1
    status = solver.solve(cp)
    status_name = solver.status_name(status)

    try:
        mapped_status = SolverStatus(status_name)
    except ValueError:
        mapped_status = SolverStatus.UNKNOWN

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        selected = [a for a in actions if solver.value(choose[a.action_id]) == 1]
    else:
        selected = []

    opt_res = simulate(
        model=model,
        scenario=scenario,
        interventions=[a.to_intervention() for a in selected],
        seed=seed,
    )

    notes = [
        "Benefit scores derived from single-action simulator evaluations; "
        "final NWSL verified by simulator."
    ]
    if mapped_status == SolverStatus.FEASIBLE:
        notes.append("Solver returned FEASIBLE (not guaranteed OPTIMAL within time/model limits).")

    return OptimizationOutput(
        solver_name="ortools_cp_sat",
        solver_status=mapped_status,
        is_optimal=(mapped_status == SolverStatus.OPTIMAL),
        selected_actions=selected,
        selected_interventions=[a.to_intervention() for a in selected],
        objective_value=round(
            float(solver.objective_value) / scale
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
            else 0.0,
            6,
        ),
        baseline_nwsl=baseline_nwsl,
        optimized_nwsl=opt_res.metrics.normalized_weighted_service_loss,
        resources_consumed=compute_resources_consumed(selected),
        greedy_baseline_nwsl=greedy_res.metrics.normalized_weighted_service_loss,
        greedy_selected_action_ids=[a.action_id for a in greedy_actions],
        notes=notes,
    )
