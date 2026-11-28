"""FastAPI REST and WebSocket endpoints implementing Document G contract."""

from __future__ import annotations

import time
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from packages.domain import (
    SIMULATOR_VERSION,
    AftershockDomainError,
    Asset,
    Dependency,
    RunRecord,
    SolverStatus,
)
from packages.graph import build_graph, compute_node_analytics, load_district_dict
from packages.optimization import (
    CandidateAction,
    build_default_defense_catalog,
    build_default_recovery_catalog,
    exact_small_action_search,
    optimize_with_cpsat,
)
from packages.persistence import RunRepository
from packages.scenario_search import run_paired_monte_carlo, search_high_impact_scenarios
from packages.simulation import analyze_simulation_outcome, build_causal_chain, simulate
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from apps.api.aftershock_api.observability import (
    optimizer_duration_seconds,
    optimizer_runs_total,
    optimizer_timeouts_total,
    websocket_connections_total,
)
from apps.api.aftershock_api.schemas import (
    CausalChainNodeResponse,
    CausalChainResponse,
    ComparisonResponse,
    CreateComparisonRequest,
    CreateProjectRequest,
    CreateRunRequest,
    CreateScenarioRequest,
    GraphNodeResponse,
    GraphTopologyResponse,
    ImportGeoJsonProjectRequest,
    OptimizationCandidateActionSchema,
    OptimizationRequest,
    OptimizationResponse,
    PairedMonteCarloRequest,
    PairedMonteCarloResponse,
    ProjectSummaryResponse,
    RunAiAnalysisRequest,
    RunAiAnalysisResponse,
    RunResponse,
    ScenarioEnvelopeResponse,
    ScenarioSearchCandidateResponse,
    ScenarioSearchRequest,
    ScenarioSearchResponse,
)
from apps.api.aftershock_api.services import EventBus, RunService

router = APIRouter()


def get_repository(request: Request) -> RunRepository:
    return request.app.state.repository  # type: ignore[no-any-return]


def get_run_service(request: Request) -> RunService:
    return request.app.state.run_service  # type: ignore[no-any-return]


def get_event_bus(request: Request) -> EventBus:
    return request.app.state.event_bus  # type: ignore[no-any-return]


def _to_run_response(rec: RunRecord) -> RunResponse:
    return RunResponse(
        run_id=rec.run_id,
        project_id=rec.project_id,
        scenario_id=rec.scenario_id,
        status=rec.status,
        manifest=rec.manifest,
        metrics=rec.metrics,
        started_at=rec.started_at.isoformat() if rec.started_at else None,
        completed_at=rec.completed_at.isoformat() if rec.completed_at else None,
    )


@router.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "aftershock-api",
        "simulator_version": SIMULATOR_VERSION,
    }


@router.get("/ready")
async def ready(repo: RunRepository = Depends(get_repository)) -> dict[str, Any]:
    ok, detail = await repo.check_ready()
    projects = await repo.list_projects()
    if not ok:
        raise HTTPException(status_code=503, detail={"ready": False, "reason": detail})
    return {
        "ready": True,
        "detail": detail,
        "projects_loaded": len(projects),
    }


@router.get("/metrics")
async def prometheus_metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/v1/projects", response_model=list[ProjectSummaryResponse])
async def list_projects(
    repo: RunRepository = Depends(get_repository),
) -> list[ProjectSummaryResponse]:
    projects = await repo.list_projects()
    return [
        ProjectSummaryResponse(
            project_id=p.project_id,
            name=p.name,
            synthetic_disclaimer=p.synthetic_disclaimer,
            asset_count=len(p.assets),
            dependency_count=len(p.dependencies),
        )
        for p in projects
    ]


