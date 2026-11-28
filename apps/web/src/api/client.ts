import type {
  AssetDTO,
  CausalChainResponseDTO,
  ComparisonResponseDTO,
  DependencyDTO,
  GraphTopologyDTO,
  InterventionDTO,
  OptimizationResponseDTO,
  PairedMonteCarloResponseDTO,
  ProjectSummaryDTO,
  ResourcePoolDTO,
  RunAiAnalysisResponseDTO,
  RunResponseDTO,
  ScenarioDTO,
  ScenarioSearchResponseDTO,
  SimulationEventDTO,
  SnapshotDTO,
  SystemArchitectureDTO
} from "@aftershock/contracts";

const API_BASE = "";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {})
    },
    ...init
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${res.status}: ${text}`);
  }
  return (await res.json()) as T;
}

export const api = {
  getHealth: () => requestJson<{ status: string; simulator_version: string }>("/health"),
  listProjects: () => requestJson<ProjectSummaryDTO[]>("/api/v1/projects"),
  getAssets: (projectId: string) =>
    requestJson<AssetDTO[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/assets`),
  getDependencies: (projectId: string) =>
    requestJson<DependencyDTO[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/dependencies`),
  getGraph: (projectId: string) =>
    requestJson<GraphTopologyDTO>(`/api/v1/projects/${encodeURIComponent(projectId)}/graph`),
  listScenarios: (projectId?: string) =>
    requestJson<Array<{ project_id: string; scenario: ScenarioDTO }>>(
      projectId ? `/api/v1/scenarios?project_id=${encodeURIComponent(projectId)}` : "/api/v1/scenarios"
    ),
  createScenario: (projectId: string, scenario: ScenarioDTO) =>
    requestJson<{ project_id: string; scenario: ScenarioDTO }>("/api/v1/scenarios", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, scenario })
    }),
  listRuns: () => requestJson<RunResponseDTO[]>("/api/v1/runs"),
  createRun: (params: {
    project_id: string;
    scenario_id: string;
    seed?: number;
    interventions?: InterventionDTO[];
    auto_start?: boolean;
    step_delay_ms?: number;
  }) =>
    requestJson<RunResponseDTO>("/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  getRun: (runId: string) => requestJson<RunResponseDTO>(`/api/v1/runs/${encodeURIComponent(runId)}`),
  startRun: (runId: string, sync = false) =>
    requestJson<RunResponseDTO>(`/api/v1/runs/${encodeURIComponent(runId)}/start?sync=${sync}`, {
      method: "POST"
    }),
  pauseRun: (runId: string) =>
    requestJson<RunResponseDTO>(`/api/v1/runs/${encodeURIComponent(runId)}/pause`, { method: "POST" }),
  resumeRun: (runId: string) =>
    requestJson<RunResponseDTO>(`/api/v1/runs/${encodeURIComponent(runId)}/resume`, { method: "POST" }),
  cancelRun: (runId: string) =>
    requestJson<RunResponseDTO>(`/api/v1/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" }),
  getRunSnapshot: (runId: string, tick?: number) =>
    requestJson<SnapshotDTO>(
      tick !== undefined
        ? `/api/v1/runs/${encodeURIComponent(runId)}/snapshot?tick=${tick}`
        : `/api/v1/runs/${encodeURIComponent(runId)}/snapshot`
    ),
  getRunEvents: (runId: string, fromSeq = 1, toSeq?: number) => {
    const qs = new URLSearchParams({ from_seq: String(fromSeq) });
    if (toSeq !== undefined) qs.set("to_seq", String(toSeq));
    return requestJson<SimulationEventDTO[]>(
      `/api/v1/runs/${encodeURIComponent(runId)}/events?${qs.toString()}`
    );
  },
  getCausalChain: (runId: string, assetId?: string, eventId?: string) => {
    const qs = new URLSearchParams();
    if (assetId) qs.set("asset_id", assetId);
    if (eventId) qs.set("event_id", eventId);
    return requestJson<CausalChainResponseDTO>(
      `/api/v1/runs/${encodeURIComponent(runId)}/causal-chain?${qs.toString()}`
    );
  },
  optimizeDefence: (params: {
    project_id: string;
    scenario_id: string;
    seed?: number;
    resource_pool: ResourcePoolDTO;
    solver_mode: "cp_sat" | "exact";
  }) =>
    requestJson<OptimizationResponseDTO>("/api/v1/optimization/defence", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  optimizeRecovery: (params: {
    project_id: string;
    scenario_id: string;
    seed?: number;
    resource_pool: ResourcePoolDTO;
    solver_mode: "cp_sat" | "exact";
  }) =>
    requestJson<OptimizationResponseDTO>("/api/v1/optimization/recovery", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  runScenarioSearch: (params: {
    project_id: string;
    base_scenario_id: string;
    budget: number;
    search_seed: number;
    method: "random" | "grid" | "evolutionary";
    max_intensity: number;
  }) =>
    requestJson<ScenarioSearchResponseDTO>("/api/v1/scenario-search", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  getSystemArchitecture: () =>
    requestJson<SystemArchitectureDTO>("/api/v1/system/architecture"),
  importGeoJsonProject: (params: {
    project_id: string;
    name: string;
    geojson: Record<string, unknown>;
    anchor_lon?: number;
    anchor_lat?: number;
  }) =>
    requestJson<ProjectSummaryDTO>("/api/v1/projects/import-geojson", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  analyzeRun: (runId: string, params?: { question?: string; resource_pool?: ResourcePoolDTO }) =>
    requestJson<RunAiAnalysisResponseDTO>(
      `/api/v1/runs/${encodeURIComponent(runId)}/ai-analysis`,
      {
        method: "POST",
        body: JSON.stringify(params ?? {})
      }
    ),
  runPairedMonteCarlo: (params: {
    project_id: string;
    scenario_id: string;
    interventions: InterventionDTO[];
    seeds: number[];
  }) =>
    requestJson<PairedMonteCarloResponseDTO>("/api/v1/monte-carlo", {
      method: "POST",
      body: JSON.stringify(params)
    }),
  createComparison: (baselineRunId: string, interventionRunId: string) =>
    requestJson<ComparisonResponseDTO>("/api/v1/comparisons", {
      method: "POST",
      body: JSON.stringify({
        baseline_run_id: baselineRunId,
        intervention_run_id: interventionRunId
      })
    }),
  resetDemo: () =>
    requestJson<{ status: string; message: string }>("/api/v1/demo/reset", {
      method: "POST"
    })
};
