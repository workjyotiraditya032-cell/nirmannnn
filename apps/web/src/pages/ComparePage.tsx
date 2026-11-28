import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import type { ComparisonResponseDTO, PairedMonteCarloResponseDTO } from "@aftershock/contracts";
import { api } from "../api/client";
import { useUIStore } from "../state/uiStore";

export function ComparePage() {
  const {
    activeProjectId,
    activeScenarioId,
    baselineRunId,
    interventionRunId,
    stagedInterventions,
    setBaselineRunId,
    setInterventionRunId
  } = useUIStore();

  const { data: runs = [] } = useQuery({
    queryKey: ["runs"],
    queryFn: api.listRuns
  });

  const completedRuns = runs.filter((r) => r.status === "completed");
  const [comparison, setComparison] = useState<ComparisonResponseDTO | null>(null);
  const [mcResult, setMcResult] = useState<PairedMonteCarloResponseDTO | null>(null);
  const [errorMsg, setErrorMsg] = useState<string>("");

  const compareMutation = useMutation({
    mutationFn: () => api.createComparison(baselineRunId!, interventionRunId!),
    onSuccess: (data) => {
      setErrorMsg("");
      setComparison(data);
    },
    onError: (err: Error) => setErrorMsg(err.message)
  });

  const mcMutation = useMutation({
    mutationFn: () =>
      api.runPairedMonteCarlo({
        project_id: activeProjectId,
        scenario_id: activeScenarioId,
        interventions: stagedInterventions,
        seeds: [101, 102, 103, 104, 105, 106, 107, 108]
      }),
    onSuccess: (data) => setMcResult(data)
  });

  const csaChartData = comparison
    ? comparison.baseline_metrics.critical_service_availability_series.map((bVal, tick) => ({
        tick,
        baseline: Number((bVal * 100).toFixed(2)),
        intervention: Number(
          ((comparison.intervention_metrics.critical_service_availability_series[tick] ?? bVal) *
            100).toFixed(2)
        )
      }))
    : [];

  return (
    <div>
      <div className="card mb-3">
        <h2>Before vs. After Protection Comparison</h2>
        <p className="muted">
          Compare a disaster with no preparation (&ldquo;Before&rdquo;) against the same disaster
          after adding emergency protections (&ldquo;After&rdquo;).
        </p>
        <div className="row">
          <label className="row muted">
            Baseline Run:
            <select
              className="select"
              value={baselineRunId ?? ""}
              onChange={(e) => setBaselineRunId(e.target.value || null)}
            >
              <option value="">Select baseline run...</option>
              {completedRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.scenario_id}, seed={r.manifest.seed}, int={r.manifest.interventions.length})
                </option>
              ))}
            </select>
          </label>
          <label className="row muted">
            Intervention Run:
            <select
              className="select"
              value={interventionRunId ?? ""}
              onChange={(e) => setInterventionRunId(e.target.value || null)}
            >
              <option value="">Select intervention run...</option>
              {completedRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.scenario_id}, seed={r.manifest.seed}, int={r.manifest.interventions.length})
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn"
            disabled={!baselineRunId || !interventionRunId || compareMutation.isPending}
            onClick={() => compareMutation.mutate()}
          >
            Compare Paired Runs
          </button>
        </div>
        {errorMsg && <div style={{ color: "#fca5a5", marginTop: 8, fontSize: 12 }}>{errorMsg}</div>}
      </div>

      {comparison && (
        <div className="card mb-3">
          <div className="grid-3 mb-3">
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">NWSL Improvement</div>
              <div style={{ fontSize: 20, fontWeight: 700 }}>
                {(comparison.absolute_nwsl_improvement * 100).toFixed(2)} pts
              </div>
              <div className="muted">
                Relative:{" "}
                {comparison.relative_nwsl_improvement !== null
                  ? `${(comparison.relative_nwsl_improvement * 100).toFixed(1)}%`
                  : "N/A (near-zero baseline)"}
              </div>
            </div>
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">Cascade Size Reduction</div>
              <div style={{ fontSize: 20, fontWeight: 700 }}>
                {comparison.cascade_size_reduction} assets
              </div>
              <div className="muted">
                Baseline {comparison.baseline_metrics.cascade_size} vs Intervention{" "}
                {comparison.intervention_metrics.cascade_size}
              </div>
            </div>
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">Resource Cost Delta</div>
              <div style={{ fontSize: 20, fontWeight: 700 }}>
                +{comparison.resource_cost_delta} units
              </div>
              <div className="muted">Seed: {comparison.seed}</div>
            </div>
          </div>

          <h3>Critical Service Availability (%) Over Simulation Ticks</h3>
          <div style={{ height: 280 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={csaChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="tick" stroke="#94a3b8" />
                <YAxis domain={[0, 100]} stroke="#94a3b8" />
                <Tooltip />
                <Legend />
                <Line type="monotone" dataKey="baseline" stroke="#ef4444" name="Baseline CSA %" />
                <Line
                  type="monotone"
                  dataKey="intervention"
                  stroke="#22c55e"
                  name="Intervention CSA %"
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="card">
        <div className="row mb-2" style={{ justifyContent: "space-between" }}>
          <div>
            <h2>Paired Monte Carlo Uncertainty Analysis</h2>
            <p className="muted">
              Evaluates identical seed draws across baseline and staged intervention strategies
              (synthetic fragility uncertainty, not empirical disaster probability).
            </p>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={mcMutation.isPending}
            onClick={() => mcMutation.mutate()}
          >
            {mcMutation.isPending ? "Running 8 Paired Seeds..." : "Run Paired Monte Carlo (8 Seeds)"}
          </button>
        </div>

        {mcResult && (
          <div>
            <div className="row mb-2 muted">
              <span>Draw Set: {mcResult.draw_set_id}</span>
              <span>Mean Baseline NWSL: {(mcResult.mean_baseline_nwsl * 100).toFixed(2)}%</span>
              <span>
                Mean Intervention NWSL: {(mcResult.mean_intervention_nwsl * 100).toFixed(2)}%
              </span>
              <span>Mean Improvement: {(mcResult.mean_improvement * 100).toFixed(2)} pts</span>
            </div>
            <div style={{ height: 250 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={mcResult.paired_deltas}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="seed" stroke="#94a3b8" />
                  <YAxis stroke="#94a3b8" />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="baseline_nwsl" fill="#ef4444" name="Baseline NWSL" />
                  <Bar dataKey="intervention_nwsl" fill="#22c55e" name="Intervention NWSL" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
