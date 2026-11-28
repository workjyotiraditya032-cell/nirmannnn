import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, CheckCircle2, Layers, Pause, Play, RotateCcw, ShieldCheck, Square } from "lucide-react";
import type {
  ComparisonResponseDTO,
  RunAiAnalysisResponseDTO,
  SimulationEventDTO
} from "@aftershock/contracts";
import { api } from "../api/client";
import { CesiumDigitalTwin, type CityLayerVisibility } from "../components/CesiumDigitalTwin";
import { DigitalTwin } from "../components/DigitalTwin";
import { StatusBadge } from "../components/StatusBadge";
import { useRunStream } from "../hooks/useRunStream";
import {
  applySimulationEvent,
  applySnapshotToRunState,
  createInitialRunState,
  type RunState
} from "../state/eventReducer";
import { type DependencyLayerFilter, useUIStore } from "../state/uiStore";

export function MissionControlPage() {
  const queryClient = useQueryClient();
  const {
    activeProjectId,
    activeScenarioId,
    activeRunId,
    baselineRunId,
    selectedAssetId,
    activeLayer,
    setActiveProjectId,
    setActiveScenarioId,
    setActiveRunId,
    setBaselineRunId,
    setInterventionRunId,
    setSelectedAssetId,
    setActiveLayer,
    setStagedInterventions
  } = useUIStore();

  const { data: projects = [], refetch: refetchProjects } = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects
  });

  const { data: assets = [], refetch: refetchAssets } = useQuery({
    queryKey: ["assets", activeProjectId],
    queryFn: () => api.getAssets(activeProjectId),
    enabled: Boolean(activeProjectId)
  });

  const { data: dependencies = [], refetch: refetchDeps } = useQuery({
    queryKey: ["dependencies", activeProjectId],
    queryFn: () => api.getDependencies(activeProjectId),
    enabled: Boolean(activeProjectId)
  });

  const { data: scenarios = [] } = useQuery({
    queryKey: ["scenarios", activeProjectId],
    queryFn: () => api.listScenarios(activeProjectId),
    enabled: Boolean(activeProjectId)
  });

  const { data: activeRun, refetch: refetchRun } = useQuery({
    queryKey: ["run", activeRunId],
    queryFn: () => api.getRun(activeRunId!),
    enabled: Boolean(activeRunId),
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status === "running" || status === "pending" ? 700 : false;
    }
  });

  const [runState, setRunState] = useState<RunState>(() => createInitialRunState([]));
  const [eventsLog, setEventsLog] = useState<SimulationEventDTO[]>([]);
  const [districtLoaded, setDistrictLoaded] = useState(true);
  const [seedInput, setSeedInput] = useState<number>(1947);
  const [rendererMode, setRendererMode] = useState<"cesium" | "r3f">("cesium");
  const [basemapMode, setBasemapMode] = useState<"satellite" | "osm" | "grid">("satellite");
  const [layerVis, setLayerVis] = useState<CityLayerVisibility>({
    buildings: true,
    heatmap: true,
    roads: true
  });
  const [isReplaying, setIsReplaying] = useState(false);
  const [rightTab, setRightTab] = useState<"summary" | "events">("summary");
  const [aiAnalysis, setAiAnalysis] = useState<RunAiAnalysisResponseDTO | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiQuestion, setAiQuestion] = useState("");
  const [lastComparison, setLastComparison] = useState<ComparisonResponseDTO | null>(null);
  const [isDefendedRun, setIsDefendedRun] = useState(false);

  useEffect(() => {
    if (assets.length > 0 && !activeRunId) {
      setRunState(createInitialRunState(assets));
    }
  }, [assets, activeRunId]);

  useEffect(() => {
    const matched = scenarios.find((s) => s.scenario.scenario_id === activeScenarioId);
    if (matched) {
      setSeedInput(matched.scenario.seed);
    } else if (scenarios.length > 0) {
      setActiveScenarioId(scenarios[0].scenario.scenario_id);
      setSeedInput(scenarios[0].scenario.seed);
    }
  }, [scenarios, activeScenarioId, setActiveScenarioId]);

  const handleEvents = useCallback((incoming: SimulationEventDTO[]) => {
    setEventsLog((prev) => {
      const seen = new Set(prev.map((e) => e.sequence));
      const added = incoming.filter((e) => !seen.has(e.sequence));
      if (added.length === 0) return prev;
      return [...prev, ...added].sort((a, b) => a.sequence - b.sequence);
    });
    setRunState((prev) => incoming.reduce((acc, ev) => applySimulationEvent(acc, ev), prev));
  }, []);

  useRunStream(activeRunId, handleEvents);

  useEffect(() => {
    if (activeRun?.status === "completed" && activeRunId) {
      void api.getRunSnapshot(activeRunId).then((snap) => {
        setRunState((prev) => applySnapshotToRunState({ ...prev, completed: true }, snap));
      });
      void api.getRunEvents(activeRunId).then(handleEvents);
      setAiLoading(true);
      void api
        .analyzeRun(activeRunId)
        .then((res) => {
          setAiAnalysis(res);
          setRightTab("summary");
        })
        .finally(() => setAiLoading(false));

      if (isDefendedRun && baselineRunId && baselineRunId !== activeRunId) {
        void api
          .createComparison(baselineRunId, activeRunId)
          .then((cmp) => setLastComparison(cmp))
          .catch(() => {});
      }
    }
  }, [activeRun?.status, activeRunId, isDefendedRun, baselineRunId, handleEvents]);

  const currentScenario = useMemo(
    () => scenarios.find((s) => s.scenario.scenario_id === activeScenarioId)?.scenario,
    [scenarios, activeScenarioId]
  );

  const handleLoadDemoDistrict = async () => {
    await refetchProjects();
    await refetchAssets();
    await refetchDeps();
    setDistrictLoaded(true);
    setRunState(createInitialRunState(assets));
    setEventsLog([]);
  };

  const handleLaunchBaseline = async () => {
    setIsReplaying(false);
    setIsDefendedRun(false);
    setLastComparison(null);
    setAiAnalysis(null);
    setRightTab("summary");
    setEventsLog([]);
    setRunState(createInitialRunState(assets));
    const created = await api.createRun({
      project_id: activeProjectId,
      scenario_id: activeScenarioId,
      seed: seedInput,
      interventions: [],
      auto_start: true,
      step_delay_ms: 110
    });
    setActiveRunId(created.run_id);
    setBaselineRunId(created.run_id);
    void queryClient.invalidateQueries({ queryKey: ["runs"] });
  };

  const handleProtectAndCompare = async () => {
    if (!aiAnalysis || aiAnalysis.recommended_interventions.length === 0) return;
    const recs = aiAnalysis.recommended_interventions;
    setStagedInterventions(recs);
    setIsReplaying(false);
    setIsDefendedRun(true);
    setAiAnalysis(null);
    setEventsLog([]);
    setRunState(createInitialRunState(assets));
    const created = await api.createRun({
      project_id: activeProjectId,
      scenario_id: activeScenarioId,
      seed: seedInput,
      interventions: recs,
      auto_start: true,
      step_delay_ms: 110
    });
    setActiveRunId(created.run_id);
    setInterventionRunId(created.run_id);
    void queryClient.invalidateQueries({ queryKey: ["runs"] });
  };

  const handleResetDemo = async () => {
    await api.resetDemo();
    setActiveRunId(null);
    setBaselineRunId(null);
    setInterventionRunId(null);
    setLastComparison(null);
    setAiAnalysis(null);
    setIsDefendedRun(false);
    setEventsLog([]);
    await queryClient.invalidateQueries();
  };

  const handleAskAi = async () => {
    if (!activeRunId || !aiQuestion.trim()) return;
    setAiLoading(true);
    try {
      const res = await api.analyzeRun(activeRunId, { question: aiQuestion.trim() });
      setAiAnalysis(res);
    } finally {
      setAiLoading(false);
    }
  };

  useEffect(() => {
    if (!isReplaying || !activeRunId || !currentScenario) return;
    const maxTick = Math.max(0, currentScenario.horizon_ticks - 1);
    const timer = window.setInterval(() => {
      setRunState((prev) => {
        const nextTick = prev.tick >= maxTick ? 0 : prev.tick + 1;
        void api.getRunSnapshot(activeRunId, nextTick).then((snap) => {
          setRunState((cur) => ({
            ...applySnapshotToRunState(cur, snap),
            tick: nextTick
          }));
        });
        if (nextTick >= maxTick) {
          setIsReplaying(false);
        }
        return { ...prev, tick: nextTick };
      });
    }, 180);
    return () => window.clearInterval(timer);
  }, [isReplaying, activeRunId, currentScenario]);

  const handleScrubTick = async (tickVal: number) => {
    setIsReplaying(false);
    if (!activeRunId) return;
    const snap = await api.getRunSnapshot(activeRunId, tickVal);
    setRunState((prev) => ({
      ...applySnapshotToRunState(prev, snap),
      tick: tickVal
    }));
  };

  const disasterShortLabel = useMemo(() => {
    const ht = currentScenario?.hazard_type ?? "synthetic_flood";
    if (ht === "synthetic_earthquake") return "Earthquake";
    if (ht === "synthetic_cyclone") return "Cyclone";
    if (ht === "synthetic_wildfire") return "Wildfire";
    if (ht === "synthetic_cyber_blackout") return "Cyber/Grid";
    return "Flood";
  }, [currentScenario]);

  const selectedAsset = assets.find((a) => a.asset_id === selectedAssetId);
  const selectedRuntime = selectedAssetId ? runState.assets[selectedAssetId] : undefined;

  const cityHealthPct = activeRun?.metrics
    ? Math.max(0, (1 - activeRun.metrics.normalized_weighted_service_loss) * 100)
    : null;
  const hospitalHealthPct = activeRun?.metrics
    ? activeRun.metrics.critical_service_availability_min * 100
    : null;

  return (
    <div className="city-viewport-shell">
      {rendererMode === "cesium" ? (
        <CesiumDigitalTwin
          assets={assets}
          dependencies={dependencies}
          runtimeAssets={runState.assets}
          floodSources={currentScenario?.flood_sources ?? []}
          hazardType={currentScenario?.hazard_type ?? "synthetic_flood"}
          currentTick={runState.tick}
          isRunning={activeRun?.status === "running" || isReplaying}
          activeLayer={activeLayer}
          selectedAssetId={selectedAssetId}
          onSelectAsset={setSelectedAssetId}
          layerVisibility={layerVis}
          basemapMode={basemapMode}
          height="100%"
        />
      ) : (
        <DigitalTwin
          assets={assets}
          dependencies={dependencies}
          runtimeAssets={runState.assets}
          floodSources={currentScenario?.flood_sources ?? []}
          activeLayer={activeLayer}
          selectedAssetId={selectedAssetId}
          onSelectAsset={setSelectedAssetId}
        />
      )}

      {/* TOP-LEFT HUD: Simple Map Legend & Clicked Building Info */}
      <aside className="hud-panel hud-top-left">
        <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>
          Map Color Guide
        </div>
        <div className="muted" style={{ marginBottom: 6 }}>
          Colors show how hard an area is hit:
        </div>
        <div className="heatmap-bar" />
        <div className="row mt-2 muted" style={{ justifyContent: "space-between", fontSize: 10.5 }}>
          <span>Safe</span>
          <span>Strained</span>
          <span>Severely Hit</span>
        </div>
        <div
          className="mt-2"
          style={{
            fontSize: 10.5,
            color: "#fde68a",
            background: "rgba(66, 32, 6, 0.55)",
            padding: "4px 7px",
            borderRadius: 5,
            border: "1px solid rgba(245, 158, 11, 0.35)"
          }}
        >
          Synthetic hazard intensity — not flood depth.
        </div>

        <div className="mt-3" style={{ borderTop: "1px solid var(--border-subtle)", paddingTop: 8 }}>
          <div style={{ fontWeight: 700, fontSize: 12, marginBottom: 4 }}>
            Clicked Building Status
          </div>
          {selectedAsset ? (
            <div>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong style={{ fontSize: 12 }}>{selectedAsset.name}</strong>
                <StatusBadge state={selectedRuntime?.state ?? selectedAsset.logical_state} />
              </div>
              <div className="muted mt-2" style={{ lineHeight: 1.5 }}>
                Working Level:{" "}
                <strong>{((selectedRuntime?.deliveredService ?? 1) * 100).toFixed(0)}%</strong>
                <br />
                Physical Damage:{" "}
                <strong>{((selectedRuntime?.physicalDamage ?? 0) * 100).toFixed(0)}%</strong>
                <br />
                Backup Left:{" "}
                <strong>{(selectedRuntime?.backupRemaining ?? 0).toFixed(0)} mins</strong>
              </div>
            </div>
          ) : (
            <div className="muted">Click any building on the 3D map to check it.</div>
          )}
        </div>
      </aside>

      {/* TOP-CENTER HUD: Step 1 — Pick a Disaster & Run */}
      <div className="hud-panel hud-top-center">
        <div style={{ fontSize: 11.5, color: "#7dd3fc", fontWeight: 700 }}>
          STEP 1: PICK A DISASTER &amp; WATCH THE DOMINO EFFECT
        </div>
        <div className="row" style={{ justifyContent: "center" }}>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ fontSize: 11, padding: "4px 8px" }}
            onClick={handleLoadDemoDistrict}
          >
            Load Demo District
          </button>
          <select
            className="select"
            aria-label="Select District"
            value={activeProjectId}
            onChange={(e) => {
              setActiveProjectId(e.target.value);
              setActiveRunId(null);
            }}
          >
            {projects.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                {p.name}
              </option>
            ))}
          </select>
          <select
            className="select"
            aria-label="Select Scenario"
            value={activeScenarioId}
            onChange={(e) => setActiveScenarioId(e.target.value)}
          >
            {scenarios.map((s) => (
              <option key={s.scenario.scenario_id} value={s.scenario.scenario_id}>
                {s.scenario.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn"
            disabled={!districtLoaded}
            onClick={handleLaunchBaseline}
          >
            <Play size={13} /> Run {disasterShortLabel} Scenario
          </button>
          {activeRun?.status === "running" && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={async () => {
                if (activeRunId) {
                  await api.pauseRun(activeRunId);
                  void refetchRun();
                }
              }}
            >
              <Pause size={13} /> Pause
            </button>
          )}
          {activeRun?.status === "paused" && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={async () => {
                if (activeRunId) {
                  await api.resumeRun(activeRunId);
                  void refetchRun();
                }
              }}
            >
              <Play size={13} /> Resume
            </button>
          )}
          {(activeRun?.status === "running" || activeRun?.status === "paused") && (
            <button
              type="button"
              className="btn btn-danger"
              onClick={async () => {
                if (activeRunId) {
                  await api.cancelRun(activeRunId);
                  void refetchRun();
                }
              }}
            >
              <Square size={13} />
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={handleResetDemo}>
            <RotateCcw size={13} /> Start Over
          </button>
        </div>

        <div className="row muted" style={{ fontSize: 11 }}>
          <span>Time Step: {runState.tick} mins</span>
          {activeRun?.status === "running" && (
            <span className="badge badge-degraded">Simulating live...</span>
          )}
          {activeRun?.status === "completed" && (
            <span className="badge badge-operational">Simulation completed</span>
          )}
        </div>
      </div>

      {/* TOP-RIGHT HUD: Step 2 & 3 — Plain-English Results & AI Protection Plan */}
      <aside className="hud-panel hud-top-right">
        <div style={{ fontWeight: 700, fontSize: 12.5, color: "#7dd3fc", marginBottom: 6 }}>
          STEP 2: WHAT HAPPENED TO THE CITY?
        </div>

        <div className="grid-3" style={{ gridTemplateColumns: "1fr 1fr", gap: 6 }}>
          <div className="card" style={{ padding: "7px 9px", background: "var(--panel-alt)" }}>
            <div className="muted" style={{ fontSize: 10 }}>Overall City Health</div>
            <div style={{ fontSize: 16, fontWeight: 700 }}>
              {cityHealthPct !== null ? `${cityHealthPct.toFixed(0)}% Working` : "Ready"}
            </div>
            <div className="muted" style={{ fontSize: 9.5 }}>
              Weighted Service Loss:{" "}
              {activeRun?.metrics ? activeRun.metrics.weighted_service_loss.toFixed(1) : "—"}
            </div>
          </div>

          <div className="card" style={{ padding: "7px 9px", background: "var(--panel-alt)" }}>
            <div className="muted" style={{ fontSize: 10 }}>Domino Failures</div>
            <div style={{ fontSize: 16, fontWeight: 700 }}>
              {activeRun?.metrics ? `${activeRun.metrics.cascade_size} Places` : "—"}
            </div>
            <div className="muted" style={{ fontSize: 9.5 }}>
              Emergency Lowest:{" "}
              {hospitalHealthPct !== null ? `${hospitalHealthPct.toFixed(0)}%` : "—"}
            </div>
          </div>
        </div>

        {lastComparison && (
          <div
            className="card mt-2"
            style={{
              background: "rgba(5, 46, 22, 0.75)",
              borderColor: "#22c55e",
              padding: "8px 10px",
              fontSize: 11.5
            }}
          >
            <div style={{ fontWeight: 700, color: "#86efac", display: "flex", alignItems: "center", gap: 5 }}>
              <CheckCircle2 size={14} /> Protection Worked!
            </div>
            <div className="mt-2">
              Service Loss dropped by{" "}
              <strong>{(lastComparison.absolute_nwsl_improvement * 100).toFixed(1)}%</strong> and{" "}
              <strong>{lastComparison.cascade_size_reduction}</strong> fewer buildings failed!
            </div>
          </div>
        )}

        <div className="row mt-2" style={{ borderTop: "1px solid var(--border-subtle)", paddingTop: 7 }}>
          <button
            type="button"
            className="btn btn-secondary"
            style={{
              padding: "3px 8px",
              fontSize: 11,
              borderColor: rightTab === "summary" ? "#38bdf8" : undefined
            }}
            onClick={() => setRightTab("summary")}
          >
            <Bot size={12} /> AI Plain-English Report
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            style={{
              padding: "3px 8px",
              fontSize: 11,
              borderColor: rightTab === "events" ? "#38bdf8" : undefined
            }}
            onClick={() => setRightTab("events")}
          >
            Timeline ({eventsLog.length})
          </button>
        </div>

        {rightTab === "summary" ? (
          <div className="mt-2" style={{ maxHeight: 235, overflowY: "auto", fontSize: 11.5 }}>
            {aiLoading && <div className="muted">AI is reading the simulation and finding fixes...</div>}
            {!aiLoading && !aiAnalysis && (
              <div className="muted">
                Click <strong>Run Scenario</strong> at the top. When it finishes, the AI will explain
                what broke and give you a 1-click fix button.
              </div>
            )}
            {aiAnalysis && (
              <div>
                <div style={{ lineHeight: 1.45, marginBottom: 6 }}>
                  {aiAnalysis.question_answer ?? aiAnalysis.executive_summary}
                </div>

                {!isDefendedRun && aiAnalysis.recommended_interventions.length > 0 && (
                  <div
                    style={{
                      borderTop: "1px solid var(--border-subtle)",
                      paddingTop: 6,
                      marginTop: 6
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 11, color: "#86efac", marginBottom: 4 }}>
                      STEP 3: FIX IT &amp; COMPARE
                    </div>
                    <button
                      type="button"
                      className="btn"
                      style={{ width: "100%", justifyContent: "center", background: "#059669" }}
                      onClick={() => void handleProtectAndCompare()}
                    >
                      <ShieldCheck size={14} /> Protect City &amp; Compare Before/After
                    </button>
                  </div>
                )}

                <div className="row mt-2">
                  <input
                    className="input"
                    style={{ flex: 1, fontSize: 11 }}
                    placeholder="Ask anything (e.g. Why did hospital fail?)"
                    value={aiQuestion}
                    onChange={(e) => setAiQuestion(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && void handleAskAi()}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: "4px 8px", fontSize: 11 }}
                    onClick={() => void handleAskAi()}
                  >
                    Ask
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div style={{ maxHeight: 210, overflowY: "auto" }} className="mt-2">
            <table className="table">
              <thead>
                <tr>
                  <th>Min</th>
                  <th>Place</th>
                  <th>What Happened</th>
                </tr>
              </thead>
              <tbody>
                {[...eventsLog].reverse().slice(0, 45).map((ev) => (
                  <tr
                    key={ev.event_id}
                    onClick={() => ev.asset_id && setSelectedAssetId(ev.asset_id)}
                    style={{ cursor: ev.asset_id ? "pointer" : "default" }}
                  >
                    <td>{ev.tick}</td>
                    <td>{ev.asset_id ?? "City"}</td>
                    <td>{ev.event_type.replaceAll("_", " ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </aside>

      {/* BOTTOM-RIGHT HUD: Simple Map Toggles */}
      <aside className="hud-panel hud-bottom-right">
        <div className="row mb-2" style={{ justifyContent: "space-between" }}>
          <span style={{ fontWeight: 700, fontSize: 12, display: "flex", alignItems: "center", gap: 5 }}>
            <Layers size={13} /> Map Layers
          </span>
          <div className="row">
            <select
              className="select"
              style={{ padding: "2px 6px", fontSize: 11 }}
              value={basemapMode}
              onChange={(e) => setBasemapMode(e.target.value as "satellite" | "osm" | "grid")}
            >
              <option value="satellite">Satellite View</option>
              <option value="osm">Street Map</option>
              <option value="grid">Clean Dark Map</option>
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              style={{ padding: "2px 7px", fontSize: 11 }}
              onClick={() => setRendererMode((m) => (m === "cesium" ? "r3f" : "cesium"))}
            >
              {rendererMode === "cesium" ? "3D City" : "Simple 3D"}
            </button>
          </div>
        </div>

        <div className="row" style={{ gap: 10, fontSize: 11.5 }}>
          <label className="row" style={{ cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={layerVis.buildings}
              onChange={(e) => setLayerVis({ ...layerVis, buildings: e.target.checked })}
            />
            Buildings
          </label>
          <label className="row" style={{ cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={layerVis.heatmap}
              onChange={(e) => setLayerVis({ ...layerVis, heatmap: e.target.checked })}
            />
            Danger Zone
          </label>
          <label className="row" style={{ cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={layerVis.roads}
              onChange={(e) => setLayerVis({ ...layerVis, roads: e.target.checked })}
            />
            Roads
          </label>
        </div>

        <div className="row mt-2">
          {[
            { id: "all", label: "All Links" },
            { id: "electricity", label: "Power" },
            { id: "water", label: "Water" },
            { id: "access", label: "Roads" },
            { id: "communication", label: "Telecom" }
          ].map((layer) => (
            <button
              key={layer.id}
              type="button"
              className="btn btn-secondary"
              style={{
                padding: "3px 7px",
                fontSize: 10.5,
                borderColor: activeLayer === layer.id ? "#38bdf8" : undefined
              }}
              onClick={() => setActiveLayer(layer.id as DependencyLayerFilter)}
            >
              {layer.label}
            </button>
          ))}
        </div>
      </aside>

      {/* BOTTOM-CENTER HUD: Replay Animation Slider */}
      {activeRun?.status === "completed" && currentScenario && (
        <div className="hud-panel hud-bottom-center">
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: "4px 10px", fontSize: 11 }}
            onClick={() => {
              if (!isReplaying) {
                setRunState((prev) => ({ ...prev, tick: 0 }));
              }
              setIsReplaying((r) => !r);
            }}
          >
            {isReplaying ? <Pause size={12} /> : <Play size={12} />}
            {isReplaying ? "Pause Replay" : "Replay Animation"}
          </button>
          <label className="row muted" style={{ fontSize: 11 }}>
            <span>
              Minute {runState.tick} / {currentScenario.horizon_ticks - 1}
            </span>
            <input
              type="range"
              min={0}
              max={Math.max(0, currentScenario.horizon_ticks - 1)}
              value={runState.tick}
              onChange={(e) => void handleScrubTick(Number(e.target.value))}
              style={{ width: 170 }}
            />
          </label>
        </div>
      )}
    </div>
  );
}
