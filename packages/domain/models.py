"""Canonical Pydantic domain models and enums for AFTERSHOCK.

This module must not import FastAPI, SQLAlchemy, or PostgreSQL drivers.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from packages.domain.limits import (
    DEFAULT_TICK_SECONDS,
    ID_PATTERN,
    MAX_COORD_XY,
    MAX_COORD_Z,
    MAX_FLOOD_RADIUS,
    MAX_HAZARD_INTENSITY,
    MAX_HORIZON_TICKS,
    MIN_COORD_XY,
    MIN_COORD_Z,
    SCHEMA_VERSION,
    SIMULATOR_VERSION,
)

_ID_REGEX = re.compile(ID_PATTERN)


def _check_finite(value: float, field_name: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite number (got {value})")
    return value


def _check_id(value: str, field_name: str) -> str:
    if not _ID_REGEX.match(value):
        raise ValueError(f"{field_name} '{value}' must match {ID_PATTERN}")
    return value


class AssetType(StrEnum):
    POWER_SUBSTATION = "power_substation"
    WATER_PUMP = "water_pump"
    HOSPITAL = "hospital"
    ROAD_SEGMENT = "road_segment"
    TELECOM_TOWER = "telecom_tower"
    DEMAND_NODE = "demand_node"
    COORDINATION_NODE = "coordination_node"


class LogicalState(StrEnum):
    OPERATIONAL = "operational"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    REPAIRING = "repairing"
    RECOVERED = "recovered"


class DependencyType(StrEnum):
    ELECTRICITY = "electricity"
    WATER = "water"
    ACCESS = "access"
    COMMUNICATION = "communication"


class DependencyMode(StrEnum):
    HARD = "hard"
    SOFT = "soft"
    ALTERNATIVE = "alternative"


class InterventionType(StrEnum):
    PROTECT_ASSET = "protect_asset"
    DEPLOY_BACKUP = "deploy_backup"
    TEMPORARY_SERVICE = "temporary_service"
    REPAIR_ASSET = "repair_asset"
    CLEAR_ACCESS = "clear_access"


class EventType(StrEnum):
    HAZARD_EXPOSURE = "hazard_exposure"
    DIRECT_DAMAGE = "direct_damage"
    SERVICE_REDUCTION = "service_reduction"
    DEPENDENCY_THRESHOLD_CROSSED = "dependency_threshold_crossed"
    BACKUP_ACTIVATED = "backup_activated"
    BACKUP_OUTPUT_CHANGED = "backup_output_changed"
    BACKUP_DEPLETED = "backup_depleted"
    ASSET_DEGRADED = "asset_degraded"
    ASSET_UNAVAILABLE = "asset_unavailable"
    REPAIR_STARTED = "repair_started"
    REPAIR_COMPLETED = "repair_completed"
    ACCESS_RESTORED = "access_restored"
    INTERVENTION_STARTED = "intervention_started"
    INTERVENTION_COMPLETED = "intervention_completed"
    ASSET_RECOVERED = "asset_recovered"
    SIMULATION_COMPLETED = "simulation_completed"


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class SolverStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    MODEL_INVALID = "MODEL_INVALID"
    UNKNOWN = "UNKNOWN"


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    z: float = 0.0

    @field_validator("x", "y")
    @classmethod
    def validate_xy(cls, v: float, info: Any) -> float:
        _check_finite(v, info.field_name)
        if v < MIN_COORD_XY or v > MAX_COORD_XY:
            raise ValueError(f"{info.field_name} must be within [{MIN_COORD_XY}, {MAX_COORD_XY}]")
        return v

    @field_validator("z")
    @classmethod
    def validate_z(cls, v: float) -> float:
        _check_finite(v, "z")
        if v < MIN_COORD_Z or v > MAX_COORD_Z:
            raise ValueError(f"z must be within [{MIN_COORD_Z}, {MAX_COORD_Z}]")
        return v


class BackupResource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_type: str
    remaining_inventory: float = Field(ge=0.0)
    max_output_per_tick: float = Field(ge=0.0)
    conversion_efficiency: float = Field(default=1.0, gt=0.0, le=1.0)

    @field_validator("remaining_inventory", "max_output_per_tick", "conversion_efficiency")
    @classmethod
    def validate_finite(cls, v: float, info: Any) -> float:
        return _check_finite(v, info.field_name)


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str
    asset_type: AssetType
    name: str
    position: Position
    physical_damage: float = Field(default=0.0, ge=0.0, le=1.0)
    nominal_capacity: float = Field(default=1.0, ge=0.0)
    intrinsic_capacity_fraction: float = Field(default=1.0, ge=0.0, le=1.0)
    delivered_service_fraction: float = Field(default=1.0, ge=0.0, le=1.0)
    minimum_operational_service: float = Field(default=0.6, ge=0.0, le=1.0)
    criticality_weight: float = Field(default=1.0, ge=0.0)
    critical_service: bool = False
    vulnerability_scale: float = Field(default=1.0, ge=0.0)
    resistance_threshold: float = Field(default=0.0, ge=0.0)
    backup: list[BackupResource] = Field(default_factory=list)
    logical_state: LogicalState = LogicalState.OPERATIONAL

    @field_validator("asset_id")
    @classmethod
    def validate_asset_id(cls, v: str) -> str:
        return _check_id(v, "asset_id")

    @field_validator(
        "physical_damage",
        "nominal_capacity",
        "intrinsic_capacity_fraction",
        "delivered_service_fraction",
        "minimum_operational_service",
        "criticality_weight",
        "vulnerability_scale",
        "resistance_threshold",
    )
    @classmethod
    def validate_floats(cls, v: float, info: Any) -> float:
        return _check_finite(v, info.field_name)


class Dependency(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dependency_id: str
    source_asset_id: str
    target_asset_id: str
    dependency_type: DependencyType
    mode: DependencyMode
    required_fraction: float = Field(default=1.0, ge=0.0, le=1.0)
    minimum_fraction: float = Field(default=0.5, ge=0.0, le=1.0)
    latency_ticks: int = Field(default=0, ge=0)
    grace_ticks: int = Field(default=0, ge=0)
    importance: float = Field(default=1.0, ge=0.0)
    alternative_group: str | None = None

    @field_validator("dependency_id", "source_asset_id", "target_asset_id")
    @classmethod
    def validate_ids(cls, v: str, info: Any) -> str:
        return _check_id(v, info.field_name)

    @field_validator("required_fraction", "minimum_fraction", "importance")
    @classmethod
    def validate_floats(cls, v: float, info: Any) -> float:
        return _check_finite(v, info.field_name)

    @model_validator(mode="after")
    def check_mode_and_endpoints(self) -> Dependency:
        if self.source_asset_id == self.target_asset_id:
            raise ValueError("Self-loop dependency is not allowed in MVP district model")
        if self.mode == DependencyMode.ALTERNATIVE and not self.alternative_group:
            raise ValueError("alternative_group is required when mode is 'alternative'")
        if self.minimum_fraction > self.required_fraction:
            raise ValueError("minimum_fraction cannot exceed required_fraction")
        return self


class FloodSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    center_x: float
    center_y: float
    end_center_x: float | None = None
    end_center_y: float | None = None
    radius: float = Field(gt=0.0, le=MAX_FLOOD_RADIUS)
    peak_intensity: float = Field(ge=0.0, le=MAX_HAZARD_INTENSITY)
    start_tick: int = Field(ge=0)
    peak_tick: int = Field(ge=0)
    end_tick: int = Field(ge=0)

    @field_validator("center_x", "center_y")
    @classmethod
    def validate_coords(cls, v: float, info: Any) -> float:
        _check_finite(v, info.field_name)
        if v < MIN_COORD_XY or v > MAX_COORD_XY:
            raise ValueError(f"{info.field_name} must be within [{MIN_COORD_XY}, {MAX_COORD_XY}]")
        return v

    @field_validator("end_center_x", "end_center_y")
    @classmethod
    def validate_end_coords(cls, v: float | None, info: Any) -> float | None:
        if v is None:
            return None
        _check_finite(v, info.field_name)
        if v < MIN_COORD_XY or v > MAX_COORD_XY:
            raise ValueError(f"{info.field_name} must be within [{MIN_COORD_XY}, {MAX_COORD_XY}]")
        return v

    @field_validator("radius", "peak_intensity")
    @classmethod
    def validate_positive_finite(cls, v: float, info: Any) -> float:
        return _check_finite(v, info.field_name)

    @model_validator(mode="after")
    def validate_tick_order(self) -> FloodSource:
        if self.peak_tick < self.start_tick:
            raise ValueError("peak_tick must be >= start_tick")
        if self.end_tick < self.peak_tick:
            raise ValueError("end_tick must be >= peak_tick")
        return self


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    name: str
    hazard_type: str = "synthetic_flood"
    flood_sources: list[FloodSource] = Field(min_length=1)
    seed: int = 1947
    horizon_ticks: int = Field(default=60, gt=0, le=MAX_HORIZON_TICKS)
    tick_seconds: int = Field(default=DEFAULT_TICK_SECONDS, gt=0)

    @field_validator("scenario_id")
    @classmethod
    def validate_scenario_id(cls, v: str) -> str:
        return _check_id(v, "scenario_id")


class Intervention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intervention_id: str
    type: InterventionType
    target_asset_id: str
    start_tick: int = Field(ge=0)
    duration_ticks: int = Field(gt=0)
    resource_cost: int = Field(ge=0)
    effect: dict[str, float] = Field(default_factory=dict)

    @field_validator("intervention_id", "target_asset_id")
    @classmethod
    def validate_ids(cls, v: str, info: Any) -> str:
        return _check_id(v, info.field_name)

    @field_validator("effect")
    @classmethod
    def validate_effect_floats(cls, v: dict[str, float]) -> dict[str, float]:
        for k, val in v.items():
            _check_finite(val, f"effect[{k}]")
        return v


class DistrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    name: str
    synthetic_disclaimer: str = (
        "Synthetic resilience prototype data only. Not operational infrastructure."
    )
    assets: list[Asset]
    dependencies: list[Dependency]


class RunManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    project_id: str
    scenario_id: str
    seed: int
    tick_seconds: int = DEFAULT_TICK_SECONDS
    horizon_ticks: int
    simulator_version: str = SIMULATOR_VERSION
    model_hash: str
    scenario_hash: str
    interventions: list[Intervention] = Field(default_factory=list)
    uncertainty_draw_set_id: str | None = None


class SimulationEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    event_id: str
    run_id: str
    sequence: int = Field(ge=1)
    tick: int = Field(ge=0)
    event_type: str
    asset_id: str | None = None
    dependency_id: str | None = None
    previous_state: str | None = None
    new_state: str | None = None
    cause_code: str
    parent_event_ids: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class AssetSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str
    physical_damage: float = Field(ge=0.0, le=1.0)
    intrinsic_capacity_fraction: float = Field(ge=0.0, le=1.0)
    delivered_service_fraction: float = Field(ge=0.0, le=1.0)
    logical_state: LogicalState
    backup_remaining: float = Field(ge=0.0)
    under_repair: bool = False


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    tick: int = Field(ge=0)
    sequence: int = Field(ge=0)
    assets: dict[str, AssetSnapshot]


class RunMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weighted_service_loss: float = Field(ge=0.0)
    normalized_weighted_service_loss: float = Field(ge=0.0, le=1.0)
    cascade_size: int = Field(ge=0)
    critical_service_availability_final: float = Field(ge=0.0, le=1.0)
    critical_service_availability_min: float = Field(ge=0.0, le=1.0)
    critical_service_availability_series: list[float] = Field(default_factory=list)
    recovery_time: int | None = None
    recovery_time_censored: bool = True
    total_resource_cost: int = Field(ge=0)


class ResourcePool(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repair_crews: int = Field(ge=0)
    mobile_generators: int = Field(ge=0)
    temporary_pumps: int = Field(ge=0)
    budget_units: int = Field(ge=0)


class RunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    project_id: str
    scenario_id: str
    status: RunStatus
    manifest: RunManifest
    metrics: RunMetrics | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ComparisonRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparison_id: str
    baseline_run_id: str
    intervention_run_id: str
    scenario_id: str
    seed: int
    uncertainty_draw_set_id: str | None = None
    baseline_metrics: RunMetrics
    intervention_metrics: RunMetrics
    absolute_nwsl_improvement: float
    relative_nwsl_improvement: float | None = None
    cascade_size_reduction: int
    resource_cost_delta: int


def canonical_hash(payload: BaseModel | dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash for a Pydantic model or dictionary."""
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"
