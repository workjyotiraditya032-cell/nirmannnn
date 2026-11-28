import { create } from "zustand";
import type { DependencyType, InterventionDTO } from "@aftershock/contracts";

export type DependencyLayerFilter = "all" | DependencyType;

interface UIState {
  activeProjectId: string;
  activeScenarioId: string;
  activeRunId: string | null;
  baselineRunId: string | null;
  interventionRunId: string | null;
  selectedAssetId: string | null;
  activeLayer: DependencyLayerFilter;
  stagedInterventions: InterventionDTO[];
  setActiveProjectId: (id: string) => void;
  setActiveScenarioId: (id: string) => void;
  setActiveRunId: (id: string | null) => void;
  setBaselineRunId: (id: string | null) => void;
  setInterventionRunId: (id: string | null) => void;
  setSelectedAssetId: (id: string | null) => void;
  setActiveLayer: (layer: DependencyLayerFilter) => void;
  setStagedInterventions: (items: InterventionDTO[]) => void;
}

export const useUIStore = create<UIState>((set) => ({
  activeProjectId: "DISTRICT-V1",
  activeScenarioId: "FLOOD-BASE-01",
  activeRunId: null,
  baselineRunId: null,
  interventionRunId: null,
  selectedAssetId: "H-01",
  activeLayer: "all",
  stagedInterventions: [],
  setActiveProjectId: (id) => set({ activeProjectId: id }),
  setActiveScenarioId: (id) => set({ activeScenarioId: id }),
  setActiveRunId: (id) => set({ activeRunId: id }),
  setBaselineRunId: (id) => set({ baselineRunId: id }),
  setInterventionRunId: (id) => set({ interventionRunId: id }),
  setSelectedAssetId: (id) => set({ selectedAssetId: id }),
  setActiveLayer: (layer) => set({ activeLayer: layer }),
  setStagedInterventions: (items) => set({ stagedInterventions: items })
}));
