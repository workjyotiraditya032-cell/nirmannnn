import { describe, expect, it } from "vitest";
import {
  applySimulationEvent,
  createInitialRunState
} from "./eventReducer";

describe("simulation event reducer", () => {
  it("updates the asset state deterministically from backend event", () => {
    const initial = createInitialRunState([
      {
        asset_id: "W-01",
        asset_type: "water_pump",
        name: "Pump North",
        position: { x: 28, y: 16, z: 0 },
        physical_damage: 0,
        nominal_capacity: 1,
        intrinsic_capacity_fraction: 1,
        delivered_service_fraction: 1,
        minimum_operational_service: 0.6,
        criticality_weight: 6,
        critical_service: true,
        vulnerability_scale: 1,
        resistance_threshold: 0.2,
        backup: [],
        logical_state: "operational"
      }
    ]);

    const next = applySimulationEvent(initial, {
      schema_version: "1.0",
      event_id: "R1:EV-0002",
      run_id: "R1",
      sequence: 2,
      tick: 3,
      event_type: "asset_degraded",
      asset_id: "W-01",
      dependency_id: null,
      previous_state: "operational",
      new_state: "degraded",
      cause_code: "service_below_operational_minimum",
      parent_event_ids: [],
      evidence: { delivered_service: 0.35 }
    });

    expect(next.assets["W-01"].state).toBe("degraded");
    expect(next.assets["W-01"].deliveredService).toBe(0.35);
    expect(next.sequence).toBe(2);
    expect(next.tick).toBe(3);
  });
});
