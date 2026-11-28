"""CLI utility to validate and load a synthetic district fixture into the repository."""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from packages.graph import load_fixture_dir
from packages.persistence import PostgresRunRepository


async def load_into_postgres(fixture_path: Path, database_url: str) -> None:
    district, scenario, _interventions = load_fixture_dir(fixture_path)
    repo = PostgresRunRepository(database_url)
    try:
        await repo.save_project(district)
        await repo.save_scenario(district.project_id, scenario)
    finally:
        await repo.engine.dispose()
    print(
        f"Loaded synthetic fixture '{district.project_id}' "
        f"({len(district.assets)} assets, {len(district.dependencies)} dependencies) "
        f"and scenario '{scenario.scenario_id}'."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load AFTERSHOCK synthetic fixture")
    parser.add_argument("fixture_dir", help="Path to fixture directory (e.g. fixtures/district_v1)")
    args = parser.parse_args()

    fixture_path = Path(args.fixture_dir)
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        asyncio.run(load_into_postgres(fixture_path, database_url))
    else:
        district, scenario, interventions = load_fixture_dir(fixture_path)
        print(
            f"Validated synthetic fixture '{district.project_id}' "
            f"({len(district.assets)} assets, {len(district.dependencies)} dependencies, "
            f"scenario '{scenario.scenario_id}', {len(interventions)} interventions). "
            "Set DATABASE_URL to persist to PostgreSQL."
        )


if __name__ == "__main__":
    main()
