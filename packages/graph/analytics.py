"""Graph centrality and structural analytics (for inspection/analysis only)."""

from __future__ import annotations

import networkx as nx


def compute_node_analytics(graph: nx.MultiDiGraph) -> list[dict[str, object]]:
    """Compute degree and betweenness centrality in deterministic asset_id order."""
    simple_digraph = nx.DiGraph()
    for node_id in sorted(graph.nodes):
        simple_digraph.add_node(node_id)
    for u, v in graph.edges():
        simple_digraph.add_edge(u, v)

    centrality = nx.betweenness_centrality(simple_digraph) if len(simple_digraph) > 0 else {}
    results: list[dict[str, object]] = []
    for node_id in sorted(graph.nodes):
        asset = graph.nodes[node_id]["asset"]
        results.append(
            {
                "asset_id": node_id,
                "asset_type": asset.asset_type.value,
                "name": asset.name,
                "in_degree": graph.in_degree(node_id),
                "out_degree": graph.out_degree(node_id),
                "betweenness_centrality": round(float(centrality.get(node_id, 0.0)), 6),
            }
        )
    return results
