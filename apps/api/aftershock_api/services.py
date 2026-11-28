"""Application services: EventBus, RunService, and ComparisonService."""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from packages.domain import (
    SIMULATOR_VERSION,
    ComparisonRecord,
    Intervention,
    InvalidModelError,
    InvalidScenarioError,
    RunManifest,
    RunRecord,
    RunStatus,
    SimulationEvent,
    canonical_hash,
)
from packages.graph import load_fixture_dir, load_scenario_dict
from packages.metrics import compute_relative_improvement, compute_run_metrics
from packages.persistence import MemoryRunRepository, RunRepository
from packages.simulation import DeterministicSimulator

from apps.api.aftershock_api.observability import (
    active_runs_gauge,
    events_emitted_total,
    log_structured,
    queued_runs_gauge,
    run_duration_seconds,
    runs_completed_total,
    runs_failed_total,
    runs_started_total,
    simulation_tick_duration_seconds,
    tracer,
    websocket_connections_gauge,
)

MAX_WS_SUBSCRIBERS_PER_RUN = 50


class EventSubscription:
    """Async iterator for WebSocket event streaming."""

    def __init__(self, bus: EventBus, run_id: str) -> None:
        self._bus = bus
        self._run_id = run_id
        self.queue: asyncio.Queue[SimulationEvent | None] = asyncio.Queue(maxsize=2000)

    async def close(self) -> None:
        await self._bus.unsubscribe(self._run_id, self)

    def __aiter__(self) -> EventSubscription:
        return self

    async def __anext__(self) -> SimulationEvent:
        item = await self.queue.get()
        if item is None:
            raise StopAsyncIteration
        return item


