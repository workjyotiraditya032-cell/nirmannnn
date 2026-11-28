"""Golden fixture and deterministic cascade tests."""

from __future__ import annotations

import json
from pathlib import Path

from packages.domain import LogicalState
from packages.graph import load_fixture_dir
from packages.simulation import canonical_events, simulate

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
GOLDEN_FILE = Path(__file__).resolve().parent / "district_mini_v1_events.json"


def test_district_mini_golden_cascade() -> None:
    model, scenario, _ = load_fixture_dir(FIXTURES_DIR / "district_mini_v1")
    result = simulate(model=model, scenario=scenario, seed=1, run_id="RUN-MINI-GOLDEN")

    event_types = [ev.event_type for ev in result.events]
    assert "hazard_exposure" in event_types
    assert "direct_damage" in event_types
    assert "asset_unavailable" in event_types
    assert "backup_activated" in event_types
    assert "backup_depleted" in event_types

    w01_events = [ev for ev in result.events if ev.asset_id == "W-01"]
    activated = next(ev for ev in w01_events if ev.event_type == "backup_activated")
    depleted = next(ev for ev in w01_events if ev.event_type == "backup_depleted")
    w01_unavail = next(
        ev for ev in w01_events if ev.event_type in ("asset_unavailable", "asset_degraded")
    )
    assert depleted.tick > activated.tick
    assert w01_unavail.tick >= depleted.tick

    h01_events = [ev for ev in result.events if ev.asset_id == "H-01"]
    assert any(
        ev.event_type in ("asset_unavailable", "asset_degraded", "service_reduction")
        for ev in h01_events
    )
    assert result.final_state["H-01"].logical_state in (
        LogicalState.DEGRADED,
        LogicalState.UNAVAILABLE,
    )

    # Check against stored canonical golden file if present, or verify structure
    canonical = canonical_events(result.events)
    if GOLDEN_FILE.exists():
        expected = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
        assert canonical == expected
    else:
        GOLDEN_FILE.write_text(json.dumps(canonical, indent=2), encoding="utf-8")


def test_run_is_deterministic_for_seed() -> None:
    model, scenario, _ = load_fixture_dir(FIXTURES_DIR / "district_v1")
    a = simulate(model=model, scenario=scenario, seed=731, run_id="RUN-A")
    b = simulate(model=model, scenario=scenario, seed=731, run_id="RUN-B")

    assert canonical_events(a.events) == canonical_events(b.events)
    assert a.metrics == b.metrics
