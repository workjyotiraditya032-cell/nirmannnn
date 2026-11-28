"""Repository protocol and in-memory persistence implementation."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Protocol

from packages.domain import (
    ComparisonRecord,
    DistrictModel,
    RunManifest,
    RunMetrics,
    RunRecord,
    RunStatus,
    Scenario,
    SimulationEvent,
    Snapshot,
)


class RunRepository(Protocol):
    async def save_project(self, district: DistrictModel) -> None: ...
    async def get_project(self, project_id: str) -> DistrictModel | None: ...
    async def list_projects(self) -> list[DistrictModel]: ...
    async def save_scenario(self, project_id: str, scenario: Scenario) -> None: ...
    async def get_scenario(self, scenario_id: str) -> tuple[str, Scenario] | None: ...
    async def list_scenarios(self, project_id: str | None = None) -> list[tuple[str, Scenario]]: ...
    async def create_run(
        self,
        run_id: str,
        project_id: str,
        scenario_id: str,
        manifest: RunManifest,
    ) -> RunRecord: ...
    async def get_run(self, run_id: str) -> RunRecord | None: ...
    async def list_runs(self) -> list[RunRecord]: ...
    async def update_run_status(self, run_id: str, status: RunStatus) -> None: ...
    async def append_events(self, run_id: str, events: list[SimulationEvent]) -> None: ...
    async def get_events(
        self,
        run_id: str,
        from_sequence: int = 1,
        to_sequence: int | None = None,
        limit: int = 5000,
    ) -> list[SimulationEvent]: ...
    async def save_snapshot(self, run_id: str, snapshot: Snapshot) -> None: ...
    async def get_snapshot(self, run_id: str, tick: int | None = None) -> Snapshot | None: ...
    async def complete_run(
        self,
        run_id: str,
        metrics: RunMetrics,
        status: RunStatus = RunStatus.COMPLETED,
    ) -> None: ...
    async def save_comparison(self, comparison: ComparisonRecord) -> None: ...
    async def get_comparison(self, comparison_id: str) -> ComparisonRecord | None: ...
    async def check_ready(self) -> tuple[bool, str]: ...


class MemoryRunRepository:
    """In-memory RunRepository for deterministic unit/integration tests and local runs."""

    def __init__(self) -> None:
        self.projects: dict[str, DistrictModel] = {}
        self.scenarios: dict[str, tuple[str, Scenario]] = {}
        self.runs: dict[str, RunRecord] = {}
        self.events: dict[str, list[SimulationEvent]] = {}
        self.snapshots: dict[str, dict[int, Snapshot]] = {}
        self.comparisons: dict[str, ComparisonRecord] = {}

    async def save_project(self, district: DistrictModel) -> None:
        self.projects[district.project_id] = deepcopy(district)

    async def get_project(self, project_id: str) -> DistrictModel | None:
        proj = self.projects.get(project_id)
        return deepcopy(proj) if proj is not None else None

    async def list_projects(self) -> list[DistrictModel]:
        return [deepcopy(self.projects[k]) for k in sorted(self.projects)]

    async def save_scenario(self, project_id: str, scenario: Scenario) -> None:
        self.scenarios[scenario.scenario_id] = (project_id, deepcopy(scenario))

    async def get_scenario(self, scenario_id: str) -> tuple[str, Scenario] | None:
        entry = self.scenarios.get(scenario_id)
        return (entry[0], deepcopy(entry[1])) if entry is not None else None

    async def list_scenarios(self, project_id: str | None = None) -> list[tuple[str, Scenario]]:
        out: list[tuple[str, Scenario]] = []
        for sid in sorted(self.scenarios):
            pid, scen = self.scenarios[sid]
            if project_id is None or pid == project_id:
                out.append((pid, deepcopy(scen)))
        return out

    async def create_run(
        self,
        run_id: str,
        project_id: str,
        scenario_id: str,
        manifest: RunManifest,
    ) -> RunRecord:
        record = RunRecord(
            run_id=run_id,
            project_id=project_id,
            scenario_id=scenario_id,
            status=RunStatus.PENDING,
            manifest=deepcopy(manifest),
            metrics=None,
            started_at=None,
            completed_at=None,
        )
        self.runs[run_id] = record
        self.events[run_id] = []
        self.snapshots[run_id] = {}
        return deepcopy(record)

    async def get_run(self, run_id: str) -> RunRecord | None:
        rec = self.runs.get(run_id)
        return deepcopy(rec) if rec is not None else None

    async def list_runs(self) -> list[RunRecord]:
        return [deepcopy(self.runs[k]) for k in self.runs]

    async def update_run_status(self, run_id: str, status: RunStatus) -> None:
        rec = self.runs.get(run_id)
        if rec is None:
            return
        rec.status = status
        if status == RunStatus.RUNNING and rec.started_at is None:
            rec.started_at = datetime.now(UTC)
        if status in (RunStatus.CANCELLED, RunStatus.FAILED) and rec.completed_at is None:
            rec.completed_at = datetime.now(UTC)

    async def append_events(self, run_id: str, events: list[SimulationEvent]) -> None:
        if run_id not in self.events:
            self.events[run_id] = []
        self.events[run_id].extend(deepcopy(events))

    async def get_events(
        self,
        run_id: str,
        from_sequence: int = 1,
        to_sequence: int | None = None,
        limit: int = 5000,
    ) -> list[SimulationEvent]:
        items = self.events.get(run_id, [])
        filtered = [
            ev
            for ev in items
            if ev.sequence >= from_sequence and (to_sequence is None or ev.sequence <= to_sequence)
        ]
        return deepcopy(filtered[:limit])

    async def save_snapshot(self, run_id: str, snapshot: Snapshot) -> None:
        self.snapshots.setdefault(run_id, {})[snapshot.tick] = deepcopy(snapshot)

    async def get_snapshot(self, run_id: str, tick: int | None = None) -> Snapshot | None:
        snaps = self.snapshots.get(run_id, {})
        if not snaps:
            return None
        if tick is not None:
            snap = snaps.get(tick)
            return deepcopy(snap) if snap is not None else None
        latest_tick = max(snaps.keys())
        return deepcopy(snaps[latest_tick])

    async def complete_run(
        self,
        run_id: str,
        metrics: RunMetrics,
        status: RunStatus = RunStatus.COMPLETED,
    ) -> None:
        rec = self.runs.get(run_id)
        if rec is None:
            return
        rec.status = status
        rec.metrics = deepcopy(metrics)
        rec.completed_at = datetime.now(UTC)

    async def save_comparison(self, comparison: ComparisonRecord) -> None:
        self.comparisons[comparison.comparison_id] = deepcopy(comparison)

    async def get_comparison(self, comparison_id: str) -> ComparisonRecord | None:
        cmp_rec = self.comparisons.get(comparison_id)
        return deepcopy(cmp_rec) if cmp_rec is not None else None

    async def check_ready(self) -> tuple[bool, str]:
        return True, "memory_repository_ready"
