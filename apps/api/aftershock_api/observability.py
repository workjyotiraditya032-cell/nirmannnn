"""Structured JSON logging, Prometheus metrics, and OpenTelemetry tracing."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Gauge, Histogram

# Structured JSON logger
logger = logging.getLogger("aftershock")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def log_structured(level: str, message: str, **fields: Any) -> None:
    payload = {"level": level.upper(), "message": message, **fields}
    line = json.dumps(payload, default=str)
    if level.upper() == "ERROR":
        logger.error(line)
    elif level.upper() == "WARNING":
        logger.warning(line)
    else:
        logger.info(line)


# Prometheus counters
runs_started_total = Counter(
    "aftershock_runs_started_total",
    "Total simulation runs started",
)
runs_completed_total = Counter(
    "aftershock_runs_completed_total",
    "Total simulation runs completed",
)
runs_failed_total = Counter(
    "aftershock_runs_failed_total",
    "Total simulation runs failed",
)
events_emitted_total = Counter(
    "aftershock_events_emitted_total",
    "Total simulation events emitted",
)
websocket_connections_total = Counter(
    "aftershock_websocket_connections",
    "Total WebSocket connections accepted",
)
optimizer_runs_total = Counter(
    "aftershock_optimizer_runs_total",
    "Total optimization runs executed",
)
optimizer_timeouts_total = Counter(
    "aftershock_optimizer_timeouts_total",
    "Total optimization runs that hit timeout or non-optimal cap",
)

# Prometheus histograms
simulation_tick_duration_seconds = Histogram(
    "simulation_tick_duration_seconds",
    "Duration of a single simulation tick in seconds",
)
run_duration_seconds = Histogram(
    "run_duration_seconds",
    "Duration of a full simulation run in seconds",
)
api_request_duration_seconds = Histogram(
    "api_request_duration_seconds",
    "Duration of API requests in seconds",
    ["method", "path"],
)
optimizer_duration_seconds = Histogram(
    "optimizer_duration_seconds",
    "Duration of optimizer executions in seconds",
)

# Prometheus gauges
active_runs_gauge = Gauge("active_runs", "Currently executing simulation runs")
queued_runs_gauge = Gauge("queued_runs", "Pending simulation runs")
websocket_connections_gauge = Gauge("websocket_connections", "Active WebSocket connections")
database_pool_in_use_gauge = Gauge("database_pool_in_use", "Active database operations")

# OpenTelemetry tracer setup (vendor-neutral SDK)
if not isinstance(trace.get_tracer_provider(), TracerProvider):
    trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer("aftershock.api")
