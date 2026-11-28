import { useEffect, useMemo, useRef, useState } from "react";
import * as Cesium from "cesium";
import type {
  AssetDTO,
  DependencyDTO,
  FloodSourceDTO,
  LogicalState
} from "@aftershock/contracts";
import type { AssetRuntime } from "../state/eventReducer";
import type { DependencyLayerFilter } from "../state/uiStore";

// ─── Coordinate helpers ───────────────────────────────────────────────────────
const ANCHOR_LON = -122.396;
const ANCHOR_LAT = 37.791;
const UNIT_SCALE_METERS = 22.0;

function toLonLat(x: number, y: number): [number, number] {
  const metersPerDegLat = 111320.0;
  const metersPerDegLon = 111320.0 * Math.cos((ANCHOR_LAT * Math.PI) / 180.0);
  return [
    ANCHOR_LON + (x * UNIT_SCALE_METERS) / metersPerDegLon,
    ANCHOR_LAT + (y * UNIT_SCALE_METERS) / metersPerDegLat
  ];
}

// ─── Temporal helpers ─────────────────────────────────────────────────────────
function temporalFactor(src: FloodSourceDTO, tick: number, hazardType: string): number {
  if (tick < src.start_tick || tick > src.end_tick) return 0.0;
  if (tick === src.peak_tick) return 1.0;
  if (hazardType === "synthetic_earthquake") {
    if (tick < src.peak_tick) {
      const span = Math.max(1, src.peak_tick - src.start_tick);
      return 0.4 + 0.6 * ((tick - src.start_tick) / span);
    }
    const decay = Math.exp(-0.35 * (tick - src.peak_tick));
    const aftershock = tick === src.peak_tick + 6 ? 0.5 : 0.0;
    return Math.min(1.0, Math.max(decay, aftershock));
  }
  if (hazardType === "synthetic_wildfire") {
    if (tick < src.peak_tick) {
      const span = Math.max(1, src.peak_tick - src.start_tick);
      return (tick - src.start_tick) / span;
    }
    const span = Math.max(1, src.end_tick - src.peak_tick);
    return Math.min(1.0, 0.35 + 0.65 * ((src.end_tick - tick) / span));
  }
  if (tick < src.peak_tick) {
    const span = Math.max(1, src.peak_tick - src.start_tick);
    return (tick - src.start_tick) / span;
  }
  const span = Math.max(1, src.end_tick - src.peak_tick);
  return Math.max(0.0, (src.end_tick - tick) / span);
}

function sourceCenterAtTick(src: FloodSourceDTO, tick: number): [number, number] {
  if (
    src.end_center_x === null ||
    src.end_center_x === undefined ||
    src.end_center_y === null ||
    src.end_center_y === undefined
  ) {
    return [src.center_x, src.center_y];
  }
  if (tick <= src.start_tick) return [src.center_x, src.center_y];
  if (tick >= src.end_tick) return [src.end_center_x, src.end_center_y];
  const u = (tick - src.start_tick) / Math.max(1, src.end_tick - src.start_tick);
  return [
    src.center_x + u * (src.end_center_x - src.center_x),
    src.center_y + u * (src.end_center_y - src.center_y)
  ];
}

function effectiveRadiusAtTick(src: FloodSourceDTO, tick: number, hazardType: string): number {
  if (hazardType === "synthetic_wildfire") {
    const u = Math.max(
      0,
      Math.min(1, (tick - src.start_tick) / Math.max(1, src.end_tick - src.start_tick))
    );
    return src.radius * (0.25 + 0.75 * u);
  }
  return src.radius;
}

// ─── Visual constants ─────────────────────────────────────────────────────────
const STATE_HEX: Record<LogicalState, string> = {
  operational: "#22c55e",
  degraded: "#f59e0b",
  unavailable: "#ef4444",
  repairing: "#a855f7",
  recovered: "#06b6d4"
};

const FRIENDLY_STATE: Record<LogicalState, string> = {
  operational: "OK",
  degraded: "LOW",
  unavailable: "OFF",
  repairing: "FIXING",
  recovered: "FIXED"
};

const DEP_HEX: Record<string, string> = {
  electricity: "#facc15",
  water: "#38bdf8",
  access: "#fb923c",
  communication: "#c084fc"
};

const HAZARD_THEME: Record<string, { primary: string; ring: string; label: string }> = {
  synthetic_flood: { primary: "#0284c7", ring: "#38bdf8", label: "FLOOD SURGE" },
  synthetic_earthquake: { primary: "#d97706", ring: "#fbbf24", label: "SEISMIC SHOCKWAVE" },
  synthetic_cyclone: { primary: "#6366f1", ring: "#a5b4fc", label: "CYCLONE VORTEX" },
  synthetic_wildfire: { primary: "#dc2626", ring: "#fb923c", label: "WILDFIRE FRONT" },
  synthetic_cyber_blackout: { primary: "#9333ea", ring: "#e879f9", label: "GRID/CYBER FAULT" }
};

const MODEL_URI_BY_TYPE: Record<string, string> = {
  power_substation: "/models/power_substation.glb",
  water_pump: "/models/water_pump.glb",
  hospital: "/models/hospital.glb",
  telecom_tower: "/models/telecom_tower.glb",
  road_segment: "/models/road_segment.glb",
  coordination_node: "/models/coordination_node.glb",
  demand_node: "/models/demand_node.glb"
};

// ─── Procedural city fallback (used when OSM tiles unavailable) ───────────────
const BUILDING_PALETTE = [
  "#64748b", "#475569", "#94a3b8", "#3b5b7d",
  "#4f6d8a", "#78879a", "#a3b1c2", "#334155",
  "#5b7fa6", "#6b8fa0", "#8ea8c0"
];

interface CityBuildingPart {
  id: string;
  cx: number; cy: number;
  w: number; d: number;
  baseHeight: number; height: number;
  baseColorHex: string;
}

