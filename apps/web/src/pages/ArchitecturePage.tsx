import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import { api } from "../api/client";
import { useUIStore } from "../state/uiStore";

const SAMPLE_GEOJSON = JSON.stringify(
  {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        geometry: { type: "Point", coordinates: [-122.406, 37.7845] },
        properties: {
          asset_id: "GEO-P01",
          asset_type: "power_substation",
          name: "Harbor Substation",
          criticality_weight: 8,
          critical_service: true,
          vulnerability_scale: 1.1,
          resistance_threshold: 0.15
        }
      },
      {
        type: "Feature",
        geometry: { type: "Point", coordinates: [-122.404, 37.7855] },
        properties: {
          asset_id: "GEO-W01",
          asset_type: "water_pump",
          name: "Bay Pump Station",
          criticality_weight: 6,
          critical_service: true
        }
      },
      {
        type: "Feature",
        geometry: { type: "Point", coordinates: [-122.402, 37.786] },
        properties: {
          asset_id: "GEO-H01",
          asset_type: "hospital",
          name: "Bay Medical Center",
          criticality_weight: 10,
          critical_service: true
        }
      },
      {
        type: "Feature",
        geometry: {
          type: "LineString",
          coordinates: [
            [-122.406, 37.7845],
            [-122.404, 37.7855]
          ]
        },
        properties: {
          dependency_id: "DEP-GEO-PW",
          source_asset_id: "GEO-P01",
          target_asset_id: "GEO-W01",
          dependency_type: "electricity",
          mode: "hard",
          required_fraction: 0.8,
          minimum_fraction: 0.5,
          latency_ticks: 1
        }
      },
      {
        type: "Feature",
        geometry: {
          type: "LineString",
          coordinates: [
            [-122.404, 37.7855],
            [-122.402, 37.786]
          ]
        },
        properties: {
          dependency_id: "DEP-GEO-WH",
          source_asset_id: "GEO-W01",
          target_asset_id: "GEO-H01",
          dependency_type: "water",
          mode: "hard",
          required_fraction: 0.8,
          minimum_fraction: 0.5,
          latency_ticks: 1
        }
      }
    ]
  },
  null,
  2
);

