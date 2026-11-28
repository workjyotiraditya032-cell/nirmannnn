import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ScenarioSearchResponseDTO } from "@aftershock/contracts";
import { api } from "../api/client";
import { useUIStore } from "../state/uiStore";

export function ScenarioLabPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { activeProjectId, activeScenarioId, setActiveScenarioId, setActiveRunId, setBaselineRunId } =
    useUIStore();

  const [budget, setBudget] = useState(10);
  const [searchSeed, setSearchSeed] = useState(42);
  const [method, setMethod] = useState<"random" | "grid" | "evolutionary">("evolutionary");
  const [maxIntensity, setMaxIntensity] = useState(1.5);
  const [searchResult, setSearchResult] = useState<ScenarioSearchResponseDTO | null>(null);

  const searchMutation = useMutation({
    mutationFn: () =>
      api.runScenarioSearch({
        project_id: activeProjectId,
        base_scenario_id: activeScenarioId,
        budget,
        search_seed: searchSeed,
        method,
        max_intensity: maxIntensity
      }),
    onSuccess: (data) => setSearchResult(data)
  });

  const handleRunCandidate = async (candidateIdx: number) => {
    if (!searchResult) return;
    const cand = searchResult.candidates[candidateIdx];
    await api.createScenario(activeProjectId, cand.scenario);
    await queryClient.invalidateQueries({ queryKey: ["scenarios", activeProjectId] });
    setActiveScenarioId(cand.scenario.scenario_id);
    const run = await api.createRun({
      project_id: activeProjectId,
      scenario_id: cand.scenario.scenario_id,
      seed: cand.seed,
      auto_start: true,
      step_delay_ms: 20
    });
    setActiveRunId(run.run_id);
    setBaselineRunId(run.run_id);
    navigate("/");
  };

  return (
    <div className="card">
      <h2>Scenario Stress-Test Search Lab</h2>
      <p className="muted">
        Reproducibly discovers high-impact synthetic flood configurations inside district bounds
        using deterministic seeded search.
      </p>

      <div className="row mb-3">
        <label className="row muted">
          Method:
          <select
            className="select"
            value={method}
            onChange={(e) => setMethod(e.target.value as "random" | "grid" | "evolutionary")}
          >
            <option value="evolutionary">Evolutionary Search</option>
            <option value="random">Random Search</option>
            <option value="grid">Stratified Grid</option>
          </select>
        </label>
        <label className="row muted">
          Budget:
          <input
            className="input"
            type="number"
            min={1}
            max={50}
            value={budget}
            onChange={(e) => setBudget(Number(e.target.value) || 1)}
            style={{ width: 80 }}
          />
        </label>
        <label className="row muted">
          Search Seed:
          <input
            className="input"
            type="number"
            value={searchSeed}
            onChange={(e) => setSearchSeed(Number(e.target.value) || 0)}
            style={{ width: 90 }}
          />
        </label>
        <label className="row muted">
          Max Intensity:
          <input
            className="input"
            type="number"
            step="0.1"
            min={0.5}
            max={5.0}
            value={maxIntensity}
            onChange={(e) => setMaxIntensity(Number(e.target.value) || 1.5)}
            style={{ width: 80 }}
          />
        </label>
        <button
          type="button"
          className="btn"
          disabled={searchMutation.isPending}
          onClick={() => searchMutation.mutate()}
        >
          {searchMutation.isPending ? "Searching..." : "Discover High-Impact Scenarios"}
        </button>
      </div>

      {searchResult && (
        <table className="table">
          <thead>
            <tr>
              <th>Rank</th>
              <th>Candidate ID</th>
              <th>Source (x, y, r)</th>
              <th>Peak Intensity</th>
              <th>NWSL</th>
              <th>Cascade Size</th>
              <th>Min CSA</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {searchResult.candidates.map((c, idx) => {
              const src = c.scenario.flood_sources[0];
              return (
                <tr key={c.candidate_id}>
                  <td>#{c.rank}</td>
                  <td>{c.candidate_id}</td>
                  <td>
                    ({src.center_x.toFixed(1)}, {src.center_y.toFixed(1)}, r={src.radius.toFixed(1)})
                  </td>
                  <td>{src.peak_intensity.toFixed(2)}</td>
                  <td>{(c.normalized_weighted_service_loss * 100).toFixed(2)}%</td>
                  <td>{c.cascade_size}</td>
                  <td>{(c.critical_service_availability_min * 100).toFixed(1)}%</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => handleRunCandidate(idx)}
                    >
                      Run Candidate
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
