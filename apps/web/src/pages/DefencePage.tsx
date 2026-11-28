import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import type { OptimizationResponseDTO, ResourcePoolDTO } from "@aftershock/contracts";
import { api } from "../api/client";
import { useUIStore } from "../state/uiStore";

export function DefencePage() {
  const navigate = useNavigate();
  const {
    activeProjectId,
    activeScenarioId,
    setStagedInterventions,
    setActiveRunId,
    setInterventionRunId
  } = useUIStore();

  const [pool, setPool] = useState<ResourcePoolDTO>({
    repair_crews: 2,
    mobile_generators: 2,
    temporary_pumps: 1,
    budget_units: 10
  });
  const [solverMode, setSolverMode] = useState<"cp_sat" | "exact">("cp_sat");
  const [result, setResult] = useState<OptimizationResponseDTO | null>(null);
  const [modeLabel, setModeLabel] = useState<"defence" | "recovery">("defence");

  const defenceMutation = useMutation({
    mutationFn: () =>
      api.optimizeDefence({
        project_id: activeProjectId,
        scenario_id: activeScenarioId,
        resource_pool: pool,
        solver_mode: solverMode
      }),
    onSuccess: (data) => {
      setModeLabel("defence");
      setResult(data);
    }
  });

  const recoveryMutation = useMutation({
    mutationFn: () =>
      api.optimizeRecovery({
        project_id: activeProjectId,
        scenario_id: activeScenarioId,
        resource_pool: pool,
        solver_mode: solverMode
      }),
    onSuccess: (data) => {
      setModeLabel("recovery");
      setResult(data);
    }
  });

  const handleApplyAndRun = async () => {
    if (!result) return;
    setStagedInterventions(result.selected_interventions);
    const created = await api.createRun({
      project_id: activeProjectId,
      scenario_id: activeScenarioId,
      interventions: result.selected_interventions,
      auto_start: true,
      step_delay_ms: 20
    });
    setActiveRunId(created.run_id);
    setInterventionRunId(created.run_id);
    navigate("/");
  };

  return (
    <div className="card">
      <h2>Defence &amp; Recovery Optimization ({activeProjectId} / {activeScenarioId})</h2>
      <p className="muted">
        Selects resource-constrained interventions from the documented catalog. Solver status
        strictly distinguishes OPTIMAL from FEASIBLE.
      </p>

      <div className="row mb-3">
        <label className="row muted">
          Budget Units:
          <input
            className="input"
            type="number"
            min={0}
            value={pool.budget_units}
            onChange={(e) => setPool({ ...pool, budget_units: Number(e.target.value) || 0 })}
            style={{ width: 80 }}
          />
        </label>
        <label className="row muted">
          Repair Crews:
          <input
            className="input"
            type="number"
            min={0}
            value={pool.repair_crews}
            onChange={(e) => setPool({ ...pool, repair_crews: Number(e.target.value) || 0 })}
            style={{ width: 80 }}
          />
        </label>
        <label className="row muted">
          Mobile Generators:
          <input
            className="input"
            type="number"
            min={0}
            value={pool.mobile_generators}
            onChange={(e) => setPool({ ...pool, mobile_generators: Number(e.target.value) || 0 })}
            style={{ width: 80 }}
          />
        </label>
        <label className="row muted">
          Temp Pumps:
          <input
            className="input"
            type="number"
            min={0}
            value={pool.temporary_pumps}
            onChange={(e) => setPool({ ...pool, temporary_pumps: Number(e.target.value) || 0 })}
            style={{ width: 80 }}
          />
        </label>
        <label className="row muted">
          Solver:
          <select
            className="select"
            value={solverMode}
            onChange={(e) => setSolverMode(e.target.value as "cp_sat" | "exact")}
          >
            <option value="cp_sat">OR-Tools CP-SAT</option>
            <option value="exact">Exact Small-Space Search</option>
          </select>
        </label>
      </div>

      <div className="row mb-3">
        <button
          type="button"
          className="btn"
          disabled={defenceMutation.isPending || recoveryMutation.isPending}
          onClick={() => defenceMutation.mutate()}
        >
          Optimize Protective Defence
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={defenceMutation.isPending || recoveryMutation.isPending}
          onClick={() => recoveryMutation.mutate()}
        >
          Optimize Recovery Schedule
        </button>
      </div>

      {result && (
        <div className="mt-3">
          <div className="grid-3 mb-3">
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">Solver &amp; Status ({modeLabel})</div>
              <div style={{ fontSize: 18, fontWeight: 700 }}>
                {result.solver_name} — {result.solver_status}
              </div>
              <div className="muted">
                {result.is_optimal
                  ? "Solver proved OPTIMAL under stated constraints."
                  : "NOT marked optimal (FEASIBLE / bounded solution)."}
              </div>
            </div>
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">Simulator-Verified NWSL</div>
              <div style={{ fontSize: 18, fontWeight: 700 }}>
                {result.optimized_nwsl !== null
                  ? `${(result.optimized_nwsl * 100).toFixed(2)}%`
                  : "—"}
              </div>
              <div className="muted">
                Baseline:{" "}
                {result.baseline_nwsl !== null ? `${(result.baseline_nwsl * 100).toFixed(2)}%` : "—"}
                {" • "}Greedy:{" "}
                {result.greedy_baseline_nwsl !== null
                  ? `${(result.greedy_baseline_nwsl * 100).toFixed(2)}%`
                  : "—"}
              </div>
            </div>
            <div className="card" style={{ background: "var(--panel-alt)" }}>
              <div className="muted">Resources Consumed</div>
              <div style={{ fontSize: 14, fontWeight: 600 }}>
                Budget: {result.resources_consumed.budget_units} / {pool.budget_units}
              </div>
              <div className="muted">
                Crews: {result.resources_consumed.repair_crews} • Gen:{" "}
                {result.resources_consumed.mobile_generators} • Pumps:{" "}
                {result.resources_consumed.temporary_pumps}
              </div>
            </div>
          </div>

          <table className="table mb-3">
            <thead>
              <tr>
                <th>Action ID</th>
                <th>Type</th>
                <th>Target Asset</th>
                <th>Schedule Window</th>
                <th>Cost</th>
                <th>Resource Units</th>
              </tr>
            </thead>
            <tbody>
              {result.selected_actions.map((a) => (
                <tr key={a.action_id}>
                  <td>{a.action_id}</td>
                  <td>{a.type}</td>
                  <td>{a.target_asset_id}</td>
                  <td>
                    tick {a.start_tick} → {a.start_tick + a.duration_ticks} ({a.duration_ticks}t)
                  </td>
                  <td>{a.resource_cost}</td>
                  <td className="muted">
                    crews={a.repair_crews_required}, gen={a.mobile_generators_required}, pumps=
                    {a.temporary_pumps_required}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="row">
            <button
              type="button"
              className="btn"
              disabled={result.selected_interventions.length === 0}
              onClick={handleApplyAndRun}
            >
              Simulate Selected Plan
            </button>
            {result.notes.map((note, idx) => (
              <span key={idx} className="muted">
                {note}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
