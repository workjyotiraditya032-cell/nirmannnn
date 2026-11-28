"""Unit tests for fixture validation, graph builder, simulator invariants, and metrics."""

from __future__ import annotations

from pathlib import Path

import pytest
from packages.domain import (
    Asset,
    AssetType,
    Dependency,
    DependencyMode,
    DependencyType,
    DistrictModel,
    FloodSource,
    Intervention,
    InterventionType,
    InvalidModelError,
    LogicalState,
    Position,
    ResourcePool,
    Scenario,
)
from packages.graph import build_graph, load_district_dict, load_fixture_dir
from packages.optimization import (
    build_default_defense_catalog,
    exact_small_action_search,
    is_pool_feasible,
    optimize_with_cpsat,
)
from packages.scenario_search import run_paired_monte_carlo, search_high_impact_scenarios
from packages.simulation import build_causal_chain, simulate

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"


def test_fixture_loads_without_schema_errors() -> None:
    district, scenario, interventions = load_fixture_dir(FIXTURES_DIR / "district_v1")
    assert district.project_id == "DISTRICT-V1"
    assert 30 <= len(district.assets) <= 100
    assert len(district.dependencies) >= 15
    assert scenario.scenario_id == "FLOOD-BASE-01"
    assert len(interventions) >= 2


def test_unknown_dependency_target_rejected() -> None:
    with pytest.raises(InvalidModelError):
        load_district_dict(
            {
                "project_id": "BAD-01",
                "name": "Bad District",
                "assets": [
                    {
                        "asset_id": "P-01",
                        "asset_type": "power_substation",
                        "name": "Sub West",
                        "position": {"x": 0.0, "y": 0.0, "z": 0.0},
                    }
                ],
                "dependencies": [
                    {
                        "dependency_id": "DEP-BAD",
                        "source_asset_id": "P-01",
                        "target_asset_id": "DOES-NOT-EXIST",
                        "dependency_type": "electricity",
                        "mode": "hard",
                    }
                ],
            }
        )


def test_duplicate_asset_ids_rejected() -> None:
    with pytest.raises(InvalidModelError):
        load_district_dict(
            {
                "project_id": "DUP-01",
                "name": "Duplicate District",
                "assets": [
                    {
                        "asset_id": "P-01",
                        "asset_type": "power_substation",
                        "name": "Sub 1",
                        "position": {"x": 0.0, "y": 0.0, "z": 0.0},
                    },
                    {
                        "asset_id": "P-01",
                        "asset_type": "power_substation",
                        "name": "Sub 2",
                        "position": {"x": 1.0, "y": 1.0, "z": 0.0},
                    },
                ],
                "dependencies": [],
            }
        )


def test_parallel_typed_edges_in_multidigraph() -> None:
    assets = [
        Asset(
            asset_id="A-1",
            asset_type=AssetType.POWER_SUBSTATION,
            name="A1",
            position=Position(x=0, y=0),
        ),
        Asset(
            asset_id="B-1", asset_type=AssetType.HOSPITAL, name="B1", position=Position(x=5, y=5)
        ),
    ]
    deps = [
        Dependency(
            dependency_id="DEP-ELEC",
            source_asset_id="A-1",
            target_asset_id="B-1",
            dependency_type=DependencyType.ELECTRICITY,
            mode=DependencyMode.HARD,
        ),
        Dependency(
            dependency_id="DEP-COMM",
            source_asset_id="A-1",
            target_asset_id="B-1",
            dependency_type=DependencyType.COMMUNICATION,
            mode=DependencyMode.SOFT,
        ),
    ]
    graph = build_graph(assets, deps)
    assert graph.number_of_edges("A-1", "B-1") == 2


def test_simulator_invariants_and_causal_chain() -> None:
    model, scenario, interventions = load_fixture_dir(FIXTURES_DIR / "district_v1")
    baseline = simulate(model=model, scenario=scenario, seed=1947, run_id="RUN-BASE")
    defended = simulate(
        model=model,
        scenario=scenario,
        interventions=interventions,
        seed=1947,
        run_id="RUN-DEF",
    )

    # Invariants
    prev_seq = 0
    event_ids = {ev.event_id for ev in baseline.events}
    for ev in baseline.events:
        assert ev.sequence > prev_seq
        prev_seq = ev.sequence
        assert ev.run_id == "RUN-BASE"
        for pid in ev.parent_event_ids:
            assert pid in event_ids

    for snap in baseline.snapshots:
        for asset_snap in snap.assets.values():
            assert 0.0 <= asset_snap.delivered_service_fraction <= 1.0
            assert 0.0 <= asset_snap.physical_damage <= 1.0
            assert asset_snap.backup_remaining >= 0.0

    # Intervention improves service loss
    assert (
        defended.metrics.normalized_weighted_service_loss
        < baseline.metrics.normalized_weighted_service_loss
    )

    # Causal chain traces back from H-01 or W-01 to P-01 hazard exposure
    chain, sentences = build_causal_chain(baseline.events, target_asset_id="W-01")
    assert len(chain) >= 3
    assert len(sentences) >= 2
    assert any(ev.asset_id == "P-01" for ev, _ in chain)


