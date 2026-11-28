import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { HelpCircle, ShieldAlert, X } from "lucide-react";
import { MissionControlPage } from "./pages/MissionControlPage";
import { TwinPage } from "./pages/TwinPage";
import { DependenciesPage } from "./pages/DependenciesPage";
import { ScenarioLabPage } from "./pages/ScenarioLabPage";
import { DefencePage } from "./pages/DefencePage";
import { ComparePage } from "./pages/ComparePage";
import { AuditPage } from "./pages/AuditPage";
import { ArchitecturePage } from "./pages/ArchitecturePage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false
    }
  }
});

const PRIMARY_NAV = [
  { to: "/", label: "1. City Simulator" },
  { to: "/audit", label: "2. Why It Failed (AI)" },
  { to: "/compare", label: "3. Before vs. After" },
  { to: "/architecture", label: "How It Works" }
];

const ADVANCED_NAV = [
  { to: "/twin", label: "3D Asset Table" },
  { to: "/dependencies", label: "Network Links" },
  { to: "/scenarios", label: "Find Worst Disasters" },
  { to: "/defence", label: "Resource Optimizer" }
];

export function App() {
  const [showGuide, setShowGuide] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <div className="app-shell">
          <div className="disclaimer-banner" role="note">
            <span>
              <strong>DEMO NOTICE:</strong> AFTERSHOCK is a synthetic resilience simulation
              prototype. It is not connected to real city infrastructure.
            </span>
            <span>Virtual City Resilience Lab</span>
          </div>

          <header className="top-nav">
            <div className="brand">
              <ShieldAlert size={18} color="#38bdf8" />
              <span>AFTERSHOCK</span>
              <span className="muted" style={{ fontWeight: 400, fontSize: 11.5 }}>
                City Disaster &amp; Recovery Simulator
              </span>
            </div>

            <nav className="nav-links" aria-label="Main navigation">
              {PRIMARY_NAV.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === "/"}
                  className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
                >
                  {item.label}
                </NavLink>
              ))}

              <div style={{ position: "relative" }}>
                <button
                  type="button"
                  className="nav-link"
                  style={{ background: "transparent", cursor: "pointer" }}
                  onClick={() => setShowAdvanced((s) => !s)}
                >
                  Advanced Tools ▾
                </button>
                {showAdvanced && (
                  <div
                    style={{
                      position: "absolute",
                      top: "110%",
                      right: 0,
                      background: "#0f172a",
                      border: "1px solid var(--border)",
                      borderRadius: 8,
                      padding: 6,
                      minWidth: 185,
                      zIndex: 60,
                      display: "flex",
                      flexDirection: "column",
                      gap: 4,
                      boxShadow: "0 10px 28px rgba(0,0,0,0.6)"
                    }}
                    onMouseLeave={() => setShowAdvanced(false)}
                  >
                    {ADVANCED_NAV.map((item) => (
                      <NavLink
                        key={item.to}
                        to={item.to}
                        className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
                        onClick={() => setShowAdvanced(false)}
                      >
                        {item.label}
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>

              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={() => setShowGuide(true)}
              >
                <HelpCircle size={13} /> How to Explain This
              </button>
            </nav>
          </header>

          {showGuide && (
            <div
              style={{
                position: "fixed",
                inset: 0,
                background: "rgba(3, 7, 18, 0.78)",
                zIndex: 100,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                padding: 16
              }}
              onClick={() => setShowGuide(false)}
            >
              <div
                className="card"
                style={{ maxWidth: 640, width: "100%", borderColor: "#38bdf8" }}
                onClick={(e) => e.stopPropagation()}
              >
                <div className="row mb-3" style={{ justifyContent: "space-between" }}>
                  <h2 style={{ margin: 0, fontSize: 16 }}>
                    How to Explain AFTERSHOCK in 30 Seconds (Plain English)
                  </h2>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setShowGuide(false)}
                  >
                    <X size={14} /> Close
                  </button>
                </div>

                <div style={{ fontSize: 13.5, lineHeight: 1.65, color: "#e2e8f0" }}>
                  <p style={{ marginTop: 0 }}>
                    <strong>1. What is this?</strong>
                    <br />
                    &ldquo;This is a virtual 3D test-lab for a city. Just like a flight simulator tests
                    pilots before they fly, AFTERSHOCK tests how a city&rsquo;s power, water, roads,
                    cell towers, and hospitals handle disasters.&rdquo;
                  </p>
                  <p>
                    <strong>2. Why do we need it? (The Domino Effect)</strong>
                    <br />
                    &ldquo;In a real city, everything is connected. Even if a flood or earthquake
                    doesn&rsquo;t touch a hospital directly, knocking out a power station stops the
                    water pumps, which drains backup batteries, which eventually shuts down the
                    hospital.&rdquo;
                  </p>
                  <p>
                    <strong>3. What does the AI do?</strong>
                    <br />
                    &ldquo;After running the disaster animation, our AI reads every step of what
                    happened, explains the exact domino chain in plain English, and calculates the
                    smartest way to spend limited emergency resources (like flood barriers or backup
                    generators) to keep the city running.&rdquo;
                  </p>
                  <p style={{ marginBottom: 0 }}>
                    <strong>4. Try it live in 3 clicks:</strong>
                    <br />
                    Pick a disaster (Flood, Earthquake, Cyclone, Wildfire, or Grid Attack) → Click{" "}
                    <strong>Run Scenario</strong> → Click{" "}
                    <strong>Protect City &amp; Compare</strong> to see how much damage was prevented!
                  </p>
                </div>
              </div>
            </div>
          )}

          <main className="main-content">
            <Routes>
              <Route path="/" element={<MissionControlPage />} />
              <Route path="/twin" element={<TwinPage />} />
              <Route path="/dependencies" element={<DependenciesPage />} />
              <Route path="/scenarios" element={<ScenarioLabPage />} />
              <Route path="/defence" element={<DefencePage />} />
              <Route path="/compare" element={<ComparePage />} />
              <Route path="/audit" element={<AuditPage />} />
              <Route path="/architecture" element={<ArchitecturePage />} />
            </Routes>
          </main>
        </div>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