const ROAD_SEGMENTS: Array<{ x0: number; y0: number; x1: number; y1: number; width: number }> = [
  { x0: -42, y0: 0, x1: 42, y1: 0, width: 10 },
  { x0: -42, y0: 12, x1: 42, y1: 12, width: 8 },
  { x0: -42, y0: -10, x1: 42, y1: -10, width: 8 },
  { x0: -42, y0: 24, x1: 42, y1: 24, width: 7 },
  { x0: -42, y0: -28, x1: 42, y1: -28, width: 7 },
  { x0: 0, y0: -38, x1: 0, y1: 38, width: 10 },
  { x0: -16, y0: -38, x1: -16, y1: 38, width: 8 },
  { x0: 16, y0: -38, x1: 16, y1: 38, width: 8 },
  { x0: -30, y0: -38, x1: -30, y1: 38, width: 7 },
  { x0: 30, y0: -38, x1: 30, y1: 38, width: 7 }
];

function generateRealisticCitySkyline(assets: AssetDTO[]): CityBuildingPart[] {
  const parts: CityBuildingPart[] = [];
  let idx = 0;

  const blockXs = [-36, -23, -8, 8, 23, 36];
  const blockYs = [-34, -15, -5, 6, 18, 31];

  const isNearLandmark = (x: number, y: number): boolean => {
    for (const a of assets) {
      if (a.asset_type === "demand_node") continue;
      if (Math.hypot(a.position.x - x, a.position.y - y) < 4.5) return true;
    }
    return false;
  };

  for (const bx of blockXs) {
    for (const by of blockYs) {
      if (by >= -23 && by <= -17) continue; // river
      if ((bx === -8 && by === 18) || (bx === 23 && by === -5)) continue; // parks

      const subOffsets: Array<[number, number]> = [
        [-2.4, -1.8], [2.4, -1.8], [-2.4, 1.8], [2.4, 1.8]
      ];

      for (const [ox, oy] of subOffsets) {
        const cx = bx + ox;
        const cy = by + oy;
        if (isNearLandmark(cx, cy)) continue;

        idx += 1;
        const h1 = Math.abs(Math.sin(idx * 12.9898 + cx * 78.233 + cy * 37.719) * 43758.5453);
        const frac = h1 - Math.floor(h1);

        if (frac < 0.22) continue;

        const distCore = Math.hypot(cx, cy);
        const isDowntown = distCore < 20;
        const paletteHex = BUILDING_PALETTE[idx % BUILDING_PALETTE.length];
        const w = 2.0 + frac * 1.4;
        const d = 1.8 + (1 - frac) * 1.3;
        const mainH = isDowntown ? 24 + frac * 72 : 10 + frac * 28;

        parts.push({ id: `__bldg_${idx}_base`, cx, cy, w, d, baseHeight: 0, height: mainH, baseColorHex: paletteHex });

        if (mainH > 32) {
          parts.push({
            id: `__bldg_${idx}_top`,
            cx: cx + (frac - 0.5) * 0.3,
            cy: cy + (0.5 - frac) * 0.3,
            w: w * 0.65, d: d * 0.65,
            baseHeight: mainH, height: mainH + 10 + frac * 18,
            baseColorHex: "#93c5fd"
          });
        }
      }
    }
  }
  return parts;
}

// ─── Heatmap canvas painter ───────────────────────────────────────────────────
function paintHeatmapCanvas(
  canvas: HTMLCanvasElement,
  floodSources: FloodSourceDTO[],
  assets: AssetDTO[],
  runtimeAssets: Record<string, AssetRuntime>,
  currentTick: number,
  hazardType: string
): void {
  const size = canvas.width;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  ctx.clearRect(0, 0, size, size);
  if (currentTick === 0 && floodSources.length === 0) return;

  const toPx = (wx: number, wy: number): [number, number] => [
    ((wx + 45) / 90) * size,
    ((45 - wy) / 90) * size
  ];

  for (const src of floodSources) {
    const tf = temporalFactor(src, currentTick, hazardType);
    const activeFactor = currentTick === 0 ? 0.25 : tf;
    if (activeFactor <= 0.02) continue;

    const [cx, cy] = sourceCenterAtTick(src, currentTick);
    const effR = effectiveRadiusAtTick(src, currentTick, hazardType);
    const [px, py] = toPx(cx, cy);
    const rPx = Math.max(8, (effR / 90) * size);
    const grad = ctx.createRadialGradient(px, py, 2, px, py, rPx);

    const alpha = Math.min(0.78, 0.22 + activeFactor * 0.55);
    if (hazardType === "synthetic_flood") {
      grad.addColorStop(0, `rgba(14,165,233,${alpha})`);
      grad.addColorStop(0.4, `rgba(56,189,248,${alpha * 0.8})`);
      grad.addColorStop(0.75, `rgba(6,182,212,${alpha * 0.5})`);
      grad.addColorStop(1, "rgba(2,132,199,0)");
    } else if (hazardType === "synthetic_wildfire") {
      grad.addColorStop(0, `rgba(239,68,68,${alpha})`);
      grad.addColorStop(0.4, `rgba(249,115,22,${alpha * 0.8})`);
      grad.addColorStop(0.8, `rgba(234,179,8,${alpha * 0.45})`);
      grad.addColorStop(1, "rgba(0,0,0,0)");
    } else if (hazardType === "synthetic_cyber_blackout") {
      grad.addColorStop(0, `rgba(192,132,252,${alpha})`);
      grad.addColorStop(0.5, `rgba(147,51,234,${alpha * 0.7})`);
      grad.addColorStop(1, "rgba(0,0,0,0)");
    } else if (hazardType === "synthetic_earthquake") {
      grad.addColorStop(0, `rgba(234,179,8,${alpha})`);
      grad.addColorStop(0.4, `rgba(239,68,68,${alpha * 0.7})`);
      grad.addColorStop(0.75, `rgba(249,115,22,${alpha * 0.4})`);
      grad.addColorStop(1, "rgba(0,0,0,0)");
    } else {
      grad.addColorStop(0, `rgba(99,102,241,${alpha})`);
      grad.addColorStop(0.4, `rgba(165,180,252,${alpha * 0.7})`);
      grad.addColorStop(1, "rgba(0,0,0,0)");
    }
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(px, py, rPx, 0, Math.PI * 2);
    ctx.fill();
  }

  // Asset stress spots
  for (const a of assets) {
    const rt = runtimeAssets[a.asset_id];
    if (!rt) continue;
    const stress = Math.max(rt.physicalDamage, 1 - rt.deliveredService);
    if (stress <= 0.15) continue;
    const [px, py] = toPx(a.position.x, a.position.y);
    const rPx = 12 + stress * 15;
    const grad = ctx.createRadialGradient(px, py, 1, px, py, rPx);
    grad.addColorStop(0, `rgba(239,68,68,${Math.min(0.85, stress)})`);
    grad.addColorStop(0.5, `rgba(245,158,11,${stress * 0.48})`);
    grad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(px, py, rPx, 0, Math.PI * 2);
    ctx.fill();
  }
}