def test_repair_restores_damaged_asset() -> None:
    model = DistrictModel(
        project_id="REPAIR-TEST",
        name="Repair Test",
        assets=[
            Asset(
                asset_id="P-01",
                asset_type=AssetType.POWER_SUBSTATION,
                name="Sub",
                position=Position(x=0.0, y=0.0),
                critical_service=True,
                vulnerability_scale=1.5,
                resistance_threshold=0.0,
            )
        ],
        dependencies=[],
    )
    scenario = Scenario(
        scenario_id="SCEN-REP",
        name="Short Flood",
        flood_sources=[
            FloodSource(
                center_x=0.0,
                center_y=0.0,
                radius=10.0,
                peak_intensity=1.0,
                start_tick=0,
                peak_tick=1,
                end_tick=2,
            )
        ],
        seed=1,
        horizon_ticks=15,
    )
    repair = Intervention(
        intervention_id="REP-1",
        type=InterventionType.REPAIR_ASSET,
        target_asset_id="P-01",
        start_tick=4,
        duration_ticks=3,
        resource_cost=2,
        effect={"damage_repair": 1.0},
    )
    res = simulate(model=model, scenario=scenario, interventions=[repair], seed=1)
    assert res.final_state["P-01"].physical_damage == 0.0
    assert res.final_state["P-01"].logical_state == LogicalState.RECOVERED


def test_optimization_and_scenario_search_and_monte_carlo() -> None:
    model, scenario, interventions = load_fixture_dir(FIXTURES_DIR / "district_v1")
    pool = ResourcePool(repair_crews=2, mobile_generators=2, temporary_pumps=1, budget_units=8)
    catalog = build_default_defense_catalog(model, scenario)

    cp_out = optimize_with_cpsat(
        actions=catalog,
        pool=pool,
        model=model,
        scenario=scenario,
        seed=scenario.seed,
    )
    assert is_pool_feasible(cp_out.selected_actions, pool)
    assert cp_out.optimized_nwsl <= cp_out.baseline_nwsl

    exact_out = exact_small_action_search(
        actions=catalog[:4],
        pool=pool,
        model=model,
        scenario=scenario,
        seed=scenario.seed,
        max_actions=2,
    )
    assert is_pool_feasible(exact_out.selected_actions, pool)
    assert not exact_out.is_optimal  # max_actions=2 < 4 so must not falsely claim OPTIMAL

    search_a = search_high_impact_scenarios(model, scenario, budget=4, search_seed=99)
    search_b = search_high_impact_scenarios(model, scenario, budget=4, search_seed=99)
    assert [c.manifest_hash for c in search_a] == [c.manifest_hash for c in search_b]

    mc = run_paired_monte_carlo(model, scenario, interventions, seeds=[11, 12, 13])
    assert len(mc.paired_deltas) == 3
    assert mc.mean_improvement > 0.0


def test_package_boundary_isolation() -> None:
    import ast

    root = Path(__file__).resolve().parents[2]

    def imported_roots(folder: Path) -> set[str]:
        names: set[str] = set()
        for path in folder.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        names.add(alias.name.split(".")[0].lower())
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module.split(".")[0].lower())
        return names

    sim_imports = imported_roots(root / "packages" / "simulation")
    assert sim_imports.isdisjoint({"fastapi", "sqlalchemy", "asyncpg", "psycopg2"})

    domain_imports = imported_roots(root / "packages" / "domain")
    assert domain_imports.isdisjoint({"fastapi", "sqlalchemy", "asyncpg", "psycopg2", "networkx"})


def test_multi_disaster_scenarios_run_deterministically() -> None:
    import json

    from packages.graph import load_scenario_dict

    model, _, _ = load_fixture_dir(FIXTURES_DIR / "district_v1")
    raw_list = json.loads((FIXTURES_DIR / "district_v1" / "scenarios.json").read_text("utf-8"))
    assert len(raw_list) == 5

    for item in raw_list:
        scen = load_scenario_dict(item)
        res_a = simulate(model=model, scenario=scen, seed=scen.seed, run_id=f"A-{scen.scenario_id}")
        res_b = simulate(model=model, scenario=scen, seed=scen.seed, run_id=f"B-{scen.scenario_id}")
        assert res_a.metrics == res_b.metrics
        assert res_a.metrics.normalized_weighted_service_loss > 0.0
