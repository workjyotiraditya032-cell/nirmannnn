"""PostgreSQL + PostGIS implementation of RunRepository using SQLAlchemy Async."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from packages.domain import (
    Asset,
    ComparisonRecord,
    Dependency,
    DistrictModel,
    RunManifest,
    RunMetrics,
    RunRecord,
    RunStatus,
    Scenario,
    SimulationEvent,
    Snapshot,
    canonical_hash,
)
from packages.persistence.orm import (
    AssetORM,
    ComparisonORM,
    DependencyORM,
    ProjectORM,
    RunMetricsORM,
    RunSnapshotORM,
    ScenarioORM,
    SimulationEventORM,
    SimulationRunORM,
)


class PostgresRunRepository:
    """Durable PostgreSQL + PostGIS RunRepository."""

    def __init__(self, database_url: str) -> None:
        self.engine: AsyncEngine = create_async_engine(database_url, pool_pre_ping=True)
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False
        )

    async def save_project(self, district: DistrictModel) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                stmt = (
                    pg_insert(ProjectORM)
                    .values(
                        project_id=district.project_id,
                        name=district.name,
                        synthetic_disclaimer=district.synthetic_disclaimer,
                    )
                    .on_conflict_do_update(
                        index_elements=["project_id"],
                        set_={
                            "name": district.name,
                            "synthetic_disclaimer": district.synthetic_disclaimer,
                        },
                    )
                )
                await session.execute(stmt)
                await session.execute(
                    delete(DependencyORM).where(DependencyORM.project_id == district.project_id)
                )
                await session.execute(
                    delete(AssetORM).where(AssetORM.project_id == district.project_id)
                )
                for asset in district.assets:
                    wkt = f"POINT({asset.position.x} {asset.position.y})"
                    session.add(
                        AssetORM(
                            project_id=district.project_id,
                            asset_id=asset.asset_id,
                            asset_type=asset.asset_type.value,
                            name=asset.name,
                            position=text(f"ST_GeomFromText('{wkt}', 0)"),
                            config=asset.model_dump(mode="json"),
                        )
                    )
                for dep in district.dependencies:
                    session.add(
                        DependencyORM(
                            project_id=district.project_id,
                            dependency_id=dep.dependency_id,
                            source_asset_id=dep.source_asset_id,
                            target_asset_id=dep.target_asset_id,
                            dependency_type=dep.dependency_type.value,
                            mode=dep.mode.value,
                            config=dep.model_dump(mode="json"),
                        )
                    )

    async def get_project(self, project_id: str) -> DistrictModel | None:
        async with self.session_factory() as session:
            proj = await session.get(ProjectORM, project_id)
            if proj is None:
                return None
            asset_rows = (
                (
                    await session.execute(
                        select(AssetORM)
                        .where(AssetORM.project_id == project_id)
                        .order_by(AssetORM.asset_id)
                    )
                )
                .scalars()
                .all()
            )
            dep_rows = (
                (
                    await session.execute(
                        select(DependencyORM)
                        .where(DependencyORM.project_id == project_id)
                        .order_by(DependencyORM.dependency_id)
                    )
                )
                .scalars()
                .all()
            )
            return DistrictModel(
                project_id=proj.project_id,
                name=proj.name,
                synthetic_disclaimer=proj.synthetic_disclaimer,
                assets=[Asset.model_validate(r.config) for r in asset_rows],
                dependencies=[Dependency.model_validate(r.config) for r in dep_rows],
            )

    async def list_projects(self) -> list[DistrictModel]:
        async with self.session_factory() as session:
            proj_rows = (
                (await session.execute(select(ProjectORM).order_by(ProjectORM.project_id)))
                .scalars()
                .all()
            )
            out: list[DistrictModel] = []
            for proj in proj_rows:
                loaded = await self.get_project(proj.project_id)
                if loaded is not None:
                    out.append(loaded)
            return out

    async def save_scenario(self, project_id: str, scenario: Scenario) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                definition = scenario.model_dump(mode="json")
                stmt = (
                    pg_insert(ScenarioORM)
                    .values(
                        scenario_id=scenario.scenario_id,
                        project_id=project_id,
                        definition=definition,
                        definition_hash=canonical_hash(scenario),
                    )
                    .on_conflict_do_update(
                        index_elements=["scenario_id"],
                        set_={
                            "project_id": project_id,
                            "definition": definition,
                            "definition_hash": canonical_hash(scenario),
                        },
                    )
                )
                await session.execute(stmt)

    async def get_scenario(self, scenario_id: str) -> tuple[str, Scenario] | None:
        async with self.session_factory() as session:
            row = await session.get(ScenarioORM, scenario_id)
            if row is None:
                return None
            return row.project_id, Scenario.model_validate(row.definition)

    async def list_scenarios(self, project_id: str | None = None) -> list[tuple[str, Scenario]]:
        async with self.session_factory() as session:
            stmt = select(ScenarioORM).order_by(ScenarioORM.scenario_id)
            if project_id is not None:
                stmt = stmt.where(ScenarioORM.project_id == project_id)
            rows = (await session.execute(stmt)).scalars().all()
            return [(r.project_id, Scenario.model_validate(r.definition)) for r in rows]

    async def create_run(
        self,
        run_id: str,
        project_id: str,
        scenario_id: str,
        manifest: RunManifest,
    ) -> RunRecord:
        async with self.session_factory() as session:
            async with session.begin():
                orm = SimulationRunORM(
                    run_id=run_id,
                    project_id=project_id,
                    scenario_id=scenario_id,
                    status=RunStatus.PENDING.value,
                    seed=manifest.seed,
                    simulator_version=manifest.simulator_version,
                    manifest=manifest.model_dump(mode="json"),
                )
                session.add(orm)
        return RunRecord(
            run_id=run_id,
            project_id=project_id,
            scenario_id=scenario_id,
            status=RunStatus.PENDING,
            manifest=manifest,
        )

    async def get_run(self, run_id: str) -> RunRecord | None:
        async with self.session_factory() as session:
            row = await session.get(SimulationRunORM, run_id)
            if row is None:
                return None
            metrics_row = await session.get(RunMetricsORM, run_id)
            return RunRecord(
                run_id=row.run_id,
                project_id=row.project_id,
                scenario_id=row.scenario_id,
                status=RunStatus(row.status),
                manifest=RunManifest.model_validate(row.manifest),
                metrics=RunMetrics.model_validate(metrics_row.metrics) if metrics_row else None,
                started_at=row.started_at,
                completed_at=row.completed_at,
            )

    async def list_runs(self) -> list[RunRecord]:
        async with self.session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(SimulationRunORM).order_by(
                            SimulationRunORM.started_at.desc().nullslast()
                        )
                    )
                )
                .scalars()
                .all()
            )
            out: list[RunRecord] = []
            for row in rows:
                metrics_row = await session.get(RunMetricsORM, row.run_id)
                out.append(
                    RunRecord(
                        run_id=row.run_id,
                        project_id=row.project_id,
                        scenario_id=row.scenario_id,
                        status=RunStatus(row.status),
                        manifest=RunManifest.model_validate(row.manifest),
                        metrics=(
                            RunMetrics.model_validate(metrics_row.metrics) if metrics_row else None
                        ),
                        started_at=row.started_at,
                        completed_at=row.completed_at,
                    )
                )
            return out

    async def update_run_status(self, run_id: str, status: RunStatus) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                row = await session.get(SimulationRunORM, run_id)
                if row is None:
                    return
                row.status = status.value
                if status == RunStatus.RUNNING and row.started_at is None:
                    row.started_at = datetime.now(UTC)
                if status in (RunStatus.CANCELLED, RunStatus.FAILED) and row.completed_at is None:
                    row.completed_at = datetime.now(UTC)

    async def append_events(self, run_id: str, events: list[SimulationEvent]) -> None:
        if not events:
            return
        async with self.session_factory() as session:
            async with session.begin():
                for ev in events:
                    stmt = (
                        pg_insert(SimulationEventORM)
                        .values(
                            run_id=run_id,
                            sequence=ev.sequence,
                            event_id=ev.event_id,
                            tick=ev.tick,
                            event_type=ev.event_type,
                            asset_id=ev.asset_id,
                            cause_code=ev.cause_code,
                            payload=ev.model_dump(mode="json"),
                        )
                        .on_conflict_do_nothing(index_elements=["run_id", "sequence"])
                    )
                    await session.execute(stmt)

    async def get_events(
        self,
        run_id: str,
        from_sequence: int = 1,
        to_sequence: int | None = None,
        limit: int = 5000,
    ) -> list[SimulationEvent]:
        async with self.session_factory() as session:
            stmt = (
                select(SimulationEventORM)
                .where(SimulationEventORM.run_id == run_id)
                .where(SimulationEventORM.sequence >= from_sequence)
                .order_by(SimulationEventORM.sequence)
                .limit(limit)
            )
            if to_sequence is not None:
                stmt = stmt.where(SimulationEventORM.sequence <= to_sequence)
            rows = (await session.execute(stmt)).scalars().all()
            return [SimulationEvent.model_validate(r.payload) for r in rows]

    async def save_snapshot(self, run_id: str, snapshot: Snapshot) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                stmt = (
                    pg_insert(RunSnapshotORM)
                    .values(
                        run_id=run_id,
                        tick=snapshot.tick,
                        sequence=snapshot.sequence,
                        snapshot=snapshot.model_dump(mode="json"),
                    )
                    .on_conflict_do_update(
                        index_elements=["run_id", "tick"],
                        set_={
                            "sequence": snapshot.sequence,
                            "snapshot": snapshot.model_dump(mode="json"),
                        },
                    )
                )
                await session.execute(stmt)

    async def get_snapshot(self, run_id: str, tick: int | None = None) -> Snapshot | None:
        async with self.session_factory() as session:
            if tick is not None:
                row = await session.get(RunSnapshotORM, (run_id, tick))
            else:
                stmt = (
                    select(RunSnapshotORM)
                    .where(RunSnapshotORM.run_id == run_id)
                    .order_by(RunSnapshotORM.tick.desc())
                    .limit(1)
                )
                row = (await session.execute(stmt)).scalars().first()
            return Snapshot.model_validate(row.snapshot) if row is not None else None

    async def complete_run(
        self,
        run_id: str,
        metrics: RunMetrics,
        status: RunStatus = RunStatus.COMPLETED,
    ) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                row = await session.get(SimulationRunORM, run_id)
                if row is not None:
                    row.status = status.value
                    row.completed_at = datetime.now(UTC)
                stmt = (
                    pg_insert(RunMetricsORM)
                    .values(run_id=run_id, metrics=metrics.model_dump(mode="json"))
                    .on_conflict_do_update(
                        index_elements=["run_id"],
                        set_={"metrics": metrics.model_dump(mode="json")},
                    )
                )
                await session.execute(stmt)

    async def save_comparison(self, comparison: ComparisonRecord) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                stmt = (
                    pg_insert(ComparisonORM)
                    .values(
                        comparison_id=comparison.comparison_id,
                        payload=comparison.model_dump(mode="json"),
                    )
                    .on_conflict_do_update(
                        index_elements=["comparison_id"],
                        set_={"payload": comparison.model_dump(mode="json")},
                    )
                )
                await session.execute(stmt)

    async def get_comparison(self, comparison_id: str) -> ComparisonRecord | None:
        async with self.session_factory() as session:
            row = await session.get(ComparisonORM, comparison_id)
            return ComparisonRecord.model_validate(row.payload) if row is not None else None

    async def check_ready(self) -> tuple[bool, str]:
        try:
            async with self.session_factory() as session:
                await session.execute(text("SELECT 1"))
                rev = (
                    await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
                ).scalar_one_or_none()
                if rev is None:
                    return False, "alembic_version_missing"
                return True, f"postgres_ready:{rev}"
        except Exception as exc:
            return False, f"postgres_error:{exc}"
