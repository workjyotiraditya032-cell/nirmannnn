"""Initial AFTERSHOCK PostgreSQL + PostGIS schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-28
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
    op.execute(
        """
        CREATE TABLE projects (
            project_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            synthetic_disclaimer TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )
    op.execute(
        """
        CREATE TABLE assets (
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            asset_id TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            name TEXT NOT NULL,
            position geometry(Point, 0),
            config JSONB NOT NULL,
            PRIMARY KEY (project_id, asset_id)
        );
        """
    )
    op.execute(
        """
        CREATE TABLE dependencies (
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            dependency_id TEXT NOT NULL,
            source_asset_id TEXT NOT NULL,
            target_asset_id TEXT NOT NULL,
            dependency_type TEXT NOT NULL,
            mode TEXT NOT NULL,
            config JSONB NOT NULL,
            PRIMARY KEY (project_id, dependency_id)
        );
        """
    )
    op.execute(
        """
        CREATE TABLE scenarios (
            scenario_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            definition JSONB NOT NULL,
            definition_hash TEXT NOT NULL
        );
        """
    )
    op.execute(
        """
        CREATE TABLE simulation_runs (
            run_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            seed BIGINT NOT NULL,
            simulator_version TEXT NOT NULL,
            manifest JSONB NOT NULL,
            started_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ
        );
        """
    )
    op.execute(
        """
        CREATE TABLE simulation_events (
            run_id TEXT NOT NULL REFERENCES simulation_runs(run_id) ON DELETE CASCADE,
            sequence BIGINT NOT NULL,
            event_id TEXT NOT NULL,
            tick INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            asset_id TEXT,
            cause_code TEXT NOT NULL,
            payload JSONB NOT NULL,
            PRIMARY KEY (run_id, sequence),
            UNIQUE(event_id)
        );
        """
    )
    op.execute("CREATE INDEX idx_events_run_tick ON simulation_events(run_id, tick);")
    op.execute(
        """
        CREATE TABLE run_snapshots (
            run_id TEXT NOT NULL REFERENCES simulation_runs(run_id) ON DELETE CASCADE,
            tick INTEGER NOT NULL,
            sequence BIGINT NOT NULL,
            snapshot JSONB NOT NULL,
            PRIMARY KEY (run_id, tick)
        );
        """
    )
    op.execute(
        """
        CREATE TABLE run_metrics (
            run_id TEXT PRIMARY KEY REFERENCES simulation_runs(run_id) ON DELETE CASCADE,
            metrics JSONB NOT NULL
        );
        """
    )
    op.execute(
        """
        CREATE TABLE comparisons (
            comparison_id TEXT PRIMARY KEY,
            payload JSONB NOT NULL
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS comparisons;")
    op.execute("DROP TABLE IF EXISTS run_metrics;")
    op.execute("DROP TABLE IF EXISTS run_snapshots;")
    op.execute("DROP TABLE IF EXISTS simulation_events;")
    op.execute("DROP TABLE IF EXISTS simulation_runs;")
    op.execute("DROP TABLE IF EXISTS scenarios;")
    op.execute("DROP TABLE IF EXISTS dependencies;")
    op.execute("DROP TABLE IF EXISTS assets;")
    op.execute("DROP TABLE IF EXISTS projects;")
