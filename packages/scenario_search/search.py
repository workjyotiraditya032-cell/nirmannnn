"""Reproducible scenario stress-test search and paired Monte Carlo runner."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from packages.domain import (
    MAX_FLOOD_RADIUS,
    MAX_HAZARD_INTENSITY,
    DistrictModel,
    FloodSource,
    Intervention,
    Scenario,
    canonical_hash,
)
from packages.simulation import simulate


@dataclass(frozen=True)
class ScenarioVector:
    source_x: float
    source_y: float
    radius: float
    peak_intensity: float
    start_tick: int


@dataclass
class ScenarioCandidateResult:
    rank: int
    candidate_id: str
    scenario: Scenario
    manifest_hash: str
    seed: int
    normalized_weighted_service_loss: float
    cascade_size: int
    critical_service_availability_min: float


@dataclass
class PairedSeedDelta:
    seed: int
    baseline_nwsl: float
    intervention_nwsl: float
    nwsl_improvement: float
    baseline_cascade_size: int
    intervention_cascade_size: int


@dataclass
class PairedMonteCarloOutput:
    draw_set_id: str
    seeds: list[int]
    paired_deltas: list[PairedSeedDelta]
    mean_baseline_nwsl: float
    mean_intervention_nwsl: float
    mean_improvement: float
    min_improvement: float
    max_improvement: float


def decode_scenario_vector(
    vec: ScenarioVector,
    candidate_id: str,
    base_horizon_ticks: int,
    tick_seconds: int,
    seed: int,
) -> Scenario:
    start_tick = max(0, min(vec.start_tick, max(0, base_horizon_ticks - 6)))
    peak_tick = min(base_horizon_ticks - 1, start_tick + 4)
    end_tick = min(base_horizon_ticks - 1, peak_tick + 16)
    return Scenario(
        scenario_id=candidate_id,
        name=f"Search Candidate {candidate_id}",
        hazard_type="synthetic_flood",
        flood_sources=[
            FloodSource(
                center_x=round(vec.source_x, 3),
                center_y=round(vec.source_y, 3),
                radius=round(min(MAX_FLOOD_RADIUS, max(5.0, vec.radius)), 3),
                peak_intensity=round(min(MAX_HAZARD_INTENSITY, max(0.2, vec.peak_intensity)), 3),
                start_tick=start_tick,
                peak_tick=peak_tick,
                end_tick=end_tick,
            )
        ],
        seed=seed,
        horizon_ticks=base_horizon_ticks,
        tick_seconds=tick_seconds,
    )


def search_high_impact_scenarios(
    model: DistrictModel,
    base_scenario: Scenario,
    budget: int = 12,
    search_seed: int = 42,
    method: str = "random",
    max_intensity: float = 1.6,
    min_radius: float = 12.0,
    max_radius: float = 30.0,
) -> list[ScenarioCandidateResult]:
    """Discover high-impact synthetic flood scenarios via random, grid, or evolutionary search."""
    xs = [a.position.x for a in model.assets]
    ys = [a.position.y for a in model.assets]
    min_x, max_x = (min(xs), max(xs)) if xs else (-30.0, 30.0)
    min_y, max_y = (min(ys), max(ys)) if ys else (-30.0, 30.0)

    budget = max(1, min(budget, 50))
    rng = np.random.default_rng(search_seed)

    def _evaluate_vector(vec: ScenarioVector, idx: int) -> ScenarioCandidateResult:
        cid = f"SEARCH-{search_seed}-{idx:03d}"
        cand_scenario = decode_scenario_vector(
            vec=vec,
            candidate_id=cid,
            base_horizon_ticks=base_scenario.horizon_ticks,
            tick_seconds=base_scenario.tick_seconds,
            seed=base_scenario.seed,
        )
        res = simulate(
            model=model,
            scenario=cand_scenario,
            interventions=[],
            seed=base_scenario.seed,
            run_id=cid,
        )
        return ScenarioCandidateResult(
            rank=0,
            candidate_id=cid,
            scenario=cand_scenario,
            manifest_hash=canonical_hash(res.manifest),
            seed=base_scenario.seed,
            normalized_weighted_service_loss=res.metrics.normalized_weighted_service_loss,
            cascade_size=res.metrics.cascade_size,
            critical_service_availability_min=res.metrics.critical_service_availability_min,
        )

    candidates: list[ScenarioCandidateResult] = []
    if method == "evolutionary":
        pop_size = max(4, min(8, budget // 2))
        population: list[tuple[ScenarioVector, ScenarioCandidateResult]] = []
        eval_idx = 0
        for _ in range(min(pop_size, budget)):
            eval_idx += 1
            vec = ScenarioVector(
                source_x=float(rng.uniform(min_x, max_x)),
                source_y=float(rng.uniform(min_y, max_y)),
                radius=float(rng.uniform(min_radius, max_radius)),
                peak_intensity=float(rng.uniform(0.8, min(MAX_HAZARD_INTENSITY, max_intensity))),
                start_tick=int(rng.integers(0, max(1, min(6, base_scenario.horizon_ticks // 4)))),
            )
            res = _evaluate_vector(vec, eval_idx)
            population.append((vec, res))
            candidates.append(res)

        while eval_idx < budget:
            population.sort(
                key=lambda item: (
                    -item[1].normalized_weighted_service_loss,
                    -item[1].cascade_size,
                )
            )
            elites = population[: max(2, len(population) // 2)]
            parent_vec, _ = elites[int(rng.integers(0, len(elites)))]
            eval_idx += 1
            mutated = ScenarioVector(
                source_x=float(np.clip(parent_vec.source_x + rng.normal(0.0, 6.0), min_x, max_x)),
                source_y=float(np.clip(parent_vec.source_y + rng.normal(0.0, 6.0), min_y, max_y)),
                radius=float(
                    np.clip(parent_vec.radius + rng.normal(0.0, 3.0), min_radius, max_radius)
                ),
                peak_intensity=float(
                    np.clip(
                        parent_vec.peak_intensity + rng.normal(0.0, 0.15),
                        0.6,
                        min(MAX_HAZARD_INTENSITY, max_intensity),
                    )
                ),
                start_tick=int(
                    np.clip(
                        parent_vec.start_tick + int(rng.integers(-1, 2)),
                        0,
                        max(1, min(6, base_scenario.horizon_ticks // 4)),
                    )
                ),
            )
            res = _evaluate_vector(mutated, eval_idx)
            population.append((mutated, res))
            candidates.append(res)
    elif method == "grid":
        grid_n = max(2, int(np.ceil(np.sqrt(budget))))
        gx = np.linspace(min_x, max_x, grid_n)
        gy = np.linspace(min_y, max_y, grid_n)
        eval_idx = 0
        for x in gx:
            for y in gy:
                if eval_idx >= budget:
                    break
                eval_idx += 1
                vec = ScenarioVector(
                    source_x=float(x),
                    source_y=float(y),
                    radius=float((min_radius + max_radius) / 2.0),
                    peak_intensity=float(min(MAX_HAZARD_INTENSITY, max_intensity)),
                    start_tick=1,
                )
                candidates.append(_evaluate_vector(vec, eval_idx))
    else:
        for eval_idx in range(1, budget + 1):
            vec = ScenarioVector(
                source_x=float(rng.uniform(min_x, max_x)),
                source_y=float(rng.uniform(min_y, max_y)),
                radius=float(rng.uniform(min_radius, max_radius)),
                peak_intensity=float(rng.uniform(0.8, min(MAX_HAZARD_INTENSITY, max_intensity))),
                start_tick=int(rng.integers(0, max(1, min(6, base_scenario.horizon_ticks // 4)))),
            )
            candidates.append(_evaluate_vector(vec, eval_idx))

    candidates.sort(
        key=lambda c: (
            -c.normalized_weighted_service_loss,
            -c.cascade_size,
            c.candidate_id,
        )
    )
    for rank_idx, item in enumerate(candidates, start=1):
        item.rank = rank_idx
    return candidates


def run_paired_monte_carlo(
    model: DistrictModel,
    scenario: Scenario,
    interventions: list[Intervention],
    seeds: list[int],
    draw_set_id: str | None = None,
) -> PairedMonteCarloOutput:
    """Evaluate baseline vs intervention across identical paired seeds."""
    if not seeds:
        seeds = [scenario.seed + i for i in range(10)]
    resolved_draw_set_id = draw_set_id or f"DRAWSET-PAIR-{seeds[0]}-{len(seeds)}"

    deltas: list[PairedSeedDelta] = []
    for seed in seeds:
        b_res = simulate(
            model=model,
            scenario=scenario,
            interventions=[],
            seed=seed,
            run_id=f"MC-BASE-{seed}",
            uncertainty_draw_set_id=resolved_draw_set_id,
        )
        i_res = simulate(
            model=model,
            scenario=scenario,
            interventions=interventions,
            seed=seed,
            run_id=f"MC-INT-{seed}",
            uncertainty_draw_set_id=resolved_draw_set_id,
        )
        b_nwsl = b_res.metrics.normalized_weighted_service_loss
        i_nwsl = i_res.metrics.normalized_weighted_service_loss
        deltas.append(
            PairedSeedDelta(
                seed=seed,
                baseline_nwsl=b_nwsl,
                intervention_nwsl=i_nwsl,
                nwsl_improvement=round(b_nwsl - i_nwsl, 6),
                baseline_cascade_size=b_res.metrics.cascade_size,
                intervention_cascade_size=i_res.metrics.cascade_size,
            )
        )

    improvements = [d.nwsl_improvement for d in deltas]
    return PairedMonteCarloOutput(
        draw_set_id=resolved_draw_set_id,
        seeds=list(seeds),
        paired_deltas=deltas,
        mean_baseline_nwsl=round(sum(d.baseline_nwsl for d in deltas) / len(deltas), 6),
        mean_intervention_nwsl=round(sum(d.intervention_nwsl for d in deltas) / len(deltas), 6),
        mean_improvement=round(sum(improvements) / len(improvements), 6),
        min_improvement=round(min(improvements), 6),
        max_improvement=round(max(improvements), 6),
    )
