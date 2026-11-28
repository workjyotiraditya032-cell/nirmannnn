# AFTERSHOCK Architecture Overview

## Logical Architecture

```mermaid
flowchart TB
  subgraph Browser
    Twin["3D Twin (React Three Fiber)"]
    Compare["Comparison View"]
    Timeline["Event Timeline"]
    DepExp["Dependency Explorer"]
    Dashboard["Mission Control"]
  end

  subgraph Application
    WS["WebSocket Gateway"]
    REST["REST Controllers (FastAPI)"]
    RunSvc["Run Service"]
    CmpSvc["Comparison Service"]
    ExpSvc["Explanation Service"]
  end

  subgraph Domain
    DM["Domain Model (Pydantic)"]
    DG["Dependency Graph (NetworkX MultiDiGraph)"]
    Sim["Deterministic Simulation Kernel"]
  end

  subgraph Intelligence
    MC["Paired Monte Carlo Runner"]
    Opt["OR-Tools CP-SAT & Exact Search"]
    Search["Scenario Search"]
  end

  subgraph Persistence
    PG["PostgreSQL + PostGIS / MemoryRunRepository"]
  end

  Browser --> WS
  Browser --> REST
  REST --> RunSvc
  REST --> CmpSvc
  REST --> ExpSvc
  REST --> Intelligence
  RunSvc --> Sim
  Sim --> DM
  Sim --> DG
  RunSvc --> PG
  WS --> RunSvc
```

## Primary Engineering Principles
1. Backend owns simulation truth (`ADR-001`).
2. Every state transition is reproducible (`ADR-004`).
3. Every significant transition emits a causal event (`ADR-005`).
4. `packages/simulation` never imports FastAPI; `packages/domain` never imports PostgreSQL.
5. Synthetic coordinates use a fictional local Cartesian `(x, y, z)` plane (`ADR-008`).