@router.post("/api/v1/projects", response_model=ProjectSummaryResponse)
async def create_project(
    payload: CreateProjectRequest,
    repo: RunRepository = Depends(get_repository),
) -> ProjectSummaryResponse:
    try:
        district = load_district_dict(payload.model_dump(mode="json"))
    except AftershockDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await repo.save_project(district)
    return ProjectSummaryResponse(
        project_id=district.project_id,
        name=district.name,
        synthetic_disclaimer=district.synthetic_disclaimer,
        asset_count=len(district.assets),
        dependency_count=len(district.dependencies),
    )


@router.get("/api/v1/projects/{project_id}/assets", response_model=list[Asset])
async def get_project_assets(
    project_id: str,
    repo: RunRepository = Depends(get_repository),
) -> list[Asset]:
    district = await repo.get_project(project_id)
    if district is None:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    return district.assets


@router.get("/api/v1/projects/{project_id}/dependencies", response_model=list[Dependency])
async def get_project_dependencies(
    project_id: str,
    repo: RunRepository = Depends(get_repository),
) -> list[Dependency]:
    district = await repo.get_project(project_id)
    if district is None:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    return district.dependencies


@router.get("/api/v1/projects/{project_id}/graph", response_model=GraphTopologyResponse)
async def get_project_graph(
    project_id: str,
    repo: RunRepository = Depends(get_repository),
) -> GraphTopologyResponse:
    district = await repo.get_project(project_id)
    if district is None:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    graph = build_graph(district.assets, district.dependencies)
    analytics = compute_node_analytics(graph)
    return GraphTopologyResponse(
        project_id=project_id,
        nodes=[GraphNodeResponse.model_validate(item) for item in analytics],
        edges=district.dependencies,
    )


@router.get("/api/v1/scenarios", response_model=list[ScenarioEnvelopeResponse])
async def list_scenarios(
    project_id: str | None = None,
    repo: RunRepository = Depends(get_repository),
) -> list[ScenarioEnvelopeResponse]:
    items = await repo.list_scenarios(project_id=project_id)
    return [ScenarioEnvelopeResponse(project_id=pid, scenario=scen) for pid, scen in items]


@router.post("/api/v1/scenarios", response_model=ScenarioEnvelopeResponse)
async def create_scenario(
    payload: CreateScenarioRequest,
    repo: RunRepository = Depends(get_repository),
) -> ScenarioEnvelopeResponse:
    district = await repo.get_project(payload.project_id)
    if district is None:
        raise HTTPException(status_code=404, detail=f"Project '{payload.project_id}' not found")
    await repo.save_scenario(payload.project_id, payload.scenario)
    return ScenarioEnvelopeResponse(project_id=payload.project_id, scenario=payload.scenario)


