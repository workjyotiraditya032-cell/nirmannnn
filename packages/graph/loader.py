"""Fixture loader with JSON Schema 2020-12 and Pydantic validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError as PydanticValidationError

from packages.domain import (
    Asset,
    Dependency,
    DistrictModel,
    Intervention,
    InvalidModelError,
    InvalidScenarioError,
    Scenario,
)
from packages.graph.builder import build_graph

_DEFAULT_SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "schemas"


def _load_schema(schema_name: str, schemas_dir: Path | None = None) -> dict[str, Any]:
    root = schemas_dir or _DEFAULT_SCHEMAS_DIR
    schema_path = root / schema_name
    if not schema_path.exists():
        raise InvalidModelError(f"Missing JSON schema file: {schema_path}")
    return cast(dict[str, Any], json.loads(schema_path.read_text(encoding="utf-8")))


def validate_against_schema(
    payload: dict[str, Any],
    schema_name: str,
    schemas_dir: Path | None = None,
) -> None:
    schema = _load_schema(schema_name, schemas_dir)
    validator = Draft202012Validator(schema)
    try:
        validator.validate(payload)
    except JsonSchemaValidationError as exc:
        raise InvalidModelError(f"Schema validation failed ({schema_name}): {exc.message}") from exc


def load_district_dict(
    raw: dict[str, Any],
    validate_json_schema: bool = True,
    schemas_dir: Path | None = None,
) -> DistrictModel:
    """Validate and construct a DistrictModel from a raw dictionary."""
    if not isinstance(raw, dict):
        raise InvalidModelError("District payload must be a JSON object")

    raw_assets = raw.get("assets")
    raw_deps = raw.get("dependencies")
    if not isinstance(raw_assets, list) or not isinstance(raw_deps, list):
        raise InvalidModelError("District payload must include 'assets' and 'dependencies' lists")

    if validate_json_schema:
        for item in raw_assets:
            validate_against_schema(item, "asset.schema.json", schemas_dir)
        for item in raw_deps:
            validate_against_schema(item, "dependency.schema.json", schemas_dir)

    try:
        assets = [Asset.model_validate(item) for item in raw_assets]
        dependencies = [Dependency.model_validate(item) for item in raw_deps]
        model = DistrictModel(
            project_id=str(raw.get("project_id", "DISTRICT-V1")),
            name=str(raw.get("name", "Synthetic District")),
            synthetic_disclaimer=str(
                raw.get(
                    "synthetic_disclaimer",
                    "Synthetic resilience prototype data only. Not operational infrastructure.",
                )
            ),
            assets=assets,
            dependencies=dependencies,
        )
    except PydanticValidationError as exc:
        raise InvalidModelError(f"District Pydantic validation failed: {exc}") from exc

    # Enforce graph integrity (duplicate IDs, unknown source/target, bounds)
    build_graph(model.assets, model.dependencies)
    return model


def load_scenario_dict(
    raw: dict[str, Any],
    validate_json_schema: bool = True,
    schemas_dir: Path | None = None,
) -> Scenario:
    if validate_json_schema:
        validate_against_schema(raw, "scenario.schema.json", schemas_dir)
    try:
        return Scenario.model_validate(raw)
    except PydanticValidationError as exc:
        raise InvalidScenarioError(f"Scenario validation failed: {exc}") from exc


def load_interventions_list(
    raw_items: list[dict[str, Any]],
    known_asset_ids: set[str] | None = None,
    validate_json_schema: bool = True,
    schemas_dir: Path | None = None,
) -> list[Intervention]:
    interventions: list[Intervention] = []
    seen_ids: set[str] = set()
    for item in raw_items:
        if validate_json_schema:
            validate_against_schema(item, "intervention.schema.json", schemas_dir)
        try:
            intervention = Intervention.model_validate(item)
        except PydanticValidationError as exc:
            raise InvalidModelError(f"Intervention validation failed: {exc}") from exc
        if intervention.intervention_id in seen_ids:
            raise InvalidModelError(f"Duplicate intervention_id: {intervention.intervention_id}")
        seen_ids.add(intervention.intervention_id)
        if known_asset_ids is not None and intervention.target_asset_id not in known_asset_ids:
            raise InvalidModelError(
                f"Intervention {intervention.intervention_id} targets unknown asset "
                f"{intervention.target_asset_id}"
            )
        interventions.append(intervention)
    return interventions


def load_fixture_dir(
    fixture_dir: Path | str,
    schemas_dir: Path | None = None,
) -> tuple[DistrictModel, Scenario, list[Intervention]]:
    """Load district.json, scenario.json, and optional interventions.json from a fixture folder."""
    path = Path(fixture_dir)
    district_path = path / "district.json"
    scenario_path = path / "scenario.json"
    interventions_path = path / "interventions.json"

    if not district_path.exists():
        raise InvalidModelError(f"Missing district.json in {path}")
    if not scenario_path.exists():
        raise InvalidScenarioError(f"Missing scenario.json in {path}")

    district_raw = json.loads(district_path.read_text(encoding="utf-8"))
    scenario_raw = json.loads(scenario_path.read_text(encoding="utf-8"))

    district = load_district_dict(district_raw, validate_json_schema=True, schemas_dir=schemas_dir)
    scenario = load_scenario_dict(scenario_raw, validate_json_schema=True, schemas_dir=schemas_dir)

    interventions: list[Intervention] = []
    if interventions_path.exists():
        raw_int = json.loads(interventions_path.read_text(encoding="utf-8"))
        known_ids = {a.asset_id for a in district.assets}
        interventions = load_interventions_list(
            raw_int,
            known_asset_ids=known_ids,
            validate_json_schema=True,
            schemas_dir=schemas_dir,
        )

    return district, scenario, interventions
