export type AssetType =
  | "power_substation"
  | "water_pump"
  | "hospital"
  | "road_segment"
  | "telecom_tower"
  | "demand_node"
  | "coordination_node";

export type LogicalState =
  | "operational"
  | "degraded"
  | "unavailable"
  | "repairing"
  | "recovered";

export type DependencyType =
  | "electricity"
  | "water"
  | "access"
  | "communication";

export type DependencyMode = "hard" | "soft" | "alternative";

export type InterventionType =
  | "protect_asset"
  | "deploy_backup"
  | "temporary_service"
  | "repair_asset"
  | "clear_access";

export type EventType =
  | "hazard_exposure"
  | "direct_damage"
  | "service_reduction"
  | "dependency_threshold_crossed"
  | "backup_activated"
  | "backup_output_changed"
  | "backup_depleted"
  | "asset_degraded"
  | "asset_unavailable"
  | "repair_started"
  | "repair_completed"
  | "access_restored"
  | "intervention_started"
  | "intervention_completed"
  | "asset_recovered"
  | "simulation_completed";

export type RunStatus =
  | "pending"
  | "running"
  | "paused"
  | "completed"
  | "cancelled"
  | "failed";

export type SolverStatus =
  | "OPTIMAL"
  | "FEASIBLE"
  | "INFEASIBLE"
  | "MODEL_INVALID"
  | "UNKNOWN";

export interface Position {
  x: number;
  y: number;
  z: number;
}

export interface BackupResource {
  resource_type: string;
  remaining_inventory: number;
  max_output_per_tick: number;
  conversion_efficiency: number;
}

export interface AssetDTO {
  asset_id: string;
  asset_type: AssetType;
  name: string;
  position: Position;
  physical_damage: number;
  nominal_capacity: number;
  intrinsic_capacity_fraction: number;
  delivered_service_fraction: number;
  minimum_operational_service: number;
  criticality_weight: number;
  critical_service: boolean;
  vulnerability_scale: number;
  resistance_threshold: number;
  backup: BackupResource[];
  logical_state: LogicalState;
}

export interface DependencyDTO {
  dependency_id: string;
  source_asset_id: string;
  target_asset_id: string;
  dependency_type: DependencyType;
  mode: DependencyMode;
  required_fraction: number;
  minimum_fraction: number;
  latency_ticks: number;
  grace_ticks: number;
  importance: number;
  alternative_group: string | null;
}

export interface FloodSourceDTO {
  center_x: number;
  center_y: number;
  end_center_x?: number | null;
  end_center_y?: number | null;
  radius: number;
  peak_intensity: number;
  start_tick: number;
  peak_tick: number;
  end_tick: number;
}

export interface ScenarioDTO {
  scenario_id: string;
  name: string;
  hazard_type: string;
  flood_sources: FloodSourceDTO[];
  seed: number;
  horizon_ticks: number;
  tick_seconds: number;
}

export interface InterventionDTO {
  intervention_id: string;
  type: InterventionType;
  target_asset_id: string;
  start_tick: number;
  duration_ticks: number;
  resource_cost: number;
  effect: Record<string, number>;
}

export interface RunManifestDTO {
  run_id: string;
  project_id: string;
  scenario_id: string;
  seed: number;
  tick_seconds: number;
  horizon_ticks: number;
  simulator_version: string;
  model_hash: string;
  scenario_hash: string;
  interventions: InterventionDTO[];
  uncertainty_draw_set_id: string | null;
}

export interface SimulationEventDTO {
  schema_version: string;
  event_id: string;
  run_id: string;
  sequence: number;
  tick: number;
  event_type: EventType | string;
  asset_id: string | null;
  dependency_id: string | null;
  previous_state: LogicalState | string | null;
  new_state: LogicalState | string | null;
  cause_code: string;
  parent_event_ids: string[];
  evidence: Record<string, unknown>;
}

export interface AssetSnapshotDTO {
  asset_id: string;
  physical_damage: number;
  intrinsic_capacity_fraction: number;
  delivered_service_fraction: number;
  logical_state: LogicalState;
  backup_remaining: number;
  under_repair: boolean;
}

export interface SnapshotDTO {
  run_id: string;
  tick: number;
  sequence: number;
  assets: Record<string, AssetSnapshotDTO>;
}

export interface RunMetricsDTO {
  weighted_service_loss: number;
  normalized_weighted_service_loss: number;
  cascade_size: number;
  critical_service_availability_final: number;
  critical_service_availability_min: number;
  critical_service_availability_series: number[];
  recovery_time: number | null;
  recovery_time_censored: boolean;
  total_resource_cost: number;
}

export interface ResourcePoolDTO {
  repair_crews: number;
  mobile_generators: number;
  temporary_pumps: number;
  budget_units: number;
}

export interface ProjectSummaryDTO {
  project_id: string;
  name: string;
  synthetic_disclaimer: string;
  asset_count: number;
  dependency_count: number;
}

