"""Deterministic causal provenance traversal and structured explanation builder."""

from __future__ import annotations

from packages.domain import SimulationEvent


def build_causal_chain(
    events: list[SimulationEvent],
    target_asset_id: str | None = None,
    target_event_id: str | None = None,
) -> tuple[list[tuple[SimulationEvent, int]], list[str]]:
    """Trace parent_event_ids backward from a target event or asset's key failure event."""
    if not events:
        return [], []

    by_id: dict[str, SimulationEvent] = {ev.event_id: ev for ev in events}

    anchor: SimulationEvent | None = None
    if target_event_id and target_event_id in by_id:
        anchor = by_id[target_event_id]
    elif target_asset_id:
        asset_events = [ev for ev in events if ev.asset_id == target_asset_id]
        # Prefer first unavailability/degradation/service reduction event for root cause clarity
        for preferred in (
            "asset_unavailable",
            "asset_degraded",
            "service_reduction",
            "direct_damage",
        ):
            anchor = next((ev for ev in asset_events if ev.event_type == preferred), None)
            if anchor is not None:
                break
        if anchor is None and asset_events:
            anchor = asset_events[-1]

    if anchor is None:
        return [], []

    visited: set[str] = set()
    ordered_with_depth: list[tuple[SimulationEvent, int]] = []

    def _dfs(ev: SimulationEvent, depth: int) -> None:
        if ev.event_id in visited:
            return
        visited.add(ev.event_id)
        for pid in ev.parent_event_ids:
            parent = by_id.get(pid)
            if parent is not None:
                _dfs(parent, depth + 1)
        ordered_with_depth.append((ev, depth))

    _dfs(anchor, 0)
    # Order chronologically by sequence
    ordered_with_depth.sort(key=lambda item: item[0].sequence)

    sentences: list[str] = []
    for ev, _depth in ordered_with_depth:
        asset_label = ev.asset_id or "district"
        if ev.event_type == "hazard_exposure":
            intensity = ev.evidence.get("hazard_intensity", "?")
            sentences.append(
                f"At tick {ev.tick}, {asset_label} experienced synthetic "
                f"hazard intensity {intensity}."
            )
        elif ev.event_type == "direct_damage":
            dmg = ev.evidence.get("physical_damage", "?")
            sentences.append(
                f"At tick {ev.tick}, {asset_label} sustained direct physical damage ({dmg})."
            )
        elif ev.event_type == "dependency_threshold_crossed":
            src = ev.evidence.get("source_asset_id", "upstream")
            dep_type = ev.evidence.get("dependency_type", "service")
            sentences.append(
                f"At tick {ev.tick}, {asset_label} crossed its {dep_type} "
                f"dependency threshold from {src}."
            )
        elif ev.event_type == "backup_activated":
            inv = ev.evidence.get("remaining_inventory", "?")
            sentences.append(
                f"At tick {ev.tick}, {asset_label} activated synthetic backup "
                f"(remaining inventory {inv})."
            )
        elif ev.event_type == "backup_depleted":
            sentences.append(
                f"At tick {ev.tick}, {asset_label} exhausted its synthetic backup inventory."
            )
        elif ev.event_type in ("asset_degraded", "asset_unavailable", "service_reduction"):
            svc = ev.evidence.get("delivered_service", "?")
            sentences.append(
                f"At tick {ev.tick}, {asset_label} transitioned to {ev.new_state or ev.event_type} "
                f"(delivered service {svc}, cause: {ev.cause_code})."
            )
        elif ev.event_type in ("repair_completed", "access_restored", "asset_recovered"):
            sentences.append(
                f"At tick {ev.tick}, {asset_label} recorded {ev.event_type} ({ev.cause_code})."
            )

    return ordered_with_depth, sentences
