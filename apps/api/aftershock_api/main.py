"""FastAPI application factory and lifespan initialization."""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from packages.domain import SIMULATOR_VERSION
from packages.persistence import MemoryRunRepository, PostgresRunRepository, RunRepository

from apps.api.aftershock_api.observability import api_request_duration_seconds
from apps.api.aftershock_api.routes import router
from apps.api.aftershock_api.services import EventBus, RunService


def create_app(
    repository: RunRepository | None = None,
    load_fixtures: bool | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repo = repository
        if repo is None:
            db_url = os.environ.get("DATABASE_URL")
            if db_url:
                repo = PostgresRunRepository(db_url)
            else:
                repo = MemoryRunRepository()

        bus = EventBus()
        service = RunService(repository=repo, event_bus=bus)
        app.state.repository = repo
        app.state.event_bus = bus
        app.state.run_service = service

        should_load = (
            load_fixtures
            if load_fixtures is not None
            else os.environ.get("AFTERSHOCK_LOAD_DEFAULT_FIXTURE", "true").lower() == "true"
        )
        if should_load:
            await service.load_default_fixtures()

        yield

        if isinstance(repo, PostgresRunRepository):
            await repo.engine.dispose()

    application = FastAPI(
        title="AFTERSHOCK API",
        version=SIMULATOR_VERSION,
        description=(
            "Synthetic, reproducible, dependency-aware infrastructure stress-testing API. "
            "Not connected to real operational infrastructure."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def metrics_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        t0 = time.perf_counter()
        response = await call_next(request)
        api_request_duration_seconds.labels(
            method=request.method,
            path=request.url.path,
        ).observe(time.perf_counter() - t0)
        return response

    application.include_router(router)
    return application


app = create_app()
