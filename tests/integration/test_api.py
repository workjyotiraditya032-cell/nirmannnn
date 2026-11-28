"""FastAPI REST & WebSocket integration tests using MemoryRunRepository."""

from __future__ import annotations

from apps.api.aftershock_api.main import create_app
from fastapi.testclient import TestClient
from packages.persistence import MemoryRunRepository


def test_api_run_lifecycle_websocket_and_comparison() -> None:
    repo = MemoryRunRepository()
    app = create_app(repository=repo, load_fixtures=True)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200

        projects = client.get("/api/v1/projects").json()
        assert any(p["project_id"] == "DISTRICT-V1" for p in projects)

        graph = client.get("/api/v1/projects/DISTRICT-V1/graph").json()
        assert len(graph["nodes"]) == 35

        # Create & run baseline synchronously
        r_base = client.post(
            "/api/v1/runs",
            json={
                "project_id": "DISTRICT-V1",
                "scenario_id": "FLOOD-BASE-01",
                "seed": 42,
            },
        )
        assert r_base.status_code == 200
        base_id = r_base.json()["run_id"]

        start_base = client.post(f"/api/v1/runs/{base_id}/start?sync=true")
        assert start_base.status_code == 200
        assert start_base.json()["status"] == "completed"

        # Events & causal chain & snapshot
        events = client.get(f"/api/v1/runs/{base_id}/events").json()
        assert len(events) > 5
        sequences = [e["sequence"] for e in events]
        assert sequences == sorted(sequences)

        snap = client.get(f"/api/v1/runs/{base_id}/snapshot").json()
        assert "W-01" in snap["assets"]

        causal = client.get(f"/api/v1/runs/{base_id}/causal-chain?asset_id=W-01").json()
        assert len(causal["chain"]) >= 1

        # Post-simulation grounded AI situation analysis
        ai_resp = client.post(
            f"/api/v1/runs/{base_id}/ai-analysis",
            json={"question": "Why did W-01 degrade?"},
        )
        assert ai_resp.status_code == 200
        ai_data = ai_resp.json()
        assert ai_data["severity_level"] in ("LOW", "MODERATE", "HIGH", "CRITICAL")
        assert len(ai_data["action_plan_summary"]) >= 1
        assert ai_data["question_answer"] is not None
        assert len(ai_data["cited_event_ids"]) >= 1

        # WebSocket catch-up stream delivers ordered events
        with client.websocket_connect(f"/api/v1/ws/runs/{base_id}") as ws:
            first_msg = ws.receive_json()
            assert first_msg["sequence"] == 1
            assert first_msg["run_id"] == base_id

        # Create & run intervention run with same scenario/seed
        r_int = client.post(
            "/api/v1/runs",
            json={
                "project_id": "DISTRICT-V1",
                "scenario_id": "FLOOD-BASE-01",
                "seed": 42,
                "interventions": [
                    {
                        "intervention_id": "INT-PROT-P01",
                        "type": "protect_asset",
                        "target_asset_id": "P-01",
                        "start_tick": 0,
                        "duration_ticks": 30,
                        "resource_cost": 4,
                        "effect": {"resistance_boost": 1.1, "damage_reduction": 0.8},
                    }
                ],
            },
        )
        assert r_int.status_code == 200
        int_id = r_int.json()["run_id"]
        assert client.post(f"/api/v1/runs/{int_id}/start?sync=true").status_code == 200

        cmp_resp = client.post(
            "/api/v1/comparisons",
            json={"baseline_run_id": base_id, "intervention_run_id": int_id},
        )
        assert cmp_resp.status_code == 200
        cmp_data = cmp_resp.json()
        assert cmp_data["absolute_nwsl_improvement"] > 0.0

        # Defence optimization endpoint
        opt_resp = client.post(
            "/api/v1/optimization/defence",
            json={
                "project_id": "DISTRICT-V1",
                "scenario_id": "FLOOD-BASE-01",
                "solver_mode": "cp_sat",
            },
        )
        assert opt_resp.status_code == 200
        assert opt_resp.json()["solver_status"] in ("OPTIMAL", "FEASIBLE")

        # Scenario search endpoint (evolutionary)
        search_resp = client.post(
            "/api/v1/scenario-search",
            json={
                "project_id": "DISTRICT-V1",
                "base_scenario_id": "FLOOD-BASE-01",
                "budget": 6,
                "search_seed": 7,
                "method": "evolutionary",
            },
        )
        assert search_resp.status_code == 200
        assert len(search_resp.json()["candidates"]) == 6

        # System architecture metadata endpoint
        arch_resp = client.get("/api/v1/system/architecture")
        assert arch_resp.status_code == 200
        arch_data = arch_resp.json()
        assert arch_data["hazard_prediction_model"]["is_empirical_forecast"] is False
        assert len(arch_data["dataset_sources"]) >= 2

        # GeoJSON district import endpoint
        geo_resp = client.post(
            "/api/v1/projects/import-geojson",
            json={
                "project_id": "GEO-TEST-01",
                "name": "GeoJSON Test District",
                "geojson": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [-122.405, 37.785]},
                            "properties": {
                                "asset_id": "GP-1",
                                "asset_type": "power_substation",
                                "name": "Geo Sub",
                            },
                        },
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [-122.404, 37.786]},
                            "properties": {
                                "asset_id": "GH-1",
                                "asset_type": "hospital",
                                "name": "Geo Hosp",
                            },
                        },
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[-122.405, 37.785], [-122.404, 37.786]],
                            },
                            "properties": {
                                "dependency_id": "DEP-GEO-1",
                                "source_asset_id": "GP-1",
                                "target_asset_id": "GH-1",
                                "dependency_type": "electricity",
                                "mode": "hard",
                            },
                        },
                    ],
                },
            },
        )
        assert geo_resp.status_code == 200
        assert geo_resp.json()["asset_count"] == 2
        assert geo_resp.json()["dependency_count"] == 1
