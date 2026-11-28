import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { CesiumDigitalTwin } from "../components/CesiumDigitalTwin";
import { DigitalTwin } from "../components/DigitalTwin";
import { StatusBadge } from "../components/StatusBadge";
import { applySnapshotToRunState, createInitialRunState } from "../state/eventReducer";
import { type DependencyLayerFilter, useUIStore } from "../state/uiStore";

export function TwinPage() {
  const {
    activeProjectId,
    activeScenarioId,
    activeRunId,
    selectedAssetId,
    activeLayer,
    setSelectedAssetId,
    setActiveLayer
  } = useUIStore();

  const [rendererMode, setRendererMode] = useState<"cesium" | "r3f">("cesium");

  const { data: assets = [] } = useQuery({
    queryKey: ["assets", activeProjectId],
    queryFn: () => api.getAssets(activeProjectId)
  });

  const { data: dependencies = [] } = useQuery({
    queryKey: ["dependencies", activeProjectId],
    queryFn: () => api.getDependencies(activeProjectId)
  });

  const { data: scenarios = [] } = useQuery({
    queryKey: ["scenarios", activeProjectId],
    queryFn: () => api.listScenarios(activeProjectId)
  });

  const { data: snapshot } = useQuery({
    queryKey: ["snapshot", activeRunId],
    queryFn: () => api.getRunSnapshot(activeRunId!),
    enabled: Boolean(activeRunId),
    refetchInterval: 1500
  });

  const baseState = createInitialRunState(assets);
  const runState = snapshot ? applySnapshotToRunState(baseState, snapshot) : baseState;
  const scenario = scenarios.find((s) => s.scenario.scenario_id === activeScenarioId)?.scenario;

  return (
    <div className="card">
      <div className="row mb-3" style={{ justifyContent: "space-between" }}>
        <h2>Digital Twin Inspector ({activeProjectId})</h2>
        <div className="row">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setRendererMode((m) => (m === "cesium" ? "r3f" : "cesium"))}
          >
            Engine: {rendererMode === "cesium" ? "CesiumJS (GLB)" : "Three.js (R3F)"}
          </button>
          {(["all", "electricity", "water", "access", "communication"] as DependencyLayerFilter[]).map(
            (layer) => (
              <button
                key={layer}
                type="button"
                className="btn btn-secondary"
                style={{ borderColor: activeLayer === layer ? "#38bdf8" : undefined }}
                onClick={() => setActiveLayer(layer)}
              >
                {layer.toUpperCase()}
              </button>
            )
          )}
        </div>
      </div>

      {rendererMode === "cesium" ? (
        <div>
          <div className="muted mb-2" style={{ color: "#fde68a" }}>
            Synthetic hazard intensity — not flood depth.
          </div>
          <div style={{ height: 520, borderRadius: 8, overflow: "hidden", border: "1px solid var(--border-subtle)" }}>
            <CesiumDigitalTwin
              assets={assets}
              dependencies={dependencies}
              runtimeAssets={runState.assets}
              floodSources={scenario?.flood_sources ?? []}
              hazardType={scenario?.hazard_type ?? "synthetic_flood"}
              currentTick={runState.tick}
              activeLayer={activeLayer}
              selectedAssetId={selectedAssetId}
              onSelectAsset={setSelectedAssetId}
              height={520}
            />
          </div>
        </div>
      ) : (
        <DigitalTwin
          assets={assets}
          dependencies={dependencies}
          runtimeAssets={runState.assets}
          floodSources={scenario?.flood_sources ?? []}
          activeLayer={activeLayer}
          selectedAssetId={selectedAssetId}
          onSelectAsset={setSelectedAssetId}
        />
      )}

      <div className="mt-3" style={{ maxHeight: 280, overflowY: "auto" }}>
        <table className="table">
          <thead>
            <tr>
              <th>Asset</th>
              <th>Name</th>
              <th>Type</th>
              <th>Logical State</th>
              <th>Delivered Service</th>
              <th>Physical Damage</th>
              <th>Backup</th>
            </tr>
          </thead>
          <tbody>
            {assets.map((a) => {
              const rt = runState.assets[a.asset_id];
              return (
                <tr
                  key={a.asset_id}
                  onClick={() => setSelectedAssetId(a.asset_id)}
                  style={{
                    cursor: "pointer",
                    background: selectedAssetId === a.asset_id ? "var(--panel-alt)" : undefined
                  }}
                >
                  <td>{a.asset_id}</td>
                  <td>{a.name}</td>
                  <td>{a.asset_type}</td>
                  <td>
                    <StatusBadge state={rt?.state ?? a.logical_state} />
                  </td>
                  <td>{((rt?.deliveredService ?? a.delivered_service_fraction) * 100).toFixed(1)}%</td>
                  <td>{((rt?.physicalDamage ?? a.physical_damage) * 100).toFixed(1)}%</td>
                  <td>{(rt?.backupRemaining ?? 0).toFixed(1)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
