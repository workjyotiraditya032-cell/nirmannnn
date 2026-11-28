"""NetworkX MultiDiGraph construction and validation."""

from __future__ import annotations

import networkx as nx

from packages.domain import (
    MAX_ASSETS_PER_PROJECT,
    MAX_DEPENDENCIES_PER_PROJECT,
    Asset,
    Dependency,
    DistrictModel,
    InvalidModelError,
)


def build_graph(
    assets: list[Asset],
    dependencies: list[Dependency],
) -> nx.MultiDiGraph:
    """Build and validate a directed multigraph of infrastructure assets and dependencies.

    Orientation convention: SOURCE ----supplies/supports----> TARGET.
    """
    if len(assets) > MAX_ASSETS_PER_PROJECT:
        raise InvalidModelError(
            f"Asset count {len(assets)} exceeds maximum {MAX_ASSETS_PER_PROJECT}"
        )
    if len(dependencies) > MAX_DEPENDENCIES_PER_PROJECT:
        raise InvalidModelError(
            f"Dependency count {len(dependencies)} exceeds maximum {MAX_DEPENDENCIES_PER_PROJECT}"
        )

    graph = nx.MultiDiGraph()
    seen_assets: set[str] = set()
    for asset in assets:
        if asset.asset_id in seen_assets:
            raise InvalidModelError(f"Duplicate asset_id: {asset.asset_id}")
        seen_assets.add(asset.asset_id)
        graph.add_node(
            asset.asset_id,
            asset_type=asset.asset_type,
            asset=asset,
        )

    seen_deps: set[str] = set()
    for dep in dependencies:
        if dep.dependency_id in seen_deps:
            raise InvalidModelError(f"Duplicate dependency_id: {dep.dependency_id}")
        seen_deps.add(dep.dependency_id)
        if dep.source_asset_id not in graph:
            raise InvalidModelError(f"Unknown source {dep.source_asset_id}")
        if dep.target_asset_id not in graph:
            raise InvalidModelError(f"Unknown target {dep.target_asset_id}")
        graph.add_edge(
            dep.source_asset_id,
            dep.target_asset_id,
            key=dep.dependency_id,
            dependency_type=dep.dependency_type,
            dependency=dep,
        )

    return graph


def validate_district_model(model: DistrictModel) -> nx.MultiDiGraph:
    """Validate a DistrictModel and return its constructed MultiDiGraph."""
    return build_graph(model.assets, model.dependencies)