class EventBus:
    """In-process async pub/sub bus keyed by run_id."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[EventSubscription]] = defaultdict(set)

    async def subscribe(self, run_id: str) -> EventSubscription:
        if len(self._subscribers[run_id]) >= MAX_WS_SUBSCRIBERS_PER_RUN:
            raise RuntimeError("Maximum WebSocket subscribers exceeded for run")
        sub = EventSubscription(self, run_id)
        self._subscribers[run_id].add(sub)
        websocket_connections_gauge.inc()
        return sub

    async def unsubscribe(self, run_id: str, sub: EventSubscription) -> None:
        subs = self._subscribers.get(run_id)
        if subs and sub in subs:
            subs.remove(sub)
            websocket_connections_gauge.dec()
            if not subs:
                self._subscribers.pop(run_id, None)

    async def publish(self, run_id: str, event: SimulationEvent) -> None:
        for sub in list(self._subscribers.get(run_id, set())):
            if sub.queue.full():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            await sub.queue.put(event)

    async def finish(self, run_id: str) -> None:
        for sub in list(self._subscribers.get(run_id, set())):
            await sub.queue.put(None)


@dataclass
class _RunControl:
    pause_event: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    task: asyncio.Task[None] | None = None
    step_delay_ms: int = 0

    def __post_init__(self) -> None:
        self.pause_event.set()


class RunService:
    """Orchestrates simulation lifecycle, persistence, event streaming, and comparisons."""

    def __init__(self, repository: RunRepository, event_bus: EventBus) -> None:
        self.repository = repository
        self.event_bus = event_bus
        self._controls: dict[str, _RunControl] = {}

    async def load_default_fixtures(self, root_dir: Path | None = None) -> None:
        base = root_dir or Path(__file__).resolve().parents[3]
        for folder in ("district_v1", "district_mini_v1"):
            fixture_path = base / "fixtures" / folder
            if fixture_path.exists():
                district, scenario, _interventions = load_fixture_dir(fixture_path)
                await self.repository.save_project(district)
                await self.repository.save_scenario(district.project_id, scenario)
                extra_scenarios = fixture_path / "scenarios.json"
                if extra_scenarios.exists():
                    items = json.loads(extra_scenarios.read_text(encoding="utf-8"))
                    for item in items:
                        scen = load_scenario_dict(item)
                        await self.repository.save_scenario(district.project_id, scen)

    async def reset_demo_state(self, root_dir: Path | None = None) -> None:
        for _run_id, ctrl in list(self._controls.items()):
            ctrl.cancelled = True
            ctrl.pause_event.set()
            if ctrl.task and not ctrl.task.done():
                ctrl.task.cancel()
        self._controls.clear()
        if isinstance(self.repository, MemoryRunRepository):
            self.repository.projects.clear()
            self.repository.scenarios.clear()
            self.repository.runs.clear()
            self.repository.events.clear()
            self.repository.snapshots.clear()
            self.repository.comparisons.clear()
        await self.load_default_fixtures(root_dir=root_dir)

    async def create_run(
        self,
        project_id: str,
        scenario_id: str,
        seed: int | None = None,
        interventions: list[Intervention] | None = None,
        uncertainty_draw_set_id: str | None = None,
        step_delay_ms: int = 0,
    ) -> RunRecord:
        with tracer.start_as_current_span("RunService.create"):
            district = await self.repository.get_project(project_id)
            if district is None:
                raise InvalidModelError(f"Unknown project_id '{project_id}'")
            scen_entry = await self.repository.get_scenario(scenario_id)
            if scen_entry is None:
                raise InvalidScenarioError(f"Unknown scenario_id '{scenario_id}'")
            scen_project_id, scenario = scen_entry
            if scen_project_id != project_id:
                raise InvalidScenarioError(
                    f"Scenario '{scenario_id}' belongs to '{scen_project_id}', not '{project_id}'"
                )

            resolved_seed = scenario.seed if seed is None else seed
            run_id = f"RUN-{uuid4().hex[:10].upper()}"
            known_assets = {a.asset_id for a in district.assets}
            cleaned_interventions = interventions or []
            for item in cleaned_interventions:
                if item.target_asset_id not in known_assets:
                    raise InvalidModelError(
                        f"Intervention {item.intervention_id} targets unknown asset "
                        f"{item.target_asset_id}"
                    )

            manifest = RunManifest(
                run_id=run_id,
                project_id=project_id,
                scenario_id=scenario_id,
                seed=resolved_seed,
                tick_seconds=scenario.tick_seconds,
                horizon_ticks=scenario.horizon_ticks,
                simulator_version=SIMULATOR_VERSION,
                model_hash=canonical_hash(district),
                scenario_hash=canonical_hash(scenario),
                interventions=cleaned_interventions,
                uncertainty_draw_set_id=uncertainty_draw_set_id or f"DRAWSET-{resolved_seed}",
            )
            record = await self.repository.create_run(
                run_id=run_id,
                project_id=project_id,
                scenario_id=scenario_id,
                manifest=manifest,
            )
            self._controls[run_id] = _RunControl(step_delay_ms=step_delay_ms)
            queued_runs_gauge.inc()
            log_structured(
                "INFO",
                "run_created",
                run_id=run_id,
                project_id=project_id,
                scenario_id=scenario_id,
                seed=resolved_seed,
            )
            return record

    async def start_run(self, run_id: str, await_completion: bool = False) -> RunRecord:
        record = await self.repository.get_run(run_id)
        if record is None:
            raise InvalidModelError(f"Unknown run_id '{run_id}'")
        if record.status == RunStatus.RUNNING:
            return record
        if record.status == RunStatus.COMPLETED:
            return record

        ctrl = self._controls.setdefault(run_id, _RunControl())
        ctrl.cancelled = False
        ctrl.pause_event.set()

        if await_completion:
            await self._execute(run_id, ctrl)
        else:
            ctrl.task = asyncio.create_task(self._execute(run_id, ctrl))
        updated = await self.repository.get_run(run_id)
        assert updated is not None
        return updated

    async def pause_run(self, run_id: str) -> RunRecord:
        record = await self.repository.get_run(run_id)
        if record is None:
            raise InvalidModelError(f"Unknown run_id '{run_id}'")
        ctrl = self._controls.get(run_id)
        if ctrl and record.status == RunStatus.RUNNING:
            ctrl.pause_event.clear()
            await self.repository.update_run_status(run_id, RunStatus.PAUSED)
        updated = await self.repository.get_run(run_id)
        assert updated is not None
        return updated

    async def resume_run(self, run_id: str) -> RunRecord:
        record = await self.repository.get_run(run_id)
        if record is None:
            raise InvalidModelError(f"Unknown run_id '{run_id}'")
        ctrl = self._controls.get(run_id)
        if ctrl and record.status == RunStatus.PAUSED:
            await self.repository.update_run_status(run_id, RunStatus.RUNNING)
            ctrl.pause_event.set()
        updated = await self.repository.get_run(run_id)
        assert updated is not None
        return updated

    async def cancel_run(self, run_id: str) -> RunRecord:
        record = await self.repository.get_run(run_id)
        if record is None:
            raise InvalidModelError(f"Unknown run_id '{run_id}'")
        ctrl = self._controls.get(run_id)
        if ctrl:
            ctrl.cancelled = True
            ctrl.pause_event.set()
        if record.status in (RunStatus.PENDING, RunStatus.RUNNING, RunStatus.PAUSED):
            await self.repository.update_run_status(run_id, RunStatus.CANCELLED)
            await self.event_bus.finish(run_id)
        updated = await self.repository.get_run(run_id)
        assert updated is not None
        return updated

    async def _execute(self, run_id: str, ctrl: _RunControl) -> None:
        run_t0 = time.perf_counter()
        queued_runs_gauge.dec()
        active_runs_gauge.inc()
        runs_started_total.inc()
        try:
            record = await self.repository.get_run(run_id)
            if record is None:
                return
            district = await self.repository.get_project(record.project_id)
            scen_entry = await self.repository.get_scenario(record.scenario_id)
            if district is None or scen_entry is None:
                await self.repository.update_run_status(run_id, RunStatus.FAILED)
                runs_failed_total.inc()
                return
            _pid, scenario = scen_entry

            await self.repository.update_run_status(run_id, RunStatus.RUNNING)

            sim = DeterministicSimulator(
                model=district,
                scenario=scenario,
                interventions=record.manifest.interventions,
                seed=record.manifest.seed,
                run_id=run_id,
                snapshot_interval=1,
                uncertainty_draw_set_id=record.manifest.uncertainty_draw_set_id,
            )

            for tick in range(scenario.horizon_ticks):
                await ctrl.pause_event.wait()
                if ctrl.cancelled:
                    await self.repository.update_run_status(run_id, RunStatus.CANCELLED)
                    await self.event_bus.finish(run_id)
                    return

                tick_t0 = time.perf_counter()
                tick_events = sim.step(tick)
                tick_elapsed = time.perf_counter() - tick_t0
                simulation_tick_duration_seconds.observe(tick_elapsed)

                if tick_events:
                    await self.repository.append_events(run_id, tick_events)
                    events_emitted_total.inc(len(tick_events))
                    for ev in tick_events:
                        await self.event_bus.publish(run_id, ev)

                if sim.snapshots and sim.snapshots[-1].tick == tick:
                    await self.repository.save_snapshot(run_id, sim.snapshots[-1])

                log_structured(
                    "INFO",
                    "simulation_tick_completed",
                    run_id=run_id,
                    tick=tick,
                    events_emitted=len(tick_events),
                    duration_ms=round(tick_elapsed * 1000.0, 3),
                )

                if ctrl.step_delay_ms > 0:
                    await asyncio.sleep(ctrl.step_delay_ms / 1000.0)
                else:
                    await asyncio.sleep(0)

            metrics = compute_run_metrics(
                assets=sim.assets_sorted,
                scenario=scenario,
                tick_delivered_history=sim.service_history,
                directly_damaged_assets=sim.directly_damaged_assets,
                degraded_assets=sim.degraded_assets,
                interventions=sim.interventions,
            )
            final_ev = sim._emit(
                tick=max(0, scenario.horizon_ticks - 1),
                event_type="simulation_completed",
                cause_code="horizon_reached",
                evidence={
                    "normalized_weighted_service_loss": metrics.normalized_weighted_service_loss,
                    "cascade_size": metrics.cascade_size,
                    "recovery_time": metrics.recovery_time,
                    "recovery_time_censored": metrics.recovery_time_censored,
                },
            )
            await self.repository.append_events(run_id, [final_ev])
            events_emitted_total.inc(1)
            await self.event_bus.publish(run_id, final_ev)

            final_snap = sim._capture_snapshot(max(0, scenario.horizon_ticks - 1))
            await self.repository.save_snapshot(run_id, final_snap)
            await self.repository.complete_run(run_id, metrics, RunStatus.COMPLETED)
            await self.event_bus.finish(run_id)
            runs_completed_total.inc()
            run_duration_seconds.observe(time.perf_counter() - run_t0)
        except Exception as exc:
            log_structured("ERROR", "run_execution_failed", run_id=run_id, error=str(exc))
            await self.repository.update_run_status(run_id, RunStatus.FAILED)
            await self.event_bus.finish(run_id)
            runs_failed_total.inc()
        finally:
            active_runs_gauge.dec()

    async def create_comparison(
        self,
        baseline_run_id: str,
        intervention_run_id: str,
    ) -> ComparisonRecord:
        baseline = await self.repository.get_run(baseline_run_id)
        intervention = await self.repository.get_run(intervention_run_id)
        if baseline is None:
            raise InvalidModelError(f"Unknown baseline_run_id '{baseline_run_id}'")
        if intervention is None:
            raise InvalidModelError(f"Unknown intervention_run_id '{intervention_run_id}'")
        if baseline.status != RunStatus.COMPLETED or baseline.metrics is None:
            raise InvalidModelError("Baseline run must be completed before comparison")
        if intervention.status != RunStatus.COMPLETED or intervention.metrics is None:
            raise InvalidModelError("Intervention run must be completed before comparison")
        if baseline.project_id != intervention.project_id:
            raise InvalidModelError("Compared runs must share the same project_id")
        if baseline.scenario_id != intervention.scenario_id:
            raise InvalidModelError("Compared runs must share the same scenario_id")
        if baseline.manifest.scenario_hash != intervention.manifest.scenario_hash:
            raise InvalidModelError("Compared runs must share identical scenario definition hash")

        b_m = baseline.metrics
        i_m = intervention.metrics
        abs_imp = round(
            b_m.normalized_weighted_service_loss - i_m.normalized_weighted_service_loss, 6
        )
        rel_imp = compute_relative_improvement(
            b_m.normalized_weighted_service_loss,
            i_m.normalized_weighted_service_loss,
        )
        record = ComparisonRecord(
            comparison_id=f"CMP-{uuid4().hex[:10].upper()}",
            baseline_run_id=baseline_run_id,
            intervention_run_id=intervention_run_id,
            scenario_id=baseline.scenario_id,
            seed=baseline.manifest.seed,
            uncertainty_draw_set_id=baseline.manifest.uncertainty_draw_set_id,
            baseline_metrics=b_m,
            intervention_metrics=i_m,
            absolute_nwsl_improvement=abs_imp,
            relative_nwsl_improvement=rel_imp,
            cascade_size_reduction=b_m.cascade_size - i_m.cascade_size,
            resource_cost_delta=i_m.total_resource_cost - b_m.total_resource_cost,
        )
        await self.repository.save_comparison(record)
        return record
