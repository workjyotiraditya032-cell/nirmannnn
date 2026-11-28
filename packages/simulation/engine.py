"""Deterministic discrete-time simulation engine for AFTERSHOCK.

This module must not import FastAPI, SQLAlchemy, or PostgreSQL drivers.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np

from packages.domain import (
    SCHEMA_VERSION,
    SIMULATOR_VERSION,
    Asset,
    AssetSnapshot,
    BackupResource,
    DistrictModel,
    EventType,
    Intervention,
    InterventionType,
    InvalidInterventionError,
    LogicalState,
    RunManifest,
    RunMetrics,
    Scenario,
    SimulationEvent,
    Snapshot,
    canonical_hash,
)
from packages.graph import build_graph
from packages.metrics import compute_run_metrics
from packages.simulation.dependency import compute_dependency_supply
from packages.simulation.hazard import compute_damage_fraction, evaluate_all_hazards


@dataclass
class AssetRuntimeState:
    asset: Asset
    physical_damage: float = 0.0
    intrinsic_capacity_fraction: float = 1.0
    delivered_service_fraction: float = 1.0
    logical_state: LogicalState = LogicalState.OPERATIONAL
    backups: list[BackupResource] = field(default_factory=list)
    backup_active: bool = False
    last_backup_output: float = 0.0
    under_repair: bool = False
    has_been_disrupted: bool = False
    last_causal_event_id: str | None = None
    last_exposure_event_id: str | None = None
    last_damage_event_id: str | None = None
    last_threshold_event_id: str | None = None
    last_backup_event_id: str | None = None


@dataclass
class SimulationResult:
    manifest: RunManifest
    events: list[SimulationEvent]
    snapshots: list[Snapshot]
    metrics: RunMetrics
    final_state: dict[str, AssetRuntimeState]


def canonical_events(events: list[SimulationEvent]) -> list[dict[str, Any]]:
    """Return canonical event dicts normalized across run_id for deterministic comparison."""
    out: list[dict[str, Any]] = []
    for ev in events:
        prefix = f"{ev.run_id}:"
        d = ev.model_dump(mode="json")
        d.pop("run_id", None)
        if isinstance(d.get("event_id"), str) and d["event_id"].startswith(prefix):
            d["event_id"] = d["event_id"][len(prefix) :]
        if isinstance(d.get("parent_event_ids"), list):
            d["parent_event_ids"] = [
                pid[len(prefix) :] if isinstance(pid, str) and pid.startswith(prefix) else pid
                for pid in d["parent_event_ids"]
            ]
        out.append(d)
    return out


class DeterministicSimulator:
    """Discrete-time cascade simulator adhering to fixed tick update ordering."""

    def __init__(
        self,
        model: DistrictModel,
        scenario: Scenario,
        interventions: list[Intervention] | None = None,
        seed: int | None = None,
        run_id: str = "RUN-LOCAL",
        snapshot_interval: int = 1,
        uncertainty_draw_set_id: str | None = None,
    ) -> None:
        self.model = model
        self.scenario = scenario
        self.interventions = sorted(
            deepcopy(interventions or []),
            key=lambda item: (item.start_tick, item.intervention_id),
        )
        self.seed = scenario.seed if seed is None else seed
        self.run_id = run_id
        self.snapshot_interval = max(1, snapshot_interval)
        self.graph: nx.MultiDiGraph = build_graph(model.assets, model.dependencies)

        known_assets = {a.asset_id for a in model.assets}
        for item in self.interventions:
            if item.target_asset_id not in known_assets:
                raise InvalidInterventionError(
                    f"Intervention {item.intervention_id} targets unknown asset "
                    f"{item.target_asset_id}"
                )

        self.assets_sorted: list[Asset] = sorted(model.assets, key=lambda a: a.asset_id)
        self.manifest = RunManifest(
            run_id=self.run_id,
            project_id=model.project_id,
            scenario_id=scenario.scenario_id,
            seed=self.seed,
            tick_seconds=scenario.tick_seconds,
            horizon_ticks=scenario.horizon_ticks,
            simulator_version=SIMULATOR_VERSION,
            model_hash=canonical_hash(model),
            scenario_hash=canonical_hash(scenario),
            interventions=self.interventions,
            uncertainty_draw_set_id=uncertainty_draw_set_id or f"DRAWSET-{self.seed}",
        )

        # Deterministic per-run RNG in sorted asset_id order (paired across baseline/intervention)
        rng = np.random.default_rng(self.seed)
        self.fragility_draws: dict[str, float] = {
            asset.asset_id: float(rng.uniform(-0.06, 0.06)) for asset in self.assets_sorted
        }

        self.states: dict[str, AssetRuntimeState] = {
            asset.asset_id: AssetRuntimeState(
                asset=asset,
                physical_damage=asset.physical_damage,
                intrinsic_capacity_fraction=max(0.0, 1.0 - asset.physical_damage),
                delivered_service_fraction=asset.delivered_service_fraction,
                logical_state=asset.logical_state,
                backups=deepcopy(asset.backup),
            )
            for asset in self.assets_sorted
        }

        self.sequence = 0
        self.events: list[SimulationEvent] = []
        self.snapshots: list[Snapshot] = []
        self.service_history: list[dict[str, float]] = []
        self.unmet_streaks: dict[str, int] = {}
        self.directly_damaged_assets: set[str] = set()
        self.degraded_assets: set[str] = set()

        self._started_interventions: set[str] = set()
        self._completed_interventions: set[str] = set()

    def _emit(
        self,
        tick: int,
        event_type: EventType | str,
        cause_code: str,
        asset_id: str | None = None,
        dependency_id: str | None = None,
        previous_state: str | None = None,
        new_state: str | None = None,
        parent_event_ids: list[str] | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> SimulationEvent:
        self.sequence += 1
        event = SimulationEvent(
            schema_version=SCHEMA_VERSION,
            event_id=f"{self.run_id}:EV-{self.sequence:04d}",
            run_id=self.run_id,
            sequence=self.sequence,
            tick=tick,
            event_type=str(event_type),
            asset_id=asset_id,
            dependency_id=dependency_id,
            previous_state=previous_state,
            new_state=new_state,
            cause_code=cause_code,
            parent_event_ids=parent_event_ids or [],
            evidence=evidence or {},
        )
        self.events.append(event)
        return event

    def _active_interventions_for_tick(self, tick: int) -> list[Intervention]:
        return [
            item
            for item in self.interventions
            if item.start_tick <= tick < (item.start_tick + item.duration_ticks)
        ]

    def _capture_snapshot(self, tick: int) -> Snapshot:
        asset_snaps = {
            asset_id: AssetSnapshot(
                asset_id=asset_id,
                physical_damage=round(st.physical_damage, 6),
                intrinsic_capacity_fraction=round(st.intrinsic_capacity_fraction, 6),
                delivered_service_fraction=round(st.delivered_service_fraction, 6),
                logical_state=st.logical_state,
                backup_remaining=round(sum(b.remaining_inventory for b in st.backups), 6),
                under_repair=st.under_repair,
            )
            for asset_id, st in self.states.items()
        }
        return Snapshot(
            run_id=self.run_id,
            tick=tick,
            sequence=self.sequence,
            assets=asset_snaps,
        )

    def step(self, tick: int) -> list[SimulationEvent]:
        """Execute one deterministic tick following the 15-step update order."""
        tick_start_idx = len(self.events)
        prev_states = deepcopy(self.states)

        # 1. Apply scheduled intervention starts
        for item in self.interventions:
            if item.start_tick == tick and item.intervention_id not in self._started_interventions:
                self._started_interventions.add(item.intervention_id)
                st = self.states[item.target_asset_id]
                ev = self._emit(
                    tick=tick,
                    event_type=EventType.INTERVENTION_STARTED,
                    asset_id=item.target_asset_id,
                    cause_code=f"intervention_{item.type.value}",
                    evidence={
                        "intervention_id": item.intervention_id,
                        "type": item.type.value,
                        "resource_cost": item.resource_cost,
                    },
                )
                if item.type == InterventionType.DEPLOY_BACKUP:
                    extra_inv = float(item.effect.get("additional_inventory", 12.0))
                    boost_out = float(item.effect.get("max_output_boost", 0.0))
                    if st.backups:
                        st.backups[0].remaining_inventory += extra_inv
                        st.backups[0].max_output_per_tick = max(
                            st.backups[0].max_output_per_tick + boost_out,
                            1.0,
                        )
                    else:
                        st.backups.append(
                            BackupResource(
                                resource_type="mobile_backup",
                                remaining_inventory=extra_inv,
                                max_output_per_tick=max(1.0, boost_out),
                                conversion_efficiency=1.0,
                            )
                        )
                elif item.type in (InterventionType.REPAIR_ASSET, InterventionType.CLEAR_ACCESS):
                    st.under_repair = True
                    repair_ev = self._emit(
                        tick=tick,
                        event_type=EventType.REPAIR_STARTED,
                        asset_id=item.target_asset_id,
                        previous_state=st.logical_state.value,
                        new_state=LogicalState.REPAIRING.value,
                        cause_code=f"scheduled_{item.type.value}",
                        parent_event_ids=[ev.event_id],
                        evidence={"intervention_id": item.intervention_id},
                    )
                    st.last_causal_event_id = repair_ev.event_id

        active_interventions = self._active_interventions_for_tick(tick)
        protection_by_asset: dict[str, tuple[float, float]] = {}
        temp_service_boosts: dict[str, float] = {}
        for item in active_interventions:
            if item.type == InterventionType.PROTECT_ASSET:
                prev_res, prev_red = protection_by_asset.get(item.target_asset_id, (0.0, 0.0))
                res_boost = float(item.effect.get("resistance_boost", 0.6))
                dmg_red = float(item.effect.get("damage_reduction", 0.65))
                protection_by_asset[item.target_asset_id] = (
                    prev_res + res_boost,
                    min(1.0, max(prev_red, dmg_red)),
                )
            elif item.type == InterventionType.TEMPORARY_SERVICE:
                svc_boost = float(item.effect.get("service_boost", 0.85))
                temp_service_boosts[item.target_asset_id] = max(
                    temp_service_boosts.get(item.target_asset_id, 0.0),
                    svc_boost,
                )

        # 2 & 3. Evaluate hazard intensity & apply new physical damage
        exposures = evaluate_all_hazards(self.assets_sorted, self.scenario, tick)
        for asset in self.assets_sorted:
            aid = asset.asset_id
            st = self.states[aid]
            hazard_val = exposures[aid]
            if hazard_val > 0.0:
                exp_ev = self._emit(
                    tick=tick,
                    event_type=EventType.HAZARD_EXPOSURE,
                    asset_id=aid,
                    cause_code="synthetic_flood_exposure",
                    evidence={"hazard_intensity": round(hazard_val, 6)},
                )
                st.last_exposure_event_id = exp_ev.event_id
                res_boost, dmg_red = protection_by_asset.get(aid, (0.0, 0.0))
                new_damage = compute_damage_fraction(
                    hazard=hazard_val,
                    vulnerability_scale=asset.vulnerability_scale,
                    resistance_threshold=asset.resistance_threshold + res_boost,
                    fragility_draw=self.fragility_draws[aid],
                    damage_reduction_factor=dmg_red,
                )
                if new_damage > st.physical_damage + 1e-6:
                    st.physical_damage = min(1.0, new_damage)
                    self.directly_damaged_assets.add(aid)
                    dmg_ev = self._emit(
                        tick=tick,
                        event_type=EventType.DIRECT_DAMAGE,
                        asset_id=aid,
                        cause_code="hazard_fragility_exceedance",
                        parent_event_ids=[exp_ev.event_id],
                        evidence={
                            "previous_damage": round(prev_states[aid].physical_damage, 6),
                            "physical_damage": round(st.physical_damage, 6),
                            "hazard_intensity": round(hazard_val, 6),
                        },
                    )
                    st.last_damage_event_id = dmg_ev.event_id
                    st.last_causal_event_id = dmg_ev.event_id

        # 4. Process completed repairs / interventions
        for item in self.interventions:
            end_tick = item.start_tick + item.duration_ticks - 1
            if end_tick == tick and item.intervention_id not in self._completed_interventions:
                self._completed_interventions.add(item.intervention_id)
                st = self.states[item.target_asset_id]
                if item.type in (InterventionType.REPAIR_ASSET, InterventionType.CLEAR_ACCESS):
                    repair_amount = float(item.effect.get("damage_repair", 1.0))
                    old_dmg = st.physical_damage
                    st.physical_damage = max(0.0, st.physical_damage - repair_amount)
                    st.under_repair = False
                    evt_type = (
                        EventType.ACCESS_RESTORED
                        if item.type == InterventionType.CLEAR_ACCESS
                        else EventType.REPAIR_COMPLETED
                    )
                    rep_ev = self._emit(
                        tick=tick,
                        event_type=evt_type,
                        asset_id=item.target_asset_id,
                        cause_code=f"{item.type.value}_finished",
                        parent_event_ids=[st.last_causal_event_id]
                        if st.last_causal_event_id
                        else [],
                        evidence={
                            "intervention_id": item.intervention_id,
                            "previous_damage": round(old_dmg, 6),
                            "physical_damage": round(st.physical_damage, 6),
                        },
                    )
                    st.last_causal_event_id = rep_ev.event_id
                self._emit(
                    tick=tick,
                    event_type=EventType.INTERVENTION_COMPLETED,
                    asset_id=item.target_asset_id,
                    cause_code=f"intervention_{item.type.value}_completed",
                    evidence={"intervention_id": item.intervention_id},
                )

        # 5. Compute intrinsic physical capacity
        for asset in self.assets_sorted:
            st = self.states[asset.asset_id]
            st.intrinsic_capacity_fraction = max(
                0.0,
                min(1.0, asset.nominal_capacity * (1.0 - st.physical_damage)),
            )

        # 6 & 7. Evaluate upstream service dependencies (from previous committed ticks)
        dependency_supply, violations_by_asset = compute_dependency_supply(
            graph=self.graph,
            service_history=self.service_history,
            unmet_streaks=self.unmet_streaks,
            tick=tick,
            temporary_service_boosts=temp_service_boosts,
        )

        # Emit dependency_threshold_crossed events cleanly when new/ongoing violations occur
        for asset in self.assets_sorted:
            aid = asset.asset_id
            st = self.states[aid]
            for violation in violations_by_asset.get(aid, []):
                src_id = str(violation["source_asset_id"])
                dep_id = str(violation["dependency_id"])
                src_parent = prev_states[src_id].last_causal_event_id
                if st.last_threshold_event_id is None:
                    thresh_ev = self._emit(
                        tick=tick,
                        event_type=EventType.DEPENDENCY_THRESHOLD_CROSSED,
                        asset_id=aid,
                        dependency_id=dep_id,
                        cause_code=f"insufficient_{violation['dependency_type']}",
                        parent_event_ids=[src_parent] if src_parent else [],
                        evidence=violation,
                    )
                    st.last_threshold_event_id = thresh_ev.event_id
                    st.last_causal_event_id = thresh_ev.event_id

        # 8 & 9. Calculate backup activation/output & deplete backup inventories
        effective_supply: dict[str, float] = {}
        for asset in self.assets_sorted:
            aid = asset.asset_id
            st = self.states[aid]
            normal_supply = dependency_supply[aid]
            # Backup only offsets missing upstream dependency supply when asset is physically able
            unmet = max(0.0, 1.0 - normal_supply) if st.intrinsic_capacity_fraction > 0.0 else 0.0
            total_backup_output = 0.0

            if unmet > 0.0 and st.backups:
                remaining_need = unmet
                for res in st.backups:
                    if res.remaining_inventory <= 0.0 or res.max_output_per_tick <= 0.0:
                        continue
                    output = min(
                        remaining_need,
                        res.max_output_per_tick,
                        res.remaining_inventory * res.conversion_efficiency,
                    )
                    if output > 0.0:
                        consumed = output / res.conversion_efficiency
                        res.remaining_inventory = max(0.0, res.remaining_inventory - consumed)
                        total_backup_output += output
                        remaining_need = max(0.0, remaining_need - output)

                if total_backup_output > 0.0 and not st.backup_active:
                    st.backup_active = True
                    parent_ids = (
                        [st.last_threshold_event_id]
                        if st.last_threshold_event_id
                        else ([st.last_causal_event_id] if st.last_causal_event_id else [])
                    )
                    b_ev = self._emit(
                        tick=tick,
                        event_type=EventType.BACKUP_ACTIVATED,
                        asset_id=aid,
                        cause_code="upstream_supply_deficit",
                        parent_event_ids=parent_ids,
                        evidence={
                            "backup_output": round(total_backup_output, 6),
                            "remaining_inventory": round(
                                sum(b.remaining_inventory for b in st.backups), 6
                            ),
                        },
                    )
                    st.last_backup_event_id = b_ev.event_id
                    st.last_causal_event_id = b_ev.event_id
                elif abs(total_backup_output - st.last_backup_output) > 1e-6 and st.backup_active:
                    self._emit(
                        tick=tick,
                        event_type=EventType.BACKUP_OUTPUT_CHANGED,
                        asset_id=aid,
                        cause_code="backup_demand_adjusted",
                        parent_event_ids=[st.last_backup_event_id]
                        if st.last_backup_event_id
                        else [],
                        evidence={
                            "previous_output": round(st.last_backup_output, 6),
                            "backup_output": round(total_backup_output, 6),
                            "remaining_inventory": round(
                                sum(b.remaining_inventory for b in st.backups), 6
                            ),
                        },
                    )

                total_remaining = sum(b.remaining_inventory for b in st.backups)
                if st.backup_active and total_remaining <= 1e-9:
                    st.backup_active = False
                    dep_ev = self._emit(
                        tick=tick,
                        event_type=EventType.BACKUP_DEPLETED,
                        asset_id=aid,
                        cause_code="backup_inventory_exhausted",
                        parent_event_ids=[st.last_backup_event_id]
                        if st.last_backup_event_id
                        else [],
                        evidence={"remaining_inventory": 0.0},
                    )
                    st.last_backup_event_id = dep_ev.event_id
                    st.last_causal_event_id = dep_ev.event_id
            elif st.backup_active and unmet <= 0.0:
                st.backup_active = False

            st.last_backup_output = total_backup_output
            effective_supply[aid] = min(1.0, normal_supply + total_backup_output)

        # 10 & 11 & 12. Derive delivered service, logical states, and emit transition events
        tick_delivered: dict[str, float] = {}
        for asset in self.assets_sorted:
            aid = asset.asset_id
            st = self.states[aid]
            prev_st = prev_states[aid]

            delivered = max(
                0.0,
                min(st.intrinsic_capacity_fraction, effective_supply[aid]),
            )
            st.delivered_service_fraction = delivered
            tick_delivered[aid] = delivered

            if delivered + 1e-6 < prev_st.delivered_service_fraction:
                parents = [st.last_causal_event_id] if st.last_causal_event_id else []
                red_ev = self._emit(
                    tick=tick,
                    event_type=EventType.SERVICE_REDUCTION,
                    asset_id=aid,
                    cause_code=(
                        "direct_physical_damage"
                        if st.physical_damage > prev_st.physical_damage
                        else "upstream_or_backup_loss"
                    ),
                    parent_event_ids=parents,
                    evidence={
                        "previous_service": round(prev_st.delivered_service_fraction, 6),
                        "delivered_service": round(delivered, 6),
                        "physical_capacity": round(st.intrinsic_capacity_fraction, 6),
                        "effective_supply": round(effective_supply[aid], 6),
                    },
                )
                st.last_causal_event_id = red_ev.event_id

            if st.intrinsic_capacity_fraction <= 1e-9 or delivered <= 1e-9:
                new_logical = LogicalState.UNAVAILABLE
            elif delivered < asset.minimum_operational_service:
                new_logical = LogicalState.DEGRADED
            elif st.under_repair:
                new_logical = LogicalState.REPAIRING
            elif st.has_been_disrupted:
                new_logical = LogicalState.RECOVERED
            else:
                new_logical = LogicalState.OPERATIONAL

            if new_logical in (LogicalState.DEGRADED, LogicalState.UNAVAILABLE):
                st.has_been_disrupted = True
                self.degraded_assets.add(aid)

            if new_logical != prev_st.logical_state:
                st.logical_state = new_logical
                parents = [st.last_causal_event_id] if st.last_causal_event_id else []
                if new_logical == LogicalState.UNAVAILABLE:
                    ev_type = EventType.ASSET_UNAVAILABLE
                    cause = "zero_capacity_or_supply"
                elif new_logical == LogicalState.DEGRADED:
                    ev_type = EventType.ASSET_DEGRADED
                    cause = "service_below_operational_minimum"
                elif new_logical == LogicalState.RECOVERED:
                    ev_type = EventType.ASSET_RECOVERED
                    cause = "service_restored_above_minimum"
                elif new_logical == LogicalState.REPAIRING:
                    ev_type = EventType.REPAIR_STARTED
                    cause = "repair_in_progress"
                else:
                    ev_type = EventType.ASSET_RECOVERED
                    cause = "operational_state_restored"

                state_ev = self._emit(
                    tick=tick,
                    event_type=ev_type,
                    asset_id=aid,
                    previous_state=prev_st.logical_state.value,
                    new_state=new_logical.value,
                    cause_code=cause,
                    parent_event_ids=parents,
                    evidence={
                        "delivered_service": round(delivered, 6),
                        "physical_damage": round(st.physical_damage, 6),
                        "minimum_operational_service": asset.minimum_operational_service,
                    },
                )
                st.last_causal_event_id = state_ev.event_id
            else:
                st.logical_state = new_logical

            # Reset threshold tracking if supply recovered
            if not violations_by_asset.get(aid):
                st.last_threshold_event_id = None

        # 13 & 14. Record history & snapshot
        self.service_history.append(tick_delivered)
        if tick % self.snapshot_interval == 0 or tick == self.scenario.horizon_ticks - 1:
            self.snapshots.append(self._capture_snapshot(tick))

        return self.events[tick_start_idx:]

    def run(self) -> SimulationResult:
        """Execute full simulation over scenario.horizon_ticks."""
        for tick in range(self.scenario.horizon_ticks):
            self.step(tick)

        metrics = compute_run_metrics(
            assets=self.assets_sorted,
            scenario=self.scenario,
            tick_delivered_history=self.service_history,
            directly_damaged_assets=self.directly_damaged_assets,
            degraded_assets=self.degraded_assets,
            interventions=self.interventions,
        )

        self._emit(
            tick=max(0, self.scenario.horizon_ticks - 1),
            event_type=EventType.SIMULATION_COMPLETED,
            cause_code="horizon_reached",
            evidence={
                "normalized_weighted_service_loss": metrics.normalized_weighted_service_loss,
                "cascade_size": metrics.cascade_size,
                "recovery_time": metrics.recovery_time,
                "recovery_time_censored": metrics.recovery_time_censored,
            },
        )
        # Update final snapshot sequence
        if self.snapshots:
            self.snapshots[-1] = self._capture_snapshot(max(0, self.scenario.horizon_ticks - 1))

        return SimulationResult(
            manifest=self.manifest,
            events=self.events,
            snapshots=self.snapshots,
            metrics=metrics,
            final_state=self.states,
        )


def simulate(
    model: DistrictModel,
    scenario: Scenario,
    interventions: list[Intervention] | None = None,
    seed: int | None = None,
    run_id: str = "RUN-LOCAL",
    snapshot_interval: int = 1,
    uncertainty_draw_set_id: str | None = None,
) -> SimulationResult:
    """Convenience functional entrypoint for deterministic simulation."""
    sim = DeterministicSimulator(
        model=model,
        scenario=scenario,
        interventions=interventions,
        seed=seed,
        run_id=run_id,
        snapshot_interval=snapshot_interval,
        uncertainty_draw_set_id=uncertainty_draw_set_id,
    )
    return sim.run()
