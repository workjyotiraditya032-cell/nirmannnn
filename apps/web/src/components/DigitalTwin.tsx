import { useMemo } from "react";
import { Canvas } from "@react-three/fiber";
import { Html, Line, OrbitControls } from "@react-three/drei";
import type {
  AssetDTO,
  DependencyDTO,
  FloodSourceDTO,
  LogicalState
} from "@aftershock/contracts";
import type { AssetRuntime } from "../state/eventReducer";
import type { DependencyLayerFilter } from "../state/uiStore";

const STATE_COLORS: Record<LogicalState, string> = {
  operational: "#22c55e",
  degraded: "#f59e0b",
  unavailable: "#ef4444",
  repairing: "#a855f7",
  recovered: "#06b6d4"
};

const DEP_COLORS: Record<string, string> = {
  electricity: "#facc15",
  water: "#38bdf8",
  access: "#94a3b8",
  communication: "#c084fc"
};

function AssetMesh({
  asset,
  runtime,
  selected,
  onSelect
}: {
  asset: AssetDTO;
  runtime: AssetRuntime | undefined;
  selected: boolean;
  onSelect: (assetId: string) => void;
}) {
  const state: LogicalState = runtime?.state ?? asset.logical_state;
  const color = STATE_COLORS[state] ?? "#94a3b8";
  const delivered = runtime?.deliveredService ?? asset.delivered_service_fraction;
  const scaleY = Math.max(0.35, 0.4 + delivered * 0.8);
  const scale = state === "unavailable" ? 0.85 : 1.0;

  const renderGeometry = () => {
    switch (asset.asset_type) {
      case "power_substation":
        return <boxGeometry args={[2.2, 2.6 * scaleY, 2.2]} />;
      case "water_pump":
        return <cylinderGeometry args={[1.1, 1.3, 2.2 * scaleY, 16]} />;
      case "hospital":
        return <boxGeometry args={[3.2, 3.0 * scaleY, 2.4]} />;
      case "telecom_tower":
        return <coneGeometry args={[1.0, 4.0 * scaleY, 8]} />;
      case "road_segment":
        return <boxGeometry args={[2.8, 0.5, 1.4]} />;
      case "coordination_node":
        return <octahedronGeometry args={[1.6, 0]} />;
      default:
        return <boxGeometry args={[1.2, 1.3 * scaleY, 1.2]} />;
    }
  };

  return (
    <group
      position={[asset.position.x, asset.position.z + 1.0, asset.position.y]}
      scale={[scale, scale, scale]}
      onClick={(e) => {
        e.stopPropagation();
        onSelect(asset.asset_id);
      }}
    >
      <mesh castShadow receiveShadow>
        {renderGeometry()}
        <meshStandardMaterial
          color={color}
          emissive={selected ? "#ffffff" : state === "unavailable" ? "#7f1d1d" : "#000000"}
          emissiveIntensity={selected ? 0.35 : state === "unavailable" ? 0.4 : 0}
        />
      </mesh>
      {(selected || state === "unavailable" || state === "degraded") && (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.8, 0]}>
          <ringGeometry args={[1.7, 2.1, 24]} />
          <meshBasicMaterial color={selected ? "#ffffff" : color} side={2} />
        </mesh>
      )}
      {(selected || asset.asset_type !== "demand_node") && (
        <Html position={[0, 2.4, 0]} center distanceFactor={65}>
          <div
            style={{
              background: "rgba(15, 23, 42, 0.85)",
              border: `1px solid ${color}`,
              borderRadius: 4,
              padding: "1px 5px",
              fontSize: 10,
              whiteSpace: "nowrap",
              color: "#f8fafc",
              pointerEvents: "none"
            }}
          >
            {asset.asset_id} ({state.slice(0, 3).toUpperCase()})
          </div>
        </Html>
      )}
    </group>
  );
}

function FloodSourceField({ source }: { source: FloodSourceDTO }) {
  return (
    <group position={[source.center_x, 0.08, source.center_y]}>
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <circleGeometry args={[source.radius, 48]} />
        <meshBasicMaterial color="#0284c7" transparent opacity={0.22} depthWrite={false} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0]}>
        <ringGeometry args={[source.radius * 0.96, source.radius, 48]} />
        <meshBasicMaterial color="#38bdf8" transparent opacity={0.6} depthWrite={false} />
      </mesh>
    </group>
  );
}

export function DigitalTwin({
  assets,
  dependencies,
  runtimeAssets,
  floodSources,
  activeLayer,
  selectedAssetId,
  onSelectAsset
}: {
  assets: AssetDTO[];
  dependencies: DependencyDTO[];
  runtimeAssets: Record<string, AssetRuntime>;
  floodSources: FloodSourceDTO[];
  activeLayer: DependencyLayerFilter;
  selectedAssetId: string | null;
  onSelectAsset: (assetId: string) => void;
}) {
  const assetMap = useMemo(() => {
    const map = new Map<string, AssetDTO>();
    for (const a of assets) map.set(a.asset_id, a);
    return map;
  }, [assets]);

  const visibleDeps = useMemo(() => {
    return dependencies.filter((d) => {
      if (activeLayer !== "all" && d.dependency_type !== activeLayer) return false;
      if (activeLayer === "all" && selectedAssetId) {
        return d.source_asset_id === selectedAssetId || d.target_asset_id === selectedAssetId;
      }
      return true;
    });
  }, [dependencies, activeLayer, selectedAssetId]);

  return (
    <div className="twin-container">
      <div className="twin-overlay-label">
        Synthetic hazard intensity — not flood depth.
      </div>
      <Canvas camera={{ position: [0, 58, 62], fov: 45 }}>
        <color attach="background" args={["#04070e"]} />
        <ambientLight intensity={0.75} />
        <directionalLight position={[25, 45, 20]} intensity={1.1} />
        <gridHelper args={[100, 25, "#1e293b", "#0f172a"]} />

        {floodSources.map((src, idx) => (
          <FloodSourceField key={`flood-${idx}`} source={src} />
        ))}

        {visibleDeps.map((dep) => {
          const src = assetMap.get(dep.source_asset_id);
          const tgt = assetMap.get(dep.target_asset_id);
          if (!src || !tgt) return null;
          const color = DEP_COLORS[dep.dependency_type] ?? "#64748b";
          return (
            <Line
              key={dep.dependency_id}
              points={[
                [src.position.x, src.position.z + 1.1, src.position.y],
                [tgt.position.x, tgt.position.z + 1.1, tgt.position.y]
              ]}
              color={color}
              lineWidth={dep.mode === "hard" ? 2 : 1.2}
              dashed={dep.mode !== "hard"}
              dashSize={1.2}
              gapSize={0.8}
            />
          );
        })}

        {assets.map((asset) => (
          <AssetMesh
            key={asset.asset_id}
            asset={asset}
            runtime={runtimeAssets[asset.asset_id]}
            selected={selectedAssetId === asset.asset_id}
            onSelect={onSelectAsset}
          />
        ))}

        <OrbitControls makeDefault />
      </Canvas>
    </div>
  );
}