@router.get("/api/v1/scenarios/{scenario_id}", response_model=ScenarioEnvelopeResponse)
async def get_scenario(
    scenario_id: str,
    repo: RunRepository = Depends(get_repository),
) -> ScenarioEnvelopeResponse:
    entry = await repo.get_scenario(scenario_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")
    return ScenarioEnvelopeResponse(project_id=entry[0], scenario=entry[1])


@router.get("/api/v1/runs", response_model=list[RunResponse])
async def list_runs(repo: RunRepository = Depends(get_repository)) -> list[RunResponse]:
    runs = await repo.list_runs()
    return [_to_run_response(r) for r in runs]


@router.post("/api/v1/runs", response_model=RunResponse)
async def create_run(
    payload: CreateRunRequest,
    service: RunService = Depends(get_run_service),
) -> RunResponse:
    try:
        rec = await service.create_run(
            project_id=payload.project_id,
            scenario_id=payload.scenario_id,
            seed=payload.seed,
            interventions=payload.interventions,
            uncertainty_draw_set_id=payload.uncertainty_draw_set_id,
            step_delay_ms=payload.step_delay_ms,
        )
        if payload.auto_start:
            rec = await service.start_run(rec.run_id, await_completion=False)
    except AftershockDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _to_run_response(rec)


@router.get("/api/v1/runs/{run_id}", response_model=RunResponse)
async def get_run(
    run_id: str,
    repo: RunRepository = Depends(get_repository),
) -> RunResponse:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return _to_run_response(rec)


@router.post("/api/v1/runs/{run_id}/start", response_model=RunResponse)
async def start_run(
    run_id: str,
    sync: bool = Query(default=False),
    service: RunService = Depends(get_run_service),
) -> RunResponse:
    try:
        rec = await service.start_run(run_id, await_completion=sync)
    except AftershockDomainError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_run_response(rec)


@router.post("/api/v1/runs/{run_id}/pause", response_model=RunResponse)
async def pause_run(
    run_id: str,
    service: RunService = Depends(get_run_service),
) -> RunResponse:
    try:
        rec = await service.pause_run(run_id)
    except AftershockDomainError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_run_response(rec)


@router.post("/api/v1/runs/{run_id}/resume", response_model=RunResponse)
async def resume_run(
    run_id: str,
    service: RunService = Depends(get_run_service),
) -> RunResponse:
    try:
        rec = await service.resume_run(run_id)
    except AftershockDomainError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_run_response(rec)


@router.post("/api/v1/runs/{run_id}/cancel", response_model=RunResponse)
async def cancel_run(
    run_id: str,
    service: RunService = Depends(get_run_service),
) -> RunResponse:
    try:
        rec = await service.cancel_run(run_id)
    except AftershockDomainError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_run_response(rec)


@router.get("/api/v1/runs/{run_id}/snapshot")
async def get_run_snapshot(
    run_id: str,
    tick: int | None = Query(default=None, ge=0),
    repo: RunRepository = Depends(get_repository),
) -> dict[str, Any]:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    snap = await repo.get_snapshot(run_id, tick=tick)
    if snap is None:
        raise HTTPException(status_code=404, detail=f"Snapshot not available for run '{run_id}'")
    return snap.model_dump(mode="json")


@router.get("/api/v1/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    from_seq: int = Query(default=1, ge=1),
    to_seq: int | None = Query(default=None, ge=1),
    limit: int = Query(default=5000, ge=1, le=20000),
    repo: RunRepository = Depends(get_repository),
) -> list[dict[str, Any]]:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    events = await repo.get_events(run_id, from_sequence=from_seq, to_sequence=to_seq, limit=limit)
    return [ev.model_dump(mode="json") for ev in events]


@router.get("/api/v1/runs/{run_id}/metrics")
async def get_run_metrics(
    run_id: str,
    repo: RunRepository = Depends(get_repository),
) -> dict[str, Any]:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    if rec.metrics is None:
        raise HTTPException(status_code=409, detail=f"Metrics not yet available for run '{run_id}'")
    return rec.metrics.model_dump(mode="json")


@router.get("/api/v1/runs/{run_id}/causal-chain", response_model=CausalChainResponse)
async def get_run_causal_chain(
    run_id: str,
    asset_id: str | None = None,
    event_id: str | None = None,
    repo: RunRepository = Depends(get_repository),
) -> CausalChainResponse:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    events = await repo.get_events(run_id, from_sequence=1, limit=20000)
    chain, sentences = build_causal_chain(
        events, target_asset_id=asset_id, target_event_id=event_id
    )
    return CausalChainResponse(
        run_id=run_id,
        target_asset_id=asset_id,
        target_event_id=event_id,
        chain=[CausalChainNodeResponse(event=ev, depth=depth) for ev, depth in chain],
        summary_sentences=sentences,
    )


@router.post("/api/v1/runs/{run_id}/ai-analysis", response_model=RunAiAnalysisResponse)
async def analyze_run_situation(
    run_id: str,
    payload: RunAiAnalysisRequest | None = None,
    repo: RunRepository = Depends(get_repository),
) -> RunAiAnalysisResponse:
    rec = await repo.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    if rec.metrics is None:
        raise HTTPException(
            status_code=409,
            detail=f"Run '{run_id}' must complete before post-simulation AI analysis.",
        )

    district = await repo.get_project(rec.project_id)
    scen_entry = await repo.get_scenario(rec.scenario_id)
    if district is None or scen_entry is None:
        raise HTTPException(status_code=404, detail="Project or scenario not found")
    _pid, scenario = scen_entry

    events = await repo.get_events(run_id, from_sequence=1, limit=20000)
    snap = await repo.get_snapshot(run_id)
    final_states = (
        {aid: st.model_dump(mode="json") for aid, st in snap.assets.items()} if snap else {}
    )
    req = payload or RunAiAnalysisRequest()
    out = analyze_simulation_outcome(
        run_id=run_id,
        model=district,
        scenario=scenario,
        events=events,
        metrics=rec.metrics,
        final_asset_states=final_states,
        resource_pool=req.resource_pool,
        question=req.question,
    )
    return RunAiAnalysisResponse(
        run_id=out.run_id,
        analysis_mode=out.analysis_mode,
        severity_level=out.severity_level,
        headline=out.headline,
        executive_summary=out.executive_summary,
        affected_critical_assets=out.affected_critical_assets,
        root_cause_findings=out.root_cause_findings,
        backup_exhaustion_events=out.backup_exhaustion_events,
        recommended_interventions=out.recommended_interventions,
        recommended_solver_status=out.recommended_solver_status,
        projected_nwsl_with_recommendations=out.projected_nwsl_with_recommendations,
        baseline_nwsl=out.baseline_nwsl,
        action_plan_summary=out.action_plan_summary,
        question_answer=out.question_answer,
        cited_event_ids=out.cited_event_ids,
        disclaimer=out.disclaimer,
    )


@router.post("/api/v1/optimization/defence", response_model=OptimizationResponse)
async def optimize_defence(
    payload: OptimizationRequest,
    repo: RunRepository = Depends(get_repository),
) -> OptimizationResponse:
    district = await repo.get_project(payload.project_id)
    scen_entry = await repo.get_scenario(payload.scenario_id)
    if district is None or scen_entry is None:
        raise HTTPException(status_code=404, detail="Project or scenario not found")
    _pid, scenario = scen_entry
    seed = scenario.seed if payload.seed is None else payload.seed

    if payload.custom_actions is not None:
        actions = [CandidateAction(**item.model_dump()) for item in payload.custom_actions]
    else:
        actions = build_default_defense_catalog(district, scenario)

    optimizer_runs_total.inc()
    t0 = time.perf_counter()
    if payload.solver_mode == "exact":
        out = exact_small_action_search(
            actions=actions,
            pool=payload.resource_pool,
            model=district,
            scenario=scenario,
            seed=seed,
        )
    else:
        out = optimize_with_cpsat(
            actions=actions,
            pool=payload.resource_pool,
            model=district,
            scenario=scenario,
            seed=seed,
            max_time_seconds=payload.max_time_seconds,
        )
    optimizer_duration_seconds.observe(time.perf_counter() - t0)
    if out.solver_status != SolverStatus.OPTIMAL:
        optimizer_timeouts_total.inc()

    return OptimizationResponse(
        solver_name=out.solver_name,
        solver_status=out.solver_status,
        is_optimal=out.is_optimal,
        selected_actions=[
            OptimizationCandidateActionSchema(
                action_id=a.action_id,
                type=a.type,
                target_asset_id=a.target_asset_id,
                start_tick=a.start_tick,
                duration_ticks=a.duration_ticks,
                resource_cost=a.resource_cost,
                repair_crews_required=a.repair_crews_required,
                mobile_generators_required=a.mobile_generators_required,
                temporary_pumps_required=a.temporary_pumps_required,
                effect=a.effect,
            )
            for a in out.selected_actions
        ],
        selected_interventions=out.selected_interventions,
        objective_value=out.objective_value,
        baseline_nwsl=out.baseline_nwsl,
        optimized_nwsl=out.optimized_nwsl,
        resources_consumed=out.resources_consumed,
        greedy_baseline_nwsl=out.greedy_baseline_nwsl,
        greedy_selected_action_ids=out.greedy_selected_action_ids,
        notes=out.notes,
    )


@router.post("/api/v1/optimization/recovery", response_model=OptimizationResponse)
async def optimize_recovery(
    payload: OptimizationRequest,
    repo: RunRepository = Depends(get_repository),
) -> OptimizationResponse:
    district = await repo.get_project(payload.project_id)
    scen_entry = await repo.get_scenario(payload.scenario_id)
    if district is None or scen_entry is None:
        raise HTTPException(status_code=404, detail="Project or scenario not found")
    _pid, scenario = scen_entry
    seed = scenario.seed if payload.seed is None else payload.seed

    baseline_res = simulate(model=district, scenario=scenario, interventions=[], seed=seed)
    if payload.custom_actions is not None:
        actions = [CandidateAction(**item.model_dump()) for item in payload.custom_actions]
    else:
        actions = build_default_recovery_catalog(district, scenario, baseline_res)

    optimizer_runs_total.inc()
    t0 = time.perf_counter()
    if payload.solver_mode == "exact":
        out = exact_small_action_search(
            actions=actions,
            pool=payload.resource_pool,
            model=district,
            scenario=scenario,
            seed=seed,
        )
    else:
        out = optimize_with_cpsat(
            actions=actions,
            pool=payload.resource_pool,
            model=district,
            scenario=scenario,
            seed=seed,
            max_time_seconds=payload.max_time_seconds,
        )
    optimizer_duration_seconds.observe(time.perf_counter() - t0)
    if out.solver_status != SolverStatus.OPTIMAL:
        optimizer_timeouts_total.inc()

    return OptimizationResponse(
        solver_name=out.solver_name,
        solver_status=out.solver_status,
        is_optimal=out.is_optimal,
        selected_actions=[
            OptimizationCandidateActionSchema(
                action_id=a.action_id,
                type=a.type,
                target_asset_id=a.target_asset_id,
                start_tick=a.start_tick,
                duration_ticks=a.duration_ticks,
                resource_cost=a.resource_cost,
                repair_crews_required=a.repair_crews_required,
                mobile_generators_required=a.mobile_generators_required,
                temporary_pumps_required=a.temporary_pumps_required,
                effect=a.effect,
            )
            for a in out.selected_actions
        ],
        selected_interventions=out.selected_interventions,
        objective_value=out.objective_value,
        baseline_nwsl=out.baseline_nwsl,
        optimized_nwsl=out.optimized_nwsl,
        resources_consumed=out.resources_consumed,
        greedy_baseline_nwsl=out.greedy_baseline_nwsl,
        greedy_selected_action_ids=out.greedy_selected_action_ids,
        notes=out.notes,
    )


@router.post("/api/v1/scenario-search", response_model=ScenarioSearchResponse)
async def scenario_search(
    payload: ScenarioSearchRequest,
    repo: RunRepository = Depends(get_repository),
) -> ScenarioSearchResponse:
    district = await repo.get_project(payload.project_id)
    scen_entry = await repo.get_scenario(payload.base_scenario_id)
    if district is None or scen_entry is None:
        raise HTTPException(status_code=404, detail="Project or base scenario not found")
    _pid, base_scenario = scen_entry
    candidates = search_high_impact_scenarios(
        model=district,
        base_scenario=base_scenario,
        budget=payload.budget,
        search_seed=payload.search_seed,
        method=payload.method,
        max_intensity=payload.max_intensity,
    )
    return ScenarioSearchResponse(
        search_method=payload.method,
        search_seed=payload.search_seed,
        budget=payload.budget,
        candidates=[
            ScenarioSearchCandidateResponse(
                rank=c.rank,
                candidate_id=c.candidate_id,
                scenario=c.scenario,
                manifest_hash=c.manifest_hash,
                seed=c.seed,
                normalized_weighted_service_loss=c.normalized_weighted_service_loss,
                cascade_size=c.cascade_size,
                critical_service_availability_min=c.critical_service_availability_min,
            )
            for c in candidates
        ],
    )


@router.post("/api/v1/monte-carlo", response_model=PairedMonteCarloResponse)
async def paired_monte_carlo(
    payload: PairedMonteCarloRequest,
    repo: RunRepository = Depends(get_repository),
) -> PairedMonteCarloResponse:
    district = await repo.get_project(payload.project_id)
    scen_entry = await repo.get_scenario(payload.scenario_id)
    if district is None or scen_entry is None:
        raise HTTPException(status_code=404, detail="Project or scenario not found")
    _pid, scenario = scen_entry
    out = run_paired_monte_carlo(
        model=district,
        scenario=scenario,
        interventions=payload.interventions,
        seeds=payload.seeds,
        draw_set_id=payload.draw_set_id,
    )
    return PairedMonteCarloResponse(
        draw_set_id=out.draw_set_id,
        seeds=out.seeds,
        paired_deltas=[
            {
                "seed": d.seed,
                "baseline_nwsl": d.baseline_nwsl,
                "intervention_nwsl": d.intervention_nwsl,
                "nwsl_improvement": d.nwsl_improvement,
                "baseline_cascade_size": d.baseline_cascade_size,
                "intervention_cascade_size": d.intervention_cascade_size,
            }
            for d in out.paired_deltas
        ],
        mean_baseline_nwsl=out.mean_baseline_nwsl,
        mean_intervention_nwsl=out.mean_intervention_nwsl,
        mean_improvement=out.mean_improvement,
        min_improvement=out.min_improvement,
        max_improvement=out.max_improvement,
    )


@router.post("/api/v1/comparisons", response_model=ComparisonResponse)
async def create_comparison(
    payload: CreateComparisonRequest,
    service: RunService = Depends(get_run_service),
) -> ComparisonResponse:
    try:
        record = await service.create_comparison(
            baseline_run_id=payload.baseline_run_id,
            intervention_run_id=payload.intervention_run_id,
        )
    except AftershockDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ComparisonResponse.model_validate(record.model_dump())


@router.get("/api/v1/comparisons/{comparison_id}", response_model=ComparisonResponse)
async def get_comparison(
    comparison_id: str,
    repo: RunRepository = Depends(get_repository),
) -> ComparisonResponse:
    rec = await repo.get_comparison(comparison_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Comparison '{comparison_id}' not found")
    return ComparisonResponse.model_validate(rec.model_dump())


@router.post("/api/v1/demo/reset")
async def reset_demo(service: RunService = Depends(get_run_service)) -> dict[str, str]:
    await service.reset_demo_state()
    return {"status": "reset", "message": "Demo fixtures deterministically restored."}


@router.get("/api/v1/system/architecture")
async def get_system_architecture(
    repo: RunRepository = Depends(get_repository),
) -> dict[str, Any]:
    projects = await repo.list_projects()
    return {
        "simulator_version": SIMULATOR_VERSION,
        "dataset_sources": [
            {
                "id": "synthetic_fixtures",
                "label": "Bundled Synthetic District Fixtures (Active MVP)",
                "path": "fixtures/district_v1 & fixtures/district_mini_v1",
                "description": (
                    "Deterministic 35-asset and 3-asset synthetic urban districts with "
                    "explicit electricity, water, access, and communication dependencies."
                ),
            },
            {
                "id": "geojson_importer",
                "label": "GeoJSON FeatureCollection Importer (Active)",
                "path": "POST /api/v1/projects/import-geojson",
                "description": (
                    "Imports OpenStreetMap/QGIS/FEMA-exported Point & LineString GeoJSON "
                    "features into local Cartesian meters around a configurable anchor."
                ),
            },
            {
                "id": "external_gis_roadmap",
                "label": "Production GIS Sources (Integration Pattern)",
                "path": "OpenStreetMap Overpass / FEMA RAPT / Hazus / USGS DEM",
                "description": (
                    "External infrastructure topologies and hazard layers can be mapped into "
                    "Asset & Dependency JSON Schema 2020-12 contracts without altering core engine."
                ),
            },
        ],
        "hazard_prediction_model": {
            "type": "deterministic_discrete_time_synthetic_cascade",
            "is_empirical_forecast": False,
            "disclaimer": "Synthetic hazard intensity — not flood depth.",
            "equations": [
                {
                    "name": "Spatial-Temporal Radial Flood Intensity",
                    "formula": (
                        "hazard_i(t) = sum_s [ peak_intensity_s * max(0, 1 - dist_i_s / radius_s) "
                        "* temporal_factor_s(t) ]"
                    ),
                    "description": (
                        "Piecewise linear rise from start_tick to peak_tick and fall to end_tick; "
                        "decays linearly with planar distance from epicenter."
                    ),
                },
                {
                    "name": "Seeded Monotone Fragility Mapping",
                    "formula": (
                        "damage_i(t) = clamp(vulnerability_scale_i * max(0, hazard_i(t) * "
                        "(1 + draw_seed_i) - (resistance_i + protect_boost_i)), 0, 1)"
                    ),
                    "description": (
                        "Uses numpy.random.default_rng(seed) in sorted asset_id order so "
                        "paired baseline/intervention runs share identical uncertainty draws."
                    ),
                },
                {
                    "name": "15-Step Prior-State Cascade & Unmet-Demand Backup",
                    "formula": (
                        "delivered_i(t) = min(1 - damage_i(t), normal_supply_i(t-lag) + "
                        "backup_output_i(t))"
                    ),
                    "description": (
                        "Evaluates hard/soft/alternative dependencies from t-1 committed states "
                        "and depletes finite backup inventory tick-by-tick."
                    ),
                },
            ],
            "search_and_optimization": [
                "Scenario Search (Random, Stratified Grid, Evolutionary) maximizes NWSL "
                "within bounds.",
                "Defence & Recovery Optimizers (OR-Tools CP-SAT & Exact Search) enforce "
                "ResourcePool limits.",
            ],
        },
        "backend_frontend_connection": {
            "rest_authoritative": "/api/v1/* (FastAPI + Pydantic + JSON Schema 2020-12)",
            "websocket_stream": "WS /api/v1/ws/runs/{run_id}",
            "gap_recovery": "GET /api/v1/runs/{run_id}/events?from_seq=...&to_seq=...",
            "polling_fallback": (
                "REST snapshot & event polling activates automatically if WS fails."
            ),
            "identity_invariant": (
                "DB asset_id == MultiDiGraph node == Simulator key == Cesium Entity id"
            ),
            "projects_loaded": len(projects),
        },
    }


@router.post("/api/v1/projects/import-geojson", response_model=ProjectSummaryResponse)
async def import_geojson_project(
    payload: ImportGeoJsonProjectRequest,
    repo: RunRepository = Depends(get_repository),
) -> ProjectSummaryResponse:
    import math

    features = payload.geojson.get("features")
    if not isinstance(features, list) or not features:
        raise HTTPException(
            status_code=422,
            detail="GeoJSON must be a FeatureCollection with a non-empty 'features' list.",
        )

    meters_per_deg_lat = 111320.0
    meters_per_deg_lon = 111320.0 * math.cos(math.radians(payload.anchor_lat))

    raw_assets: list[dict[str, Any]] = []
    raw_deps: list[dict[str, Any]] = []

    for idx, feat in enumerate(features, start=1):
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates")

        if gtype == "Point" and isinstance(coords, list) and len(coords) >= 2:
            lon, lat = float(coords[0]), float(coords[1])
            # Scale down to compact district meters if coordinates look like lon/lat
            dx = (lon - payload.anchor_lon) * meters_per_deg_lon
            dy = (lat - payload.anchor_lat) * meters_per_deg_lat
            if abs(dx) > 950 or abs(dy) > 950:
                dx = max(-950.0, min(950.0, dx * 0.05))
                dy = max(-950.0, min(950.0, dy * 0.05))
            asset_id = str(props.get("asset_id") or f"IMP-{idx:03d}")
            raw_assets.append(
                {
                    "asset_id": asset_id,
                    "asset_type": str(props.get("asset_type", "demand_node")),
                    "name": str(props.get("name", asset_id)),
                    "position": {"x": round(dx, 3), "y": round(dy, 3), "z": 0.0},
                    "criticality_weight": float(props.get("criticality_weight", 2.0)),
                    "critical_service": bool(props.get("critical_service", False)),
                    "minimum_operational_service": float(
                        props.get("minimum_operational_service", 0.6)
                    ),
                    "vulnerability_scale": float(props.get("vulnerability_scale", 0.85)),
                    "resistance_threshold": float(props.get("resistance_threshold", 0.2)),
                }
            )
        elif (
            gtype == "LineString" and props.get("source_asset_id") and props.get("target_asset_id")
        ):
            dep_id = str(props.get("dependency_id") or f"DEP-IMP-{idx:03d}")
            raw_deps.append(
                {
                    "dependency_id": dep_id,
                    "source_asset_id": str(props["source_asset_id"]),
                    "target_asset_id": str(props["target_asset_id"]),
                    "dependency_type": str(props.get("dependency_type", "electricity")),
                    "mode": str(props.get("mode", "hard")),
                    "required_fraction": float(props.get("required_fraction", 0.8)),
                    "minimum_fraction": float(props.get("minimum_fraction", 0.5)),
                    "latency_ticks": int(props.get("latency_ticks", 1)),
                    "grace_ticks": int(props.get("grace_ticks", 0)),
                    "importance": float(props.get("importance", 1.0)),
                }
            )

    if not raw_assets:
        raise HTTPException(
            status_code=422,
            detail="No valid Point asset features found in GeoJSON FeatureCollection.",
        )

    try:
        district = load_district_dict(
            {
                "project_id": payload.project_id,
                "name": payload.name,
                "synthetic_disclaimer": (
                    "Imported GeoJSON topology evaluated with synthetic AFTERSHOCK "
                    "hazard/fragility model."
                ),
                "assets": raw_assets,
                "dependencies": raw_deps,
            }
        )
    except AftershockDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await repo.save_project(district)
    return ProjectSummaryResponse(
        project_id=district.project_id,
        name=district.name,
        synthetic_disclaimer=district.synthetic_disclaimer,
        asset_count=len(district.assets),
        dependency_count=len(district.dependencies),
    )


@router.websocket("/api/v1/ws/runs/{run_id}")
async def run_stream(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()
    websocket_connections_total.inc()
    bus: EventBus = websocket.app.state.event_bus
    repo: RunRepository = websocket.app.state.repository

    try:
        subscription = await bus.subscribe(run_id)
    except RuntimeError as exc:
        await websocket.close(code=1008, reason=str(exc))
        return

    try:
        # Flush already-persisted events first so newly connected clients catch up cleanly
        existing = await repo.get_events(run_id, from_sequence=1, limit=20000)
        last_sent_seq = 0
        for ev in existing:
            await websocket.send_json(ev.model_dump(mode="json"))
            last_sent_seq = ev.sequence

        run_rec = await repo.get_run(run_id)
        if run_rec and run_rec.status.value in ("completed", "cancelled", "failed"):
            return

        async for event in subscription:
            if event.sequence <= last_sent_seq:
                continue
            await websocket.send_json(event.model_dump(mode="json"))
            last_sent_seq = event.sequence
    except WebSocketDisconnect:
        pass
    finally:
        await subscription.close()
