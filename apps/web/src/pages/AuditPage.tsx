import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, Sparkles } from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useUIStore } from "../state/uiStore";

export function AuditPage() {
  const { activeRunId, selectedAssetId, setActiveRunId, setSelectedAssetId, setStagedInterventions } =
    useUIStore();
  const [replayTick, setReplayTick] = useState<number>(0);
  const [question, setQuestion] = useState<string>("");

  const { data: runs = [] } = useQuery({
    queryKey: ["runs"],
    queryFn: api.listRuns
  });

  const currentRun = runs.find((r) => r.run_id === activeRunId) ?? runs[0] ?? null;
  const resolvedRunId = currentRun?.run_id ?? null;

  const { data: aiAnalysis, isFetching: aiLoading } = useQuery({
    queryKey: ["ai-analysis", resolvedRunId],
    queryFn: () => api.analyzeRun(resolvedRunId!),
    enabled: Boolean(resolvedRunId && currentRun?.status === "completed")
  });

  const askMutation = useMutation({
    mutationFn: (q: string) => api.analyzeRun(resolvedRunId!, { question: q })
  });

  const activeAi = askMutation.data ?? aiAnalysis;

  const { data: causal } = useQuery({
    queryKey: ["causal", resolvedRunId, selectedAssetId],
    queryFn: () => api.getCausalChain(resolvedRunId!, selectedAssetId ?? undefined),
    enabled: Boolean(resolvedRunId)
  });

  const { data: snapshot } = useQuery({
    queryKey: ["replay-snapshot", resolvedRunId, replayTick],
    queryFn: () => api.getRunSnapshot(resolvedRunId!, replayTick),
    enabled: Boolean(resolvedRunId)
  });

  return (
    <div>
      <div className="card mb-3">
        <h2>Explainability, AI Situation Analyst &amp; Provenance Audit</h2>
        <div className="row">
          <label className="row muted">
            Run:
            <select
              className="select"
              value={resolvedRunId ?? ""}
              onChange={(e) => setActiveRunId(e.target.value || null)}
            >
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.status}, seed={r.manifest.seed})
                </option>
              ))}
            </select>
          </label>
          <label className="row muted">
            Inspect Asset ID:
            <input
              className="input"
              value={selectedAssetId ?? ""}
              onChange={(e) => setSelectedAssetId(e.target.value || null)}
              style={{ width: 120 }}
            />
          </label>
        </div>
      </div>

      {/* Post-Simulation AI Situation Analyst */}
      <div className="card mb-3">
        <div className="row mb-2" style={{ justifyContent: "space-between" }}>
          <h3 style={{ display: "flex", alignItems: "center", gap: 6, margin: 0 }}>
            <Bot size={16} color="#38bdf8" /> Post-Simulation AI Situation Analyst
          </h3>
          {activeAi && (
            <span className="badge badge-recovered">
              {activeAi.severity_level} • {activeAi.analysis_mode}
            </span>
          )}
        </div>

        {aiLoading && <p className="muted">Generating grounded post-simulation AI analysis...</p>}
        {!resolvedRunId && <p className="muted">Complete a simulation run to view AI analysis.</p>}

        {activeAi && (
          <div>
            <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 6 }}>{activeAi.headline}</div>
            <p style={{ fontSize: 13, lineHeight: 1.5, marginTop: 0 }}>
              {activeAi.executive_summary}
            </p>

            {activeAi.question_answer && (
              <div
                className="card mb-3"
                style={{ background: "rgba(14, 116, 144, 0.22)", borderColor: "#38bdf8" }}
              >
                <strong>AI Answer:</strong> {activeAi.question_answer}
              </div>
            )}

            <div className="row mb-3">
              <input
                className="input"
                style={{ flex: 1, minWidth: 240 }}
                placeholder="Ask the AI Analyst about this run (e.g. Why did H-01 fail? Which backups depleted?)"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && question.trim() && askMutation.mutate(question)}
              />
              <button
                type="button"
                className="btn"
                disabled={!question.trim() || askMutation.isPending}
                onClick={() => askMutation.mutate(question)}
              >
                Ask AI
              </button>
              {[
                "Why did H-01 degrade?",
                "Which backups depleted?",
                "What should we defend first?"
              ].map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setQuestion(preset);
                    askMutation.mutate(preset);
                  }}
                >
                  {preset}
                </button>
              ))}
            </div>

            <div className="grid-2">
              <div className="card" style={{ background: "var(--panel-alt)" }}>
                <h3>Actionable Recommendations ({activeAi.recommended_solver_status})</h3>
                {activeAi.action_plan_summary.map((item, idx) => (
                  <div key={idx} className="muted" style={{ color: "#e2e8f0", marginBottom: 6 }}>
                    • {item}
                  </div>
                ))}
                {activeAi.recommended_interventions.length > 0 && (
                  <button
                    type="button"
                    className="btn mt-2"
                    style={{ background: "#059669" }}
                    onClick={() => setStagedInterventions(activeAi.recommended_interventions)}
                  >
                    <Sparkles size={13} /> Stage Recommended Interventions (
                    {activeAi.recommended_interventions.length})
                  </button>
                )}
              </div>

              <div className="card" style={{ background: "var(--panel-alt)" }}>
                <h3>Affected Critical Facilities ({activeAi.affected_critical_assets.length})</h3>
                <div style={{ maxHeight: 170, overflowY: "auto" }}>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Asset</th>
                        <th>State</th>
                        <th>Delivered</th>
                        <th>Damage</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeAi.affected_critical_assets.slice(0, 8).map((a) => (
                        <tr key={a.asset_id}>
                          <td>
                            {a.asset_id} ({a.name})
                          </td>
                          <td>{a.final_state}</td>
                          <td>{(a.final_delivered_service * 100).toFixed(0)}%</td>
                          <td>{(a.final_physical_damage * 100).toFixed(0)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="muted mt-2">
              {activeAi.disclaimer} • Cited Events: {activeAi.cited_event_ids.slice(0, 10).join(", ")}
            </div>
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Event-Grounded Causal Chain ({selectedAssetId ?? "Run"})</h3>
          {causal && causal.summary_sentences.length > 0 ? (
            <>
              <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                {causal.summary_sentences.map((s, idx) => (
                  <li key={idx} style={{ marginBottom: 4 }}>
                    {s}
                  </li>
                ))}
              </ul>
              <table className="table mt-3">
                <thead>
                  <tr>
                    <th>Event ID</th>
                    <th>Tick</th>
                    <th>Asset</th>
                    <th>Type</th>
                    <th>Parents</th>
                  </tr>
                </thead>
                <tbody>
                  {causal.chain.map(({ event }) => (
                    <tr key={event.event_id}>
                      <td>{event.event_id}</td>
                      <td>{event.tick}</td>
                      <td>{event.asset_id ?? "—"}</td>
                      <td>{event.event_type}</td>
                      <td className="muted">{event.parent_event_ids.join(", ") || "root"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : (
            <p className="muted">Run a scenario and enter an affected asset ID (e.g., H-01 or W-01).</p>
          )}
        </div>

        <div className="card">
          <h3>Run Manifest &amp; Snapshot Replay</h3>
          {currentRun ? (
            <>
              <pre
                style={{
                  background: "var(--bg)",
                  padding: 10,
                  borderRadius: 6,
                  fontSize: 11,
                  overflowX: "auto",
                  border: "1px solid var(--border-subtle)"
                }}
              >
                {JSON.stringify(currentRun.manifest, null, 2)}
              </pre>
              <div className="row mt-3">
                <label className="row muted">
                  Replay Tick ({replayTick}):
                  <input
                    type="range"
                    min={0}
                    max={Math.max(0, currentRun.manifest.horizon_ticks - 1)}
                    value={replayTick}
                    onChange={(e) => setReplayTick(Number(e.target.value))}
                  />
                </label>
              </div>
              {snapshot && (
                <div style={{ maxHeight: 240, overflowY: "auto" }} className="mt-2">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Asset</th>
                        <th>State</th>
                        <th>Delivered</th>
                        <th>Damage</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.values(snapshot.assets).map((a) => (
                        <tr key={a.asset_id}>
                          <td>{a.asset_id}</td>
                          <td>
                            <StatusBadge state={a.logical_state} />
                          </td>
                          <td>{(a.delivered_service_fraction * 100).toFixed(0)}%</td>
                          <td>{(a.physical_damage * 100).toFixed(0)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <p className="muted">No runs recorded yet.</p>
          )}
        </div>
      </div>
    </div>
  );
}