// ─── Component exports / props ────────────────────────────────────────────────
export interface CityLayerVisibility {
  buildings: boolean;
  heatmap: boolean;
  roads: boolean;
}

export function CesiumDigitalTwin({
  assets,
  dependencies,
  runtimeAssets,
  floodSources,
  hazardType = "synthetic_flood",
  currentTick,
  isRunning = false,
  activeLayer,
  selectedAssetId,
  onSelectAsset,
  layerVisibility = { buildings: true, heatmap: true, roads: true },
  basemapMode = "satellite",
  height = "100%"
}: {
  assets: AssetDTO[];
  dependencies: DependencyDTO[];
  runtimeAssets: Record<string, AssetRuntime>;
  floodSources: FloodSourceDTO[];
  hazardType?: string;
  currentTick: number;
  isRunning?: boolean;
  activeLayer: DependencyLayerFilter;
  selectedAssetId: string | null;
  onSelectAsset: (assetId: string) => void;
  layerVisibility?: CityLayerVisibility;
  basemapMode?: "satellite" | "osm" | "grid";
  height?: string | number;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const creditRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const buildingPrimRef = useRef<Cesium.Primitive | null>(null);
  const pulseCollectionRef = useRef<Cesium.PointPrimitiveCollection | null>(null);
  const envParticleCollectionRef = useRef<Cesium.PointPrimitiveCollection | null>(null);

  // Animated wave ellipses stored as plain primitives so we control them directly
  const waveEntitiesRef = useRef<
    Array<{
      zoneEnt: Cesium.Entity;
      waveEnt: Cesium.Entity;
      src: FloodSourceDTO;
      theme: { primary: string; ring: string; label: string };
    }>
  >([]);

  const pulseMetaRef = useRef<
    Array<{
      point: Cesium.PointPrimitive;
      sLon: number; sLat: number;
      tLon: number; tLat: number;
      sourceAssetId: string;
      depType: string;
      phase: number;
    }>
  >([]);

  const envParticlesRef = useRef<
    Array<{
      point: Cesium.PointPrimitive;
      roadIdx: number;
      uOffset: number;
      lateralOffset: number;
      altSeed: number;
      speed: number;
    }>
  >([]);

  const heatmapCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const [webglError, setWebglError] = useState<string | null>(null);

  const cityBuildings = useMemo(() => generateRealisticCitySkyline(assets), [assets]);

  // Live ref to avoid stale closures in preUpdate
  const liveRef = useRef({
    runtimeAssets, currentTick, isRunning, hazardType, floodSources, selectedAssetId, activeLayer, layerVisibility
  });
  liveRef.current = { runtimeAssets, currentTick, isRunning, hazardType, floodSources, selectedAssetId, activeLayer, layerVisibility };

  const assetMap = useMemo(() => {
    const m = new Map<string, AssetDTO>();
    for (const a of assets) m.set(a.asset_id, a);
    return m;
  }, [assets]);

  const onSelectRef = useRef(onSelectAsset);
  onSelectRef.current = onSelectAsset;

  // ── 1. Initialize Cesium Viewer ───────────────────────────────────────────
  useEffect(() => {
    if (!containerRef.current) return;
    let viewer: Cesium.Viewer | null = null;
    try {
      (window as unknown as { CESIUM_BASE_URL?: string }).CESIUM_BASE_URL = "/cesium";
      Cesium.Ion.defaultAccessToken = "";

      viewer = new Cesium.Viewer(containerRef.current, {
        animation: false,
        timeline: false,
        baseLayerPicker: false,
        baseLayer: false,
        geocoder: false,
        homeButton: false,
        sceneModePicker: false,
        navigationHelpButton: false,
        infoBox: false,
        selectionIndicator: false,
        fullscreenButton: false,
        skyBox: false,
        shadows: false,
        shouldAnimate: true,
        useBrowserRecommendedResolution: true,
        creditContainer: creditRef.current ?? undefined
      });

      if (viewer.scene.sun) viewer.scene.sun.show = false;
      if (viewer.scene.moon) viewer.scene.moon.show = false;

      // Late afternoon golden light for crisp building shadows
      viewer.clock.currentTime = Cesium.JulianDate.fromIso8601("2026-06-15T22:30:00Z");

      // --- Basemap ---
      if (basemapMode === "satellite") {
        const esri = new Cesium.UrlTemplateImageryProvider({
          url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
          maximumLevel: 19,
          credit: "Esri World Imagery"
        });
        esri.errorEvent.addEventListener(() => {});
        viewer.imageryLayers.addImageryProvider(esri);

        // Add OSM road labels overlay on top of satellite
        const osmLabels = new Cesium.UrlTemplateImageryProvider({
          url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
          maximumLevel: 19,
          credit: "OpenStreetMap"
        });
        osmLabels.errorEvent.addEventListener(() => {});
        const labelsLayer = viewer.imageryLayers.addImageryProvider(osmLabels);
        labelsLayer.alpha = 0.18; // subtle road/label overlay
      } else if (basemapMode === "osm") {
        const osm = new Cesium.UrlTemplateImageryProvider({
          url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
          maximumLevel: 19,
          credit: "OpenStreetMap"
        });
        osm.errorEvent.addEventListener(() => {});
        viewer.imageryLayers.addImageryProvider(osm);
      }

      viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString("#0b1324");
      viewer.scene.backgroundColor = Cesium.Color.fromCssColorString("#050914");
      viewer.scene.globe.enableLighting = true;
      viewer.scene.globe.depthTestAgainstTerrain = false;
      if (viewer.scene.skyAtmosphere) viewer.scene.skyAtmosphere.show = true;

      // ── GPU particle collections ──
      const pulseColl = viewer.scene.primitives.add(new Cesium.PointPrimitiveCollection());
      pulseCollectionRef.current = pulseColl;

      const envColl = viewer.scene.primitives.add(new Cesium.PointPrimitiveCollection());
      envParticleCollectionRef.current = envColl;
      const envMeta: typeof envParticlesRef.current = [];
      for (let i = 0; i < 320; i++) {
        const pt = envColl.add({
          position: Cesium.Cartesian3.fromDegrees(ANCHOR_LON, ANCHOR_LAT, 3.0),
          color: Cesium.Color.CYAN,
          pixelSize: 5,
          show: false
        });
        envMeta.push({
          point: pt,
          roadIdx: i % ROAD_SEGMENTS.length,
          uOffset: (i * 0.037) % 1,
          lateralOffset: (((i * 17) % 11) - 5) * 0.35,
          altSeed: ((i * 29) % 100) / 100,
          speed: 0.14 + ((i % 5) * 0.03)
        });
      }
      envParticlesRef.current = envMeta;

      // ── preUpdate animation loop (60fps, no geometry rebuild) ──
      const removePreUpdate = viewer.scene.preUpdate.addEventListener((_scene, time) => {
        const sec = time ? time.secondsOfDay : performance.now() * 0.001;
        const live = liveRef.current;

        // 1. Utility flow packets
        for (const meta of pulseMetaRef.current) {
          const rt = live.runtimeAssets[meta.sourceAssetId];
          const down = rt && rt.state === "unavailable";
          const degraded = rt && rt.state === "degraded";
          const isLayerVisible = live.activeLayer === "all" || meta.depType === live.activeLayer;
          meta.point.show = isLayerVisible;
          if (!isLayerVisible) continue;
          if (down) {
            meta.point.color = Cesium.Color.RED;
            meta.point.pixelSize = 7;
            meta.point.position = Cesium.Cartesian3.fromDegrees(meta.sLon, meta.sLat, 36);
          } else {
            const speed = degraded ? 0.25 : 0.65;
            const u = (sec * speed + meta.phase) % 1;
            const lon = meta.sLon + u * (meta.tLon - meta.sLon);
            const lat = meta.sLat + u * (meta.tLat - meta.sLat);
            meta.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 36);
            meta.point.pixelSize = 6.5;
            meta.point.color = Cesium.Color.fromCssColorString(
              degraded ? "#f59e0b" : DEP_HEX[meta.depType] ?? "#ffffff"
            );
          }
        }

        // 2. Wave ring animation (safe, no CallbackProperty on ellipse radii)
        for (const we of waveEntitiesRef.current) {
          const { src, theme } = we;
          const live2 = liveRef.current;
          const effR = effectiveRadiusAtTick(src, live2.currentTick, live2.hazardType) * UNIT_SCALE_METERS;
          const tf = temporalFactor(src, live2.currentTick, live2.hazardType);

          // Update hazard zone (stable, no crash — always minor+1 = major)
          const zoneR = Math.max(60, effR);
          if (we.zoneEnt.ellipse) {
            we.zoneEnt.ellipse.semiMinorAxis = new Cesium.ConstantProperty(zoneR);
            we.zoneEnt.ellipse.semiMajorAxis = new Cesium.ConstantProperty(zoneR + 1);
            const extH = live2.hazardType === "synthetic_flood" ? 2.2 + tf * 10.0
              : live2.hazardType === "synthetic_wildfire" ? 2.2 + tf * 16.0
              : live2.hazardType === "synthetic_cyclone" ? 2.2 + tf * 38.0
              : 2.5;
            we.zoneEnt.ellipse.extrudedHeight = new Cesium.ConstantProperty(extH);
            const alpha = live2.currentTick === 0 ? 0.08 : Math.min(0.45, 0.08 + tf * 0.36);
            we.zoneEnt.ellipse.material = new Cesium.ColorMaterialProperty(
              Cesium.Color.fromCssColorString(theme.primary).withAlpha(alpha)
            );
          }

          // Update expanding wave ring (safe range guaranteed)
          const speed = live2.hazardType === "synthetic_earthquake" ? 1.4 : 0.7;
          const pulse = (sec * speed) % 1;
          const waveR = Math.max(50, effR * (live2.currentTick > 0 && tf > 0 ? 0.15 + 0.95 * pulse : 0.9));
          if (we.waveEnt.ellipse) {
            we.waveEnt.ellipse.semiMinorAxis = new Cesium.ConstantProperty(waveR);
            we.waveEnt.ellipse.semiMajorAxis = new Cesium.ConstantProperty(waveR + 1);
            const waveAlpha = live2.currentTick === 0 ? 0.08 : Math.max(0.03, tf * 0.28 * (1 - pulse));
            we.waveEnt.ellipse.material = new Cesium.ColorMaterialProperty(
              Cesium.Color.fromCssColorString(theme.ring).withAlpha(waveAlpha)
            );
          }

          // Update label
          if (we.waveEnt.label) {
            we.waveEnt.label.text = new Cesium.ConstantProperty(
              `${theme.label} • Intensity ${(src.peak_intensity * Math.max(0.1, tf)).toFixed(2)} (Min ${live2.currentTick})`
            );
          }

          // Move cyclone center with storm track
          if (we.zoneEnt.position) {
            const [cx, cy] = sourceCenterAtTick(src, live2.currentTick);
            const [lon, lat] = toLonLat(cx, cy);
            we.zoneEnt.position = new Cesium.ConstantPositionProperty(
              Cesium.Cartesian3.fromDegrees(lon, lat, 2.5)
            );
            we.waveEnt.position = new Cesium.ConstantPositionProperty(
              Cesium.Cartesian3.fromDegrees(lon, lat, 5.0)
            );
          }
        }

        // 3. Environmental disaster particles
        const src0 = live.floodSources[0];
        const tf = src0 ? temporalFactor(src0, live.currentTick, live.hazardType) : 0;
        const showEnv = live.currentTick > 0 && tf > 0.05;
        const [srcX, srcY] = src0 ? sourceCenterAtTick(src0, live.currentTick) : [0, 0];
        const effR = src0 ? effectiveRadiusAtTick(src0, live.currentTick, live.hazardType) : 25;

        for (const ep of envParticlesRef.current) {
          if (!showEnv) { ep.point.show = false; continue; }

          if (live.hazardType === "synthetic_flood") {
            // Water rushes outward from epicenter along road corridors
            const road = ROAD_SEGMENTS[ep.roadIdx];
            const u = (sec * ep.speed + ep.uOffset) % 1;
            const rx = road.x0 + u * (road.x1 - road.x0) + (road.y0 === road.y1 ? 0 : ep.lateralOffset);
            const ry = road.y0 + u * (road.y1 - road.y0) + (road.x0 === road.x1 ? 0 : ep.lateralOffset);
            const dist = Math.hypot(rx - srcX, ry - srcY);
            if (dist > effR * 1.3) { ep.point.show = false; continue; }
            ep.point.show = true;
            const [lon, lat] = toLonLat(rx, ry);
            ep.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 3.5 + tf * 5.0);
            ep.point.pixelSize = 5 + tf * 4;
            ep.point.color = Cesium.Color.fromCssColorString(
              ep.altSeed > 0.6 ? "#e0f2fe" : "#38bdf8"
            ).withAlpha(Math.min(0.95, 0.4 + tf * 0.55));
          } else if (live.hazardType === "synthetic_cyclone") {
            // Swirling spiral wind streaks around moving storm eye
            const angle = sec * (2.5 + ep.speed * 4) + ep.uOffset * Math.PI * 2;
            const rUnits = (0.15 + 0.9 * ep.altSeed) * effR;
            const wx = srcX + Math.cos(angle) * rUnits;
            const wy = srcY + Math.sin(angle) * rUnits;
            ep.point.show = true;
            const [lon, lat] = toLonLat(wx, wy);
            ep.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 18 + ep.altSeed * 65);
            ep.point.pixelSize = 5.5;
            ep.point.color = Cesium.Color.fromCssColorString("#cbd5e1").withAlpha(0.72);
          } else if (live.hazardType === "synthetic_wildfire") {
            // Rising glowing embers & smoke above burning area
            const angle = ep.uOffset * Math.PI * 2;
            const rUnits = ep.altSeed * effR;
            const wx = srcX + Math.cos(angle) * rUnits;
            const wy = srcY + Math.sin(angle) * rUnits;
            const rise = (sec * 0.45 + ep.uOffset) % 1;
            ep.point.show = true;
            const [lon, lat] = toLonLat(wx, wy);
            ep.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 6 + rise * 90);
            ep.point.pixelSize = rise < 0.45 ? 7 : 9;
            ep.point.color = Cesium.Color.fromCssColorString(
              rise < 0.4 ? "#fb923c" : rise < 0.7 ? "#ef4444" : "#64748b"
            ).withAlpha(1 - rise * 0.75);
          } else if (live.hazardType === "synthetic_earthquake") {
            // Fast outward radial seismic shockwave particles
            const waveU = (sec * 1.1 + ep.altSeed * 0.5) % 1;
            const angle = ep.uOffset * Math.PI * 2;
            const wx = srcX + Math.cos(angle) * waveU * effR;
            const wy = srcY + Math.sin(angle) * waveU * effR;
            ep.point.show = true;
            const [lon, lat] = toLonLat(wx, wy);
            ep.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 4);
            ep.point.pixelSize = 5;
            ep.point.color = Cesium.Color.fromCssColorString("#fbbf24").withAlpha(1 - waveU);
          } else {
            // Cyber/grid fault sparks along power corridors
            const road = ROAD_SEGMENTS[ep.roadIdx];
            const u = (sec * 0.9 + ep.uOffset) % 1;
            const rx = road.x0 + u * (road.x1 - road.x0);
            const ry = road.y0 + u * (road.y1 - road.y0);
            ep.point.show = true;
            const [lon, lat] = toLonLat(rx, ry);
            ep.point.position = Cesium.Cartesian3.fromDegrees(lon, lat, 28);
            ep.point.pixelSize = 5.5;
            ep.point.color = Cesium.Color.fromCssColorString("#e879f9").withAlpha(0.85);
          }
        }
      });

      const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
      handler.setInputAction((click: { position: Cesium.Cartesian2 }) => {
        if (!viewer) return;
        const picked = viewer.scene.pick(click.position);
        if (Cesium.defined(picked) && picked.id && typeof picked.id.id === "string") {
          const pickedId = picked.id.id as string;
          if (!pickedId.startsWith("__")) onSelectRef.current(pickedId);
        }
      }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

      // Initial camera view — 45° oblique for a dramatic city perspective
      viewer.camera.setView({
        destination: Cesium.Cartesian3.fromDegrees(ANCHOR_LON - 0.002, ANCHOR_LAT - 0.012, 700),
        orientation: {
          heading: Cesium.Math.toRadians(15),
          pitch: Cesium.Math.toRadians(-38),
          roll: 0
        }
      });

      viewerRef.current = viewer;

      return () => {
        removePreUpdate();
        handler.destroy();
        buildingPrimRef.current = null;
        pulseCollectionRef.current = null;
        envParticleCollectionRef.current = null;
        pulseMetaRef.current = [];
        envParticlesRef.current = [];
        waveEntitiesRef.current = [];
        if (viewer && !viewer.isDestroyed()) viewer.destroy();
        viewerRef.current = null;
      };
    } catch (err) {
      setWebglError(err instanceof Error ? err.message : "Cesium WebGL initialization error");
      return undefined;
    }
  }, [basemapMode]);

  // ── 2. Build batched realistic architectural skyline ───────────────────────
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    if (buildingPrimRef.current) {
      viewer.scene.primitives.remove(buildingPrimRef.current);
      buildingPrimRef.current = null;
    }

    const instances: Cesium.GeometryInstance[] = cityBuildings.map((b) => {
      const [wLon, sLat] = toLonLat(b.cx - b.w / 2, b.cy - b.d / 2);
      const [eLon, nLat] = toLonLat(b.cx + b.w / 2, b.cy + b.d / 2);
      return new Cesium.GeometryInstance({
        id: b.id,
        geometry: new Cesium.PolygonGeometry({
          polygonHierarchy: new Cesium.PolygonHierarchy(
            Cesium.Cartesian3.fromDegreesArray([wLon, sLat, eLon, sLat, eLon, nLat, wLon, nLat])
          ),
          height: b.baseHeight,
          extrudedHeight: b.height
        }),
        attributes: {
          color: Cesium.ColorGeometryInstanceAttribute.fromColor(
            Cesium.Color.fromCssColorString(b.baseColorHex).withAlpha(0.97)
          )
        }
      });
    });

    const buildingPrim = new Cesium.Primitive({
      geometryInstances: instances,
      appearance: new Cesium.PerInstanceColorAppearance({ flat: false, translucent: false }),
      asynchronous: false
    });
    buildingPrim.show = layerVisibility.buildings;
    viewer.scene.primitives.add(buildingPrim);
    buildingPrimRef.current = buildingPrim;
  }, [cityBuildings, basemapMode, layerVisibility.buildings]);

  useEffect(() => {
    if (buildingPrimRef.current) buildingPrimRef.current.show = layerVisibility.buildings;
  }, [layerVisibility.buildings]);

  // ── 3. Persistent entities: river, parks, roads, heatmap, wave, deps, landmarks ──
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    viewer.entities.removeAll();
    waveEntitiesRef.current = [];
    if (pulseCollectionRef.current) {
      pulseCollectionRef.current.removeAll();
      pulseMetaRef.current = [];
    }

    // River corridor
    const riverPoints: Array<[number, number]> = [
      [-45, -17], [-22, -16], [0, -17], [24, -18], [45, -17],
      [45, -24], [24, -23], [0, -23], [-22, -23], [-45, -24]
    ];
    const riverCoords: number[] = [];
    for (const [rx, ry] of riverPoints) {
      const [lon, lat] = toLonLat(rx, ry);
      riverCoords.push(lon, lat);
    }
    viewer.entities.add({
      id: "__city_river__",
      polygon: {
        hierarchy: Cesium.Cartesian3.fromDegreesArray(riverCoords),
        material: Cesium.Color.fromCssColorString("#0369a1").withAlpha(0.82),
        height: 0.4
      }
    });

    // Urban parks
    ([[-8, 18], [23, -5]] as [number, number][]).forEach(([px, py], i) => {
      const [wLon, sLat] = toLonLat(px - 4.2, py - 3.6);
      const [eLon, nLat] = toLonLat(px + 4.2, py + 3.6);
      viewer.entities.add({
        id: `__city_park_${i}`,
        polygon: {
          hierarchy: Cesium.Cartesian3.fromDegreesArray([wLon, sLat, eLon, sLat, eLon, nLat, wLon, nLat]),
          material: Cesium.Color.fromCssColorString("#15803d").withAlpha(0.75),
          height: 0.6
        }
      });
    });

    // Road network
    if (layerVisibility.roads) {
      ROAD_SEGMENTS.forEach((seg, idx) => {
        const [lon0, lat0] = toLonLat(seg.x0, seg.y0);
        const [lon1, lat1] = toLonLat(seg.x1, seg.y1);
        viewer.entities.add({
          id: `__road_asphalt_${idx}`,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArrayHeights([lon0, lat0, 1.0, lon1, lat1, 1.0]),
            width: seg.width,
            material: Cesium.Color.fromCssColorString("#1e293b").withAlpha(0.9)
          }
        });
        viewer.entities.add({
          id: `__road_corridor_${idx}`,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArrayHeights([lon0, lat0, 1.4, lon1, lat1, 1.4]),
            width: 2.0,
            material: new Cesium.PolylineDashMaterialProperty({
              color: Cesium.Color.fromCssColorString("#f59e0b").withAlpha(0.5),
              dashLength: 14
            })
          }
        });
      });
    }

    // Heatmap canvas overlay
    if (layerVisibility.heatmap) {
      const canvas = document.createElement("canvas");
      canvas.width = 256;
      canvas.height = 256;
      heatmapCanvasRef.current = canvas;
      const [west, south] = toLonLat(-45, -45);
      const [east, north] = toLonLat(45, 45);
      viewer.entities.add({
        id: "__hazard_heatmap__",
        rectangle: {
          coordinates: Cesium.Rectangle.fromDegrees(west, south, east, north),
          material: new Cesium.ImageMaterialProperty({ image: canvas, transparent: true }),
          height: 2.0
        }
      });
    }

    // Hazard zone + wave ring (NO CallbackProperty on radii — updated in preUpdate instead)
    const theme = HAZARD_THEME[hazardType] ?? HAZARD_THEME.synthetic_flood;
    floodSources.forEach((src, idx) => {
      // Track line for moving hazards
      if (src.end_center_x != null && src.end_center_y != null) {
        const [sLon, sLat] = toLonLat(src.center_x, src.center_y);
        const [eLon, eLat] = toLonLat(src.end_center_x, src.end_center_y);
        viewer.entities.add({
          id: `__hazard_track_${idx}`,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArrayHeights([sLon, sLat, 60, eLon, eLat, 60]),
            width: 4,
            material: new Cesium.PolylineDashMaterialProperty({
              color: Cesium.Color.fromCssColorString(theme.ring), dashLength: 16
            })
          }
        });
      }

      const initR = Math.max(60, src.radius * UNIT_SCALE_METERS);
      const [initLon, initLat] = toLonLat(src.center_x, src.center_y);

      // Zone ellipse — always minor+1=major so Cesium never crashes
      const zoneEnt = viewer.entities.add({
        id: `__hazard_zone_${idx}`,
        position: Cesium.Cartesian3.fromDegrees(initLon, initLat, 2.5),
        ellipse: {
          semiMinorAxis: initR,
          semiMajorAxis: initR + 1,
          height: 2.0,
          extrudedHeight: 2.5,
          material: new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString(theme.primary).withAlpha(0.08)
          ),
          outline: true,
          outlineColor: Cesium.Color.fromCssColorString(theme.ring).withAlpha(0.75),
          outlineWidth: 2
        }
      });

      // Wave ring ellipse — same safe guarantee
      const waveEnt = viewer.entities.add({
        id: `__hazard_wave_${idx}`,
        position: Cesium.Cartesian3.fromDegrees(initLon, initLat, 5.0),
        ellipse: {
          semiMinorAxis: initR,
          semiMajorAxis: initR + 1,
          height: 5.0,
          material: new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString(theme.ring).withAlpha(0.08)
          ),
          outline: true,
          outlineColor: Cesium.Color.fromCssColorString(theme.ring).withAlpha(0.9),
          outlineWidth: 2
        },
        label: {
          text: `${theme.label} • Intensity ${src.peak_intensity.toFixed(2)} (Min 0)`,
          font: "700 11px Inter, sans-serif",
          fillColor: Cesium.Color.WHITE,
          showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString("#091122").withAlpha(0.88),
          pixelOffset: new Cesium.Cartesian2(0, -32),
          disableDepthTestDistance: Number.POSITIVE_INFINITY
        }
      });

      waveEntitiesRef.current.push({ zoneEnt, waveEnt, src, theme });
    });

    // Dependency lines + GPU flow packets
    const visibleDeps = dependencies.filter(
      (d) => activeLayer === "all" || d.dependency_type === activeLayer
    );
    visibleDeps.forEach((dep, depIdx) => {
      const src = assetMap.get(dep.source_asset_id);
      const tgt = assetMap.get(dep.target_asset_id);
      if (!src || !tgt) return;
      const [sLon, sLat] = toLonLat(src.position.x, src.position.y);
      const [tLon, tLat] = toLonLat(tgt.position.x, tgt.position.y);
      const defaultHex = DEP_HEX[dep.dependency_type] ?? "#94a3b8";

      viewer.entities.add({
        id: `__dep_${dep.dependency_id}`,
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArrayHeights([sLon, sLat, 34, tLon, tLat, 34]),
          width: dep.mode === "hard" ? 4.0 : 2.2,
          material: Cesium.Color.fromCssColorString(defaultHex).withAlpha(0.75)
        }
      });

      if (pulseCollectionRef.current) {
        const pt = pulseCollectionRef.current.add({
          position: Cesium.Cartesian3.fromDegrees(sLon, sLat, 36),
          color: Cesium.Color.fromCssColorString(defaultHex),
          pixelSize: 6.5
        });
        pulseMetaRef.current.push({
          point: pt, sLon, sLat, tLon, tLat,
          sourceAssetId: src.asset_id,
          depType: dep.dependency_type,
          phase: (depIdx * 0.17) % 1
        });
      }
    });

    // 3D GLB Infrastructure Landmarks
    for (const asset of assets) {
      const [lon, lat] = toLonLat(asset.position.x, asset.position.y);
      const glbUri =
        MODEL_URI_BY_TYPE[asset.asset_id === "EC-01" ? "coordination_node" : asset.asset_type] ??
        "/models/demand_node.glb";
      const isMajor = asset.asset_type !== "demand_node";

      viewer.entities.add({
        id: asset.asset_id,
        position: Cesium.Cartesian3.fromDegrees(lon, lat, asset.position.z + (isMajor ? 6.0 : 2.5)),
        model: {
          uri: glbUri,
          scale: isMajor ? 7.0 : 3.5,
          minimumPixelSize: isMajor ? 52 : 22,
          maximumScale: 14.0,
          color: Cesium.Color.fromCssColorString(STATE_HEX[asset.logical_state] ?? "#22c55e"),
          colorBlendMode: Cesium.ColorBlendMode.MIX,
          colorBlendAmount: 0.28
        },
        ellipse: {
          semiMinorAxis: asset.critical_service ? 32 : 1.0,
          semiMajorAxis: asset.critical_service ? 33 : 2.0, // always +1
          material: Cesium.Color.fromCssColorString(
            STATE_HEX[asset.logical_state] ?? "#22c55e"
          ).withAlpha(asset.critical_service ? 0.22 : 0.0),
          outline: asset.critical_service,
          outlineColor: Cesium.Color.fromCssColorString(STATE_HEX[asset.logical_state] ?? "#22c55e"),
          outlineWidth: 2,
          height: 3.5
        },
        label: isMajor
          ? {
              text: `${asset.name} • ${FRIENDLY_STATE[asset.logical_state] ?? "OK"}`,
              font: "700 11.5px Inter, sans-serif",
              fillColor: Cesium.Color.WHITE,
              showBackground: true,
              backgroundColor: Cesium.Color.fromCssColorString("#091122").withAlpha(0.9),
              backgroundPadding: new Cesium.Cartesian2(6, 4),
              pixelOffset: new Cesium.Cartesian2(0, -44),
              disableDepthTestDistance: Number.POSITIVE_INFINITY
            }
          : undefined
      });
    }
  }, [assets, dependencies, floodSources, hazardType, activeLayer, assetMap, layerVisibility.heatmap, layerVisibility.roads]);

  // ── 4. Per-tick updates: skyline recolour, roads, heatmap, landmarks ───────
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    // Heatmap repaint
    if (layerVisibility.heatmap && heatmapCanvasRef.current) {
      paintHeatmapCanvas(heatmapCanvasRef.current, floodSources, assets, runtimeAssets, currentTick, hazardType);
      const hm = viewer.entities.getById("__hazard_heatmap__");
      if (hm?.rectangle) {
        hm.rectangle.material = new Cesium.ImageMaterialProperty({
          image: heatmapCanvasRef.current, transparent: true
        });
      }
    }

    // Road flooding color
    if (layerVisibility.roads) {
      ROAD_SEGMENTS.forEach((seg, idx) => {
        const roadEnt = viewer.entities.getById(`__road_asphalt_${idx}`);
        if (!roadEnt?.polyline) return;
        let maxExposure = 0;
        if (currentTick > 0) {
          const midX = (seg.x0 + seg.x1) / 2;
          const midY = (seg.y0 + seg.y1) / 2;
          for (const src of floodSources) {
            const tf = temporalFactor(src, currentTick, hazardType);
            if (tf <= 0) continue;
            const [cx, cy] = sourceCenterAtTick(src, currentTick);
            const effR = effectiveRadiusAtTick(src, currentTick, hazardType);
            for (const [px, py] of [[seg.x0, seg.y0], [midX, midY], [seg.x1, seg.y1]]) {
              const dist = Math.hypot(px - cx, py - cy);
              const sp = Math.max(0, 1 - dist / Math.max(1, effR));
              maxExposure = Math.max(maxExposure, src.peak_intensity * sp * tf);
            }
          }
        }

        if (hazardType === "synthetic_flood" && maxExposure > 0.15) {
          roadEnt.polyline.material = new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString(maxExposure > 0.65 ? "#0284c7" : "#0ea5e9").withAlpha(0.9)
          );
        } else if (hazardType === "synthetic_wildfire" && maxExposure > 0.25) {
          roadEnt.polyline.material = new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString("#dc2626").withAlpha(0.88)
          );
        } else {
          roadEnt.polyline.material = new Cesium.ColorMaterialProperty(
            Cesium.Color.fromCssColorString("#1e293b").withAlpha(0.9)
          );
        }
      });
    }

    // Skyline building recolour
    const prim = buildingPrimRef.current;
    if (prim && prim.ready) {
      for (const b of cityBuildings) {
        let heatVal = 0;
        if (layerVisibility.heatmap && currentTick > 0) {
          for (const src of floodSources) {
            const tf = temporalFactor(src, currentTick, hazardType);
            if (tf <= 0) continue;
            const [cx, cy] = sourceCenterAtTick(src, currentTick);
            const effR = effectiveRadiusAtTick(src, currentTick, hazardType);
            const dist = Math.hypot(b.cx - cx, b.cy - cy);
            const sp = Math.max(0, 1 - dist / Math.max(1, effR));
            heatVal += src.peak_intensity * sp * tf;
          }
        }

        let col = Cesium.Color.fromCssColorString(b.baseColorHex).withAlpha(0.97);
        if (hazardType === "synthetic_cyber_blackout" && currentTick > 0 && heatVal > 0.2) {
          col = Cesium.Color.fromCssColorString("#1e1b2e").withAlpha(0.97); // lights out
        } else if (heatVal > 0.85) {
          col = Cesium.Color.fromCssColorString("#ef4444").withAlpha(0.96);
        } else if (heatVal > 0.5) {
          col = Cesium.Color.fromCssColorString("#f59e0b").withAlpha(0.94);
        } else if (heatVal > 0.22) {
          col = Cesium.Color.fromCssColorString(
            hazardType === "synthetic_flood" ? "#0ea5e9"
            : hazardType === "synthetic_wildfire" ? "#fb923c"
            : "#22c55e"
          ).withAlpha(0.93);
        }

        const attrs = prim.getGeometryInstanceAttributes(b.id);
        if (attrs) attrs.color = Cesium.ColorGeometryInstanceAttribute.toValue(col, attrs.color);
      }
    }

    // GLB landmark updates
    for (const asset of assets) {
      const ent = viewer.entities.getById(asset.asset_id);
      if (!ent) continue;
      const rt = runtimeAssets[asset.asset_id];
      const st: LogicalState = rt?.state ?? asset.logical_state;
      const deliv = rt?.deliveredService ?? asset.delivered_service_fraction;
      const sel = selectedAssetId === asset.asset_id;
      const col = Cesium.Color.fromCssColorString(STATE_HEX[st] ?? "#22c55e");

      if (ent.model) {
        ent.model.color = new Cesium.ConstantProperty(col);
        ent.model.colorBlendAmount = new Cesium.ConstantProperty(st === "operational" ? 0.25 : 0.75);
      }
      if (ent.ellipse) {
        const showRing = sel || asset.critical_service || st !== "operational";
        const r = sel ? 44 : st !== "operational" ? 36 : 28;
        ent.ellipse.semiMinorAxis = new Cesium.ConstantProperty(showRing ? r : 1.0);
        ent.ellipse.semiMajorAxis = new Cesium.ConstantProperty(showRing ? r + 1 : 2.0); // always +1
        ent.ellipse.material = new Cesium.ColorMaterialProperty(
          showRing ? col.withAlpha(sel ? 0.35 : 0.22) : Cesium.Color.TRANSPARENT
        );
        ent.ellipse.outline = new Cesium.ConstantProperty(showRing);
        ent.ellipse.outlineColor = new Cesium.ConstantProperty(sel ? Cesium.Color.WHITE : col);
      }
      if (ent.label) {
        ent.label.text = new Cesium.ConstantProperty(
          `${asset.name} • ${FRIENDLY_STATE[st] ?? "OK"} (${(deliv * 100).toFixed(0)}%)`
        );
      }
    }

    // Dependency line colors
    for (const dep of dependencies) {
      const ent = viewer.entities.getById(`__dep_${dep.dependency_id}`);
      if (!ent?.polyline) continue;
      const rt = runtimeAssets[dep.source_asset_id];
      const down = rt && (rt.state === "unavailable" || rt.state === "degraded");
      const baseHex = DEP_HEX[dep.dependency_type] ?? "#94a3b8";
      ent.polyline.material = new Cesium.ColorMaterialProperty(
        Cesium.Color.fromCssColorString(down ? "#ef4444" : baseHex).withAlpha(down ? 0.95 : 0.75)
      );
    }
  }, [
    assets, cityBuildings, dependencies, runtimeAssets, floodSources,
    currentTick, hazardType, selectedAssetId, layerVisibility.heatmap, layerVisibility.roads
  ]);

  if (webglError) {
    return (
      <div style={{ padding: 20, height, background: "#050914" }}>
        <p className="muted">Cesium WebGL context unavailable ({webglError}).</p>
      </div>
    );
  }

  return (
    <div style={{ position: "relative", width: "100%", height }}>
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
      <div ref={creditRef} style={{ display: "none" }} />
    </div>
  );
}
