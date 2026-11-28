"""Dependency evaluation with latency, grace periods, hard/soft/alternative modes."""

from __future__ import annotations

from collections import defaultdict

import networkx as nx

from packages.domain import Dependency, DependencyMode


def compute_dependency_supply(
    graph: nx.MultiDiGraph,
    service_history: list[dict[str, float]],
    unmet_streaks: dict[str, int],
    tick: int,
    temporary_service_boosts: dict[str, float] | None = None,
) -> tuple[dict[str, float], dict[str, list[dict[str, object]]]]:
    """Evaluate upstream service supply for all assets from prior-tick states.

    Returns:
      - supply_by_asset: dict[asset_id, float in [0, 1]]
      - violations_by_asset: dict[asset_id, list of violated/crossed dependency metadata]
    """
    supply_by_asset: dict[str, float] = {}
    violations_by_asset: dict[str, list[dict[str, object]]] = defaultdict(list)
    boosts = temporary_service_boosts or {}

    for asset_id in sorted(graph.nodes):
        in_edges = list(graph.in_edges(asset_id, keys=True, data=True))
        if not in_edges:
            supply_by_asset[asset_id] = min(1.0, 1.0 + boosts.get(asset_id, 0.0))
            continue

        # Sort deterministically by dependency_id
        in_edges.sort(key=lambda edge: edge[2])

        hard_scores: list[float] = []
        soft_scores: list[float] = []
        alt_groups: dict[str, list[tuple[Dependency, float]]] = defaultdict(list)

        for source_id, _target_id, dep_id, edge_data in in_edges:
            dep: Dependency = edge_data["dependency"]
            lag = max(1, dep.latency_ticks)
            lookup_tick = tick - lag
            source_service = service_history[lookup_tick][source_id] if lookup_tick >= 0 else 1.0

            if dep.mode == DependencyMode.ALTERNATIVE:
                alt_groups[dep.alternative_group or dep_id].append((dep, source_service))
                continue

            if source_service < dep.minimum_fraction:
                unmet_streaks[dep_id] = unmet_streaks.get(dep_id, 0) + 1
            else:
                unmet_streaks[dep_id] = 0

            grace_active = unmet_streaks[dep_id] <= dep.grace_ticks

            if dep.mode == DependencyMode.HARD:
                if source_service >= dep.required_fraction or grace_active:
                    s_ji = 1.0
                elif source_service >= dep.minimum_fraction:
                    s_ji = max(
                        0.0,
                        min(
                            1.0,
                            source_service / max(1e-9, dep.required_fraction),
                        ),
                    )
                else:
                    s_ji = 0.0
                    violations_by_asset[asset_id].append(
                        {
                            "dependency_id": dep_id,
                            "source_asset_id": source_id,
                            "dependency_type": dep.dependency_type.value,
                            "source_service_fraction": round(source_service, 6),
                            "required_fraction": dep.required_fraction,
                            "minimum_fraction": dep.minimum_fraction,
                            "mode": dep.mode.value,
                        }
                    )
                hard_scores.append(s_ji)
            else:
                # Soft dependency
                if source_service >= dep.required_fraction or grace_active:
                    s_ji = 1.0
                else:
                    raw = max(
                        0.0,
                        min(1.0, source_service / max(1e-9, dep.required_fraction)),
                    )
                    s_ji = max(0.0, min(1.0, 1.0 - dep.importance * (1.0 - raw)))
                    if source_service < dep.minimum_fraction:
                        violations_by_asset[asset_id].append(
                            {
                                "dependency_id": dep_id,
                                "source_asset_id": source_id,
                                "dependency_type": dep.dependency_type.value,
                                "source_service_fraction": round(source_service, 6),
                                "required_fraction": dep.required_fraction,
                                "minimum_fraction": dep.minimum_fraction,
                                "mode": dep.mode.value,
                            }
                        )
                soft_scores.append(s_ji)

        alt_scores: list[float] = []
        for group_name in sorted(alt_groups):
            members = alt_groups[group_name]
            req_total = max(1e-9, max(d.required_fraction for d, _ in members))
            min_req = max(d.minimum_fraction for d, _ in members)
            total_avail = sum(svc for _, svc in members)
            group_key = f"alt:{asset_id}:{group_name}"
            if total_avail < min_req:
                unmet_streaks[group_key] = unmet_streaks.get(group_key, 0) + 1
            else:
                unmet_streaks[group_key] = 0

            max_grace = max(d.grace_ticks for d, _ in members)
            if unmet_streaks[group_key] <= max_grace and total_avail < min_req:
                s_g = 1.0
            else:
                s_g = max(0.0, min(1.0, total_avail / req_total))
                if total_avail < min_req:
                    primary_dep, primary_svc = members[0]
                    violations_by_asset[asset_id].append(
                        {
                            "dependency_id": primary_dep.dependency_id,
                            "source_asset_id": primary_dep.source_asset_id,
                            "dependency_type": primary_dep.dependency_type.value,
                            "source_service_fraction": round(total_avail, 6),
                            "required_fraction": req_total,
                            "minimum_fraction": min_req,
                            "mode": "alternative",
                            "alternative_group": group_name,
                        }
                    )
            alt_scores.append(s_g)

        hard_cap = min(hard_scores) if hard_scores else 1.0
        alt_cap = min(alt_scores) if alt_scores else 1.0
        soft_cap = min(soft_scores) if soft_scores else 1.0
        combined = max(0.0, min(1.0, min(hard_cap, alt_cap) * soft_cap + boosts.get(asset_id, 0.0)))
        supply_by_asset[asset_id] = combined

    return supply_by_asset, violations_by_asset