export interface GraphTopologyDTO {
  project_id: string;
  nodes: Array<{
    asset_id: string;
    asset_type: AssetType;
    name: string;
    in_degree: number;
    out_degree: number;
    betweenness_centrality: number;
  }>;
  edges: DependencyDTO[];
}

export interface RunResponseDTO {
  run_id: string;
  project_id: string;
  scenario_id: string;
  status: RunStatus;
  manifest: RunManifestDTO;
  metrics: RunMetricsDTO | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface CausalChainNodeDTO {
  event: SimulationEventDTO;
  depth: number;
}

export interface CausalChainResponseDTO {
  run_id: string;
  target_asset_id: string | null;
  target_event_id: string | null;
  chain: CausalChainNodeDTO[];
  summary_sentences: string[];
}

export interface ComparisonResponseDTO {
  comparison_id: string;
  baseline_run_id: string;
  intervention_run_id: string;
  scenario_id: string;
  seed: number;
  uncertainty_draw_set_id: string | null;
  baseline_metrics: RunMetricsDTO;
  intervention_metrics: RunMetricsDTO;
  absolute_nwsl_improvement: number;
  relative_nwsl_improvement: number | null;
  cascade_size_reduction: number;
  resource_cost_delta: number;
}

export interface OptimizationCandidateActionDTO {
  action_id: string;
  type: InterventionType;
  target_asset_id: string;
  start_tick: number;
  duration_ticks: number;
  resource_cost: number;
  repair_crews_required: number;
  mobile_generators_required: number;
  temporary_pumps_required: number;
  effect: Record<string, number>;
}

export interface OptimizationResponseDTO {
  solver_name: string;
  solver_status: SolverStatus;
  is_optimal: boolean;
  selected_actions: OptimizationCandidateActionDTO[];
  selected_interventions: InterventionDTO[];
  objective_value: number;
  baseline_nwsl: number | null;
  optimized_nwsl: number | null;
  resources_consumed: ResourcePoolDTO;
  greedy_baseline_nwsl: number | null;
  greedy_selected_action_ids: string[];
  notes: string[];
}

export interface ScenarioSearchCandidateDTO {
  rank: number;
  candidate_id: string;
  scenario: ScenarioDTO;
  manifest_hash: string;
  seed: number;
  normalized_weighted_service_loss: number;
  cascade_size: number;
  critical_service_availability_min: number;
}

export interface ScenarioSearchResponseDTO {
  search_method: string;
  search_seed: number;
  budget: number;
  candidates: ScenarioSearchCandidateDTO[];
}

export interface RunAiAnalysisResponseDTO {
  run_id: string;
  analysis_mode: string;
  severity_level: "LOW" | "MODERATE" | "HIGH" | "CRITICAL" | string;
  headline: string;
  executive_summary: string;
  affected_critical_assets: Array<{
    asset_id: string;
    name: string;
    asset_type: string;
    critical_service: boolean;
    final_state: string;
    final_delivered_service: number;
    final_physical_damage: number;
    out_degree: number;
  }>;
  root_cause_findings: Array<{
    target_asset_id: string;
    root_asset_id: string | null;
    root_tick: number;
    chain_length: number;
    event_ids: string[];
    explanation: string;
  }>;
  backup_exhaustion_events: Array<{
    asset_id: string;
    activated_tick: number | null;
    depleted_tick: number;
    duration_held_ticks: number | null;
    event_id: string;
  }>;
  recommended_interventions: InterventionDTO[];
  recommended_solver_status: SolverStatus;
  projected_nwsl_with_recommendations: number | null;
  baseline_nwsl: number;
  action_plan_summary: string[];
  question_answer: string | null;
  cited_event_ids: string[];
  disclaimer: string;
}

export interface SystemArchitectureDTO {
  simulator_version: string;
  dataset_sources: Array<{
    id: string;
    label: string;
    path: string;
    description: string;
  }>;
  hazard_prediction_model: {
    type: string;
    is_empirical_forecast: boolean;
    disclaimer: string;
    equations: Array<{
      name: string;
      formula: string;
      description: string;
    }>;
    search_and_optimization: string[];
  };
  backend_frontend_connection: {
    rest_authoritative: string;
    websocket_stream: string;
    gap_recovery: string;
    polling_fallback: string;
    identity_invariant: string;
    projects_loaded: number;
  };
}

export interface PairedMonteCarloResponseDTO {
  draw_set_id: string;
  seeds: number[];
  paired_deltas: Array<{
    seed: number;
    baseline_nwsl: number;
    intervention_nwsl: number;
    nwsl_improvement: number;
    baseline_cascade_size: number;
    intervention_cascade_size: number;
  }>;
  mean_baseline_nwsl: number;
  mean_intervention_nwsl: number;
  mean_improvement: number;
  min_improvement: number;
  max_improvement: number;
}
