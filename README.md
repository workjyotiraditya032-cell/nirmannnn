# AFTERSHOCK

AFTERSHOCK is a synthetic, reproducible, dependency-aware infrastructure stress-testing laboratory combining:
- a deterministic discrete-time cascade simulator
- a provenance-bearing event system
- a multilayer `NetworkX MultiDiGraph` dependency graph
- resource-constrained intervention and recovery optimization (exact small-space search, greedy baseline, and OR-Tools CP-SAT)
- paired baseline vs. intervention comparative evaluation and Monte Carlo uncertainty analysis
- a backend-driven interactive 3D digital twin (React + TypeScript + React Three Fiber)

> **Prototype Notice:** AFTERSHOCK is a synthetic resilience simulation prototype. All district coordinates, hazard intensities, fragility curves, backup capacities, and recovery durations are synthetic values. It is not connected to operational infrastructure and must not be used to control or target real facilities.

## Quickstart (Docker Compose)

1. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`.
2. Start the stack:
   ```bash
   docker compose up -d --build
   ```
3. Run migrations and load the synthetic `district_v1` fixture:
   ```bash
   docker compose exec api alembic upgrade head
   docker compose exec api python -m scripts.load_fixture fixtures/district_v1
   ```
4. Open the frontend at `http://localhost:3000` and verify API health at `http://localhost:8000/health` and `http://localhost:8000/ready`.

## Local Development

- **Backend**: `uv sync`, `uv run pytest -q`, `uv run ruff check .`, `uv run mypy packages apps/api`
- **Frontend**: `pnpm install`, `pnpm typecheck`, `pnpm test`, `pnpm build`
