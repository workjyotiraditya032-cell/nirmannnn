"""API request and response Pydantic schemas."""

from __future__ import annotations

from typing import Any

from packages.domain import (
    AssetType,
    ComparisonRecord,
    Dependency,
    Intervention,
    InterventionType,
    ResourcePool,
    RunManifest,
    RunMetrics,
    RunStatus,
    Scenario,
    SimulationEvent,
    SolverStatus,
)
from pydantic import BaseModel, ConfigDict, Field


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    name: str
    synthetic_disclaimer: str = (
        "Synthetic resilience prototype data only. Not operational infrastructure."
    )
    assets: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]


class ProjectSummaryResponse(BaseModel):
    project_id: str
    name: str
    synthetic_disclaimer: str
    asset_count: int
    dependency_count: int


class GraphNodeResponse(BaseModel):
    asset_id: str
    asset_type: AssetType
    name: str
    in_degree: int
    out_degree: int
    betweenness_centrality: float


class GraphTopologyResponse(BaseModel):
    project_id: str
    nodes: list[GraphNodeResponse]
    edges: list[Dependency]


class CreateScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    scenario: Scenario


class ScenarioEnvelopeResponse(BaseModel):
    project_id: str
    scenario: Scenario


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    scenario_id: str
    seed: int | None = None
    interventions: list[Intervention] = Field(default_factory=list)
    uncertainty_draw_set_id: str | None = None
    auto_start: bool = False
    step_delay_ms: int = Field(default=0, ge=0, le=2000)


class RunResponse(BaseModel):
    run_id: str
    project_id: str
    scenario_id: str
    status: RunStatus
    manifest: RunManifest
    metrics: RunMetrics | None = None
    started_at: str | None = None
    completed_at: str | None = None


class CausalChainNodeResponse(BaseModel):
    event: SimulationEvent
    depth: int


class CausalChainResponse(BaseModel):
    run_id: str
    target_asset_id: str | None = None
    target_event_id: str | None = None
    chain: list[CausalChainNodeResponse]
    summary_sentences: list[str]


class OptimizationCandidateActionSchema(BaseModel):
    action_id: str
    type: InterventionType
    target_asset_id: str
    start_tick: int
    duration_ticks: int
    resource_cost: int
    repair_crews_required: int = 0
    mobile_generators_required: int = 0
    temporary_pumps_required: int = 0
    effect: dict[str, float] = Field(default_factory=dict)


class OptimizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    scenario_id: str
    seed: int | None = None
    resource_pool: ResourcePool = Field(
        default_factory=lambda: ResourcePool(
            repair_crews=2,
            mobile_generators=2,
            temporary_pumps=2,
            budget_units=10,
        )
    )
    solver_mode: str = Field(default="cp_sat", pattern="^(cp_sat|exact)$")
    max_time_seconds: float = Field(default=3.0, gt=0.1, le=15.0)
    custom_actions: list[OptimizationCandidateActionSchema] | None = None


class OptimizationResponse(BaseModel):
    solver_name: str
    solver_status: SolverStatus
    is_optimal: bool
    selected_actions: list[OptimizationCandidateActionSchema]
    selected_interventions: list[Intervention]
    objective_value: float
    baseline_nwsl: float | None = None
    optimized_nwsl: float | None = None
    resources_consumed: ResourcePool
    greedy_baseline_nwsl: float | None = None
    greedy_selected_action_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ScenarioSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    base_scenario_id: str
    budget: int = Field(default=12, ge=1, le=50)
    search_seed: int = 42
    method: str = Field(default="random", pattern="^(random|grid|evolutionary)$")
    max_intensity: float = Field(default=1.6, ge=0.2, le=10.0)


class ImportGeoJsonProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    name: str
    geojson: dict[str, Any]
    anchor_lon: float = -122.4194
    anchor_lat: float = 37.7749


class ScenarioSearchCandidateResponse(BaseModel):
    rank: int
    candidate_id: str
    scenario: Scenario
    manifest_hash: str
    seed: int
    normalized_weighted_service_loss: float
    cascade_size: int
    critical_service_availability_min: float


class ScenarioSearchResponse(BaseModel):
    search_method: str
    search_seed: int
    budget: int
    candidates: list[ScenarioSearchCandidateResponse]


class PairedMonteCarloRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    scenario_id: str
    interventions: list[Intervention] = Field(default_factory=list)
    seeds: list[int] = Field(default_factory=lambda: [101, 102, 103, 104, 105, 106, 107, 108])
    draw_set_id: str | None = None


class PairedMonteCarloResponse(BaseModel):
    draw_set_id: str
    seeds: list[int]
    paired_deltas: list[dict[str, Any]]
    mean_baseline_nwsl: float
    mean_intervention_nwsl: float
    mean_improvement: float
    min_improvement: float
    max_improvement: float


class CreateComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_run_id: str
    intervention_run_id: str


class ComparisonResponse(ComparisonRecord):
    pass


class RunAiAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(default=None, max_length=500)
    resource_pool: ResourcePool | None = None


class RunAiAnalysisResponse(BaseModel):
    run_id: str
    analysis_mode: str
    severity_level: str
    headline: str
    executive_summary: str
    affected_critical_assets: list[dict[str, Any]]
    root_cause_findings: list[dict[str, Any]]
    backup_exhaustion_events: list[dict[str, Any]]
    recommended_interventions: list[Intervention]
    recommended_solver_status: SolverStatus
    projected_nwsl_with_recommendations: float | None
    baseline_nwsl: float
    action_plan_summary: list[str]
    question_answer: str | None = None
    cited_event_ids: list[str]
    disclaimer: str