export function ArchitecturePage() {
  const queryClient = useQueryClient();
  const { setActiveProjectId } = useUIStore();

  const { data: arch } = useQuery({
    queryKey: ["system-architecture"],
    queryFn: api.getSystemArchitecture
  });

  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: api.getHealth,
    refetchInterval: 5000
  });

  const [peakIntensity, setPeakIntensity] = useState(1.35);
  const [radius, setRadius] = useState(22);
  const [distance, setDistance] = useState(4);
  const [vulnerability, setVulnerability] = useState(1.1);
  const [resistance, setResistance] = useState(0.15);

  const [importProjectId, setImportProjectId] = useState("GEO-HARBOR-V1");
  const [importName, setImportName] = useState("Imported GeoJSON District");
  const [geojsonText, setGeojsonText] = useState(SAMPLE_GEOJSON);
  const [importStatus, setImportStatus] = useState<string>("");

  const importMutation = useMutation({
    mutationFn: () =>
      api.importGeoJsonProject({
        project_id: importProjectId,
        name: importName,
        geojson: JSON.parse(geojsonText) as Record<string, unknown>
      }),
    onSuccess: async (proj) => {
      await queryClient.invalidateQueries({ queryKey: ["projects"] });
      setActiveProjectId(proj.project_id);
      setImportStatus(
        `Imported ${proj.project_id}: ${proj.asset_count} assets, ${proj.dependency_count} dependencies.`
      );
    },
    onError: (err: Error) => setImportStatus(`Import error: ${err.message}`)
  });

  const hazardCurveData = useMemo(() => {
    const spatial = Math.max(0, 1 - distance / Math.max(1, radius));
    const startTick = 1;
    const peakTick = 6;
    const endTick = 30;
    const rows: Array<{ tick: number; hazard: number; damagePct: number }> = [];
    let cumDamage = 0;
    for (let t = 0; t <= 34; t++) {
      let tf = 0;
      if (t >= startTick && t <= endTick) {
        if (t === peakTick) tf = 1;
        else if (t < peakTick) tf = (t - startTick) / (peakTick - startTick);
        else tf = (endTick - t) / (endTick - peakTick);
      }
      const h = peakIntensity * spatial * tf;
      const newDmg = Math.max(0, Math.min(1, vulnerability * Math.max(0, h - resistance)));
      cumDamage = Math.max(cumDamage, newDmg);
      rows.push({
        tick: t,
        hazard: Number(h.toFixed(3)),
        damagePct: Number((cumDamage * 100).toFixed(1))
      });
    }
    return rows;
  }, [peakIntensity, radius, distance, vulnerability, resistance]);

  return (
    <div>
      <div className="grid-2 mb-3">
        <div className="card">
          <h2>1. Where Do Datasets Come From?</h2>
          <p className="muted">
            AFTERSHOCK separates simulation math from data ingestion. The active MVP loads verified
            synthetic JSON fixtures, and you can import GeoJSON topologies directly below.
          </p>
          {(arch?.dataset_sources ?? []).map((src) => (
            <div
              key={src.id}
              className="card mb-2"
              style={{ background: "var(--panel-alt)", padding: "10px 12px" }}
            >
              <strong>{src.label}</strong>
              <div className="muted" style={{ fontFamily: "monospace", marginTop: 2 }}>
                {src.path}
              </div>
              <div className="muted" style={{ marginTop: 4 }}>
                {src.description}
              </div>
            </div>
          ))}

          <h3 className="mt-3">Import GeoJSON FeatureCollection</h3>
          <div className="row mb-2">
            <input
              className="input"
              value={importProjectId}
              onChange={(e) => setImportProjectId(e.target.value)}
              placeholder="Project ID"
            />
            <input
              className="input"
              value={importName}
              onChange={(e) => setImportName(e.target.value)}
              placeholder="District Name"
              style={{ flex: 1 }}
            />
            <button
              type="button"
              className="btn"
              disabled={importMutation.isPending}
              onClick={() => importMutation.mutate()}
            >
              {importMutation.isPending ? "Importing..." : "Import GeoJSON"}
            </button>
          </div>
          <textarea
            className="input"
            rows={8}
            style={{ width: "100%", fontFamily: "monospace", fontSize: 11 }}
            value={geojsonText}
            onChange={(e) => setGeojsonText(e.target.value)}
          />
          {importStatus && (
            <div className="muted mt-2" style={{ color: "#67e8f9" }}>
              {importStatus}
            </div>
          )}
        </div>

        <div className="card">
          <h2>2. How Does the Model Predict Disaster Intensity &amp; Cascades?</h2>
          <p className="muted">
            <strong>{arch?.hazard_prediction_model.disclaimer ?? "Synthetic hazard intensity — not flood depth."}</strong>{" "}
            Instead of fabricating empirical flood-depth claims, AFTERSHOCK computes deterministic
            spatial-temporal intensity fields, seeded fragility damage, and prior-tick dependency cascades.
          </p>

          {(arch?.hazard_prediction_model.equations ?? []).map((eq) => (
            <div
              key={eq.name}
              className="card mb-2"
              style={{ background: "var(--panel-alt)", padding: "10px 12px" }}
            >
              <strong>{eq.name}</strong>
              <div
                style={{
                  fontFamily: "monospace",
                  fontSize: 11,
                  color: "#7dd3fc",
                  marginTop: 4
                }}
              >
                {eq.formula}
              </div>
              <div className="muted" style={{ marginTop: 4 }}>
                {eq.description}
              </div>
            </div>
          ))}

          <h3 className="mt-3">Interactive Intensity &amp; Fragility Simulator</h3>
          <div className="row mb-2 muted">
            <label>
              Peak I ({peakIntensity}):
              <input
                type="range"
                min={0.3}
                max={2.5}
                step={0.05}
                value={peakIntensity}
                onChange={(e) => setPeakIntensity(Number(e.target.value))}
              />
            </label>
            <label>
              Radius ({radius}m):
              <input
                type="range"
                min={8}
                max={40}
                step={1}
                value={radius}
                onChange={(e) => setRadius(Number(e.target.value))}
              />
            </label>
            <label>
              Dist ({distance}m):
              <input
                type="range"
                min={0}
                max={35}
                step={1}
                value={distance}
                onChange={(e) => setDistance(Number(e.target.value))}
              />
            </label>
            <label>
              Vuln ({vulnerability}):
              <input
                type="range"
                min={0.3}
                max={2.0}
                step={0.05}
                value={vulnerability}
                onChange={(e) => setVulnerability(Number(e.target.value))}
              />
            </label>
            <label>
              Resist ({resistance}):
              <input
                type="range"
                min={0.0}
                max={1.0}
                step={0.05}
                value={resistance}
                onChange={(e) => setResistance(Number(e.target.value))}
              />
            </label>
          </div>

          <div style={{ height: 220 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={hazardCurveData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="tick" stroke="#94a3b8" />
                <YAxis stroke="#94a3b8" />
                <Tooltip />
                <Legend />
                <Line type="monotone" dataKey="hazard" stroke="#38bdf8" name="Hazard Intensity h(t)" />
                <Line
                  type="monotone"
                  dataKey="damagePct"
                  stroke="#ef4444"
                  name="Cumulative Damage %"
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="card">
        <h2>3. How Are Backend and Frontend Connected?</h2>
        <div className="grid-3 mt-2">
          <div className="card" style={{ background: "var(--panel-alt)" }}>
            <div className="muted">Authoritative Backend</div>
            <div style={{ fontWeight: 700, marginTop: 4 }}>
              FastAPI ({health ? `LIVE v${health.simulator_version}` : "Connecting..."})
            </div>
            <div className="muted mt-2">{arch?.backend_frontend_connection.rest_authoritative}</div>
          </div>
          <div className="card" style={{ background: "var(--panel-alt)" }}>
            <div className="muted">Live Streaming + Gap Recovery</div>
            <div style={{ fontWeight: 700, marginTop: 4 }}>
              {arch?.backend_frontend_connection.websocket_stream}
            </div>
            <div className="muted mt-2">{arch?.backend_frontend_connection.gap_recovery}</div>
            <div className="muted">{arch?.backend_frontend_connection.polling_fallback}</div>
          </div>
          <div className="card" style={{ background: "var(--panel-alt)" }}>
            <div className="muted">Strict Object Identity Rule</div>
            <div style={{ fontWeight: 700, marginTop: 4 }}>Zero Translation Tables</div>
            <div className="muted mt-2">{arch?.backend_frontend_connection.identity_invariant}</div>
          </div>
        </div>
      </div>
    </div>
  );
}
