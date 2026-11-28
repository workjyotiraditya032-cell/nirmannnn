import type {
  AssetDTO,
  LogicalState,
  SimulationEventDTO,
  SnapshotDTO
} from "@aftershock/contracts";

export interface AssetRuntime {
  assetId: string;
  deliveredService: number;
  physicalDamage: number;
  backupRemaining: number;
  state: LogicalState;
}

export interface RunState {
  sequence: number;
  tick: number;
  completed: boolean;
  assets: Record<string, AssetRuntime>;
}

export function createInitialRunState(assets: AssetDTO[]): RunState {
  const mapped: Record<string, AssetRuntime> = {};
  for (const a of assets) {
    mapped[a.asset_id] = {
      assetId: a.asset_id,
      deliveredService: a.delivered_service_fraction,
      physicalDamage: a.physical_damage,
      backupRemaining: a.backup.reduce((acc, b) => acc + b.remaining_inventory, 0),
      state: a.logical_state
    };
  }
  return {
    sequence: 0,
    tick: 0,
    completed: false,
    assets: mapped
  };
}

export function applySnapshotToRunState(state: RunState, snapshot: SnapshotDTO): RunState {
  const nextAssets: Record<string, AssetRuntime> = { ...state.assets };
  for (const [assetId, snap] of Object.entries(snapshot.assets)) {
    nextAssets[assetId] = {
      assetId,
      deliveredService: snap.delivered_service_fraction,
      physicalDamage: snap.physical_damage,
      backupRemaining: snap.backup_remaining,
      state: snap.logical_state
    };
  }
  return {
    ...state,
    sequence: Math.max(state.sequence, snapshot.sequence),
    tick: Math.max(state.tick, snapshot.tick),
    assets: nextAssets
  };
}

export function applySimulationEvent(state: RunState, event: SimulationEventDTO): RunState {
  if (event.sequence <= state.sequence) {
    return state;
  }

  const completed = state.completed || event.event_type === "simulation_completed";

  if (!event.asset_id) {
    return {
      ...state,
      sequence: event.sequence,
      tick: event.tick,
      completed
    };
  }

  const current: AssetRuntime = state.assets[event.asset_id] ?? {
    assetId: event.asset_id,
    deliveredService: 1.0,
    physicalDamage: 0.0,
    backupRemaining: 0.0,
    state: "operational"
  };

  const ev = event.evidence ?? {};
  const nextDelivered =
    typeof ev.delivered_service === "number" ? ev.delivered_service : current.deliveredService;
  const nextDamage =
    typeof ev.physical_damage === "number" ? ev.physical_damage : current.physicalDamage;
  const nextBackup =
    typeof ev.remaining_inventory === "number" ? ev.remaining_inventory : current.backupRemaining;

  const validStates: LogicalState[] = [
    "operational",
    "degraded",
    "unavailable",
    "repairing",
    "recovered"
  ];
  const nextLogical =
    event.new_state && validStates.includes(event.new_state as LogicalState)
      ? (event.new_state as LogicalState)
      : current.state;

  return {
    ...state,
    sequence: event.sequence,
    tick: event.tick,
    completed,
    assets: {
      ...state.assets,
      [event.asset_id]: {
        ...current,
        deliveredService: nextDelivered,
        physicalDamage: nextDamage,
        backupRemaining: nextBackup,
        state: nextLogical
      }
    }
  };
}
