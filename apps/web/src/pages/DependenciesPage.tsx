import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useUIStore } from "../state/uiStore";

export function DependenciesPage() {
  const { activeProjectId } = useUIStore();
  const [filterType, setFilterType] = useState<string>("all");

  const { data: topology } = useQuery({
    queryKey: ["graph", activeProjectId],
    queryFn: () => api.getGraph(activeProjectId)
  });

  const edges = (topology?.edges ?? []).filter(
    (e) => filterType === "all" || e.dependency_type === filterType
  );

  return (
    <div className="grid-2">
      <div className="card">
        <h2>NetworkX MultiDiGraph Node Centrality ({activeProjectId})</h2>
        <p className="muted">
          Structural analytics computed on the backend directed multigraph (for inspection only).
        </p>
        <div style={{ maxHeight: 520, overflowY: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>Asset</th>
                <th>Type</th>
                <th>In-Deg</th>
                <th>Out-Deg</th>
                <th>Betweenness</th>
              </tr>
            </thead>
            <tbody>
              {(topology?.nodes ?? []).map((n) => (
                <tr key={n.asset_id}>
                  <td>
                    <strong>{n.asset_id}</strong> ({n.name})
                  </td>
                  <td>{n.asset_type}</td>
                  <td>{n.in_degree}</td>
                  <td>{n.out_degree}</td>
                  <td>{n.betweenness_centrality.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <div className="row mb-2" style={{ justifyContent: "space-between" }}>
          <h2>Directed Dependency Edges ({edges.length})</h2>
          <select
            className="select"
            value={filterType}
            onChange={(e) => setFilterType(e.target.value)}
          >
            <option value="all">All Types</option>
            <option value="electricity">Electricity</option>
            <option value="water">Water</option>
            <option value="access">Access</option>
            <option value="communication">Communication</option>
          </select>
        </div>
        <div style={{ maxHeight: 520, overflowY: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>Source → Target</th>
                <th>Type</th>
                <th>Mode</th>
                <th>Req / Min</th>
                <th>Lag / Grace</th>
              </tr>
            </thead>
            <tbody>
              {edges.map((e) => (
                <tr key={e.dependency_id}>
                  <td>
                    {e.source_asset_id} → {e.target_asset_id}
                  </td>
                  <td>{e.dependency_type}</td>
                  <td>{e.mode}</td>
                  <td>
                    {e.required_fraction} / {e.minimum_fraction}
                  </td>
                  <td>
                    {e.latency_ticks}t / {e.grace_ticks}t
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
