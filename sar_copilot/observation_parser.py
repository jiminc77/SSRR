"""Deterministic Observation Contract parser for Milestone 3."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

from sar_copilot.disaster_world import world_payload


SCHEMA_VERSION = "1.0.0"
PARSER_MODE = "deterministic_seed2_world_v1"
CREATED_AT = "2026-06-07T00:00:00Z"
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "observation_contract.schema.json"
CAMERA_PROJECTION_SOURCE = "simulator_world_model_camera_projection"
DEFAULT_BUILDING_ID = "bldg_apartment_east"
DEFAULT_TARGET_ID = "target_rooftop_01"
ZOOM_ROI_ID = "roi_target_rooftop_01_camera_view_alpha"


class ObservationContractValidationError(ValueError):
    """Raised when a generated contract fails the focused schema validator."""


@dataclass(frozen=True)
class ParseResult:
    """Parser result that can be serialized directly by the API layer."""

    ok: bool
    status_code: int
    command_text: str
    normalized_command: str
    schema_valid: bool
    parser_trace: dict[str, Any]
    observation_contract: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def to_payload(self) -> dict[str, Any]:
        payload = {
            "command_text": self.command_text,
            "normalized_command": self.normalized_command,
            "schema_valid": self.schema_valid,
            "parser_trace": deepcopy(self.parser_trace),
            "observation_contract": deepcopy(self.observation_contract),
        }
        if self.error is not None:
            payload["error"] = deepcopy(self.error)
        return payload


def parse_command(
    command_text: str,
    selection_context: dict[str, Any] | None = None,
) -> ParseResult:
    """Parse a supported operator command into an Observation Contract."""

    command = str(command_text)
    normalized = normalize_command(command)
    world = world_payload()

    command_builders = {
        "check behind that building": _build_inspect_side_contract,
        "show surroundings from above that building": _build_show_surroundings_contract,
        "return to launch": _build_return_to_launch_contract,
        "zoom in on that area": _build_zoom_roi_contract,
    }
    builder = command_builders.get(normalized)
    if builder is None:
        trace = _base_trace(command, normalized, "unsupported")
        trace.update(
            {
                "matched_command": None,
                "schema_validation_status": "not_run",
                "error_reason": "unsupported_command",
            }
        )
        return ParseResult(
            ok=False,
            status_code=400,
            command_text=command,
            normalized_command=normalized,
            schema_valid=False,
            parser_trace=trace,
            observation_contract=None,
            error={
                "code": "unsupported_command",
                "message": "Unsupported command for Milestone 3 deterministic parser.",
                "supported_commands": supported_commands(),
            },
        )

    contract = builder(command, normalized, world, selection_context or {})
    validate_observation_contract(contract)
    trace = _success_trace(command, normalized, contract, world)
    return ParseResult(
        ok=True,
        status_code=200,
        command_text=command,
        normalized_command=normalized,
        schema_valid=True,
        parser_trace=trace,
        observation_contract=contract,
    )


def normalize_command(command_text: str) -> str:
    """Return deterministic lowercase whitespace-normalized command text."""

    return re.sub(r"\s+", " ", str(command_text).strip().lower())


def supported_commands() -> list[str]:
    return [
        "Check behind that building",
        "Show surroundings from above that building",
        "Return to launch",
        "Zoom in on that area",
    ]


def validate_observation_contract(contract: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    _FocusedSchemaValidator(schema).validate(contract)


def _build_inspect_side_contract(
    command_text: str,
    normalized: str,
    world: dict[str, Any],
    selection_context: dict[str, Any],
) -> dict[str, Any]:
    building = _selected_camera_building(world, selection_context)
    return _base_contract(command_text, normalized, "inspect_side") | {
        "target": _world_entity_ref(building),
        "side": "behind",
        "roi": None,
        "selected_reference_frame": "current_camera_view",
        "viewpoint_policy": {
            "mode": "side_view",
            "altitude_m": 35,
            "standoff_m": 18,
        },
        "ambiguity_candidates": _camera_building_candidates(world),
    }


def _build_show_surroundings_contract(
    command_text: str,
    normalized: str,
    world: dict[str, Any],
    selection_context: dict[str, Any],
) -> dict[str, Any]:
    building = _selected_camera_building(world, selection_context)
    return _base_contract(command_text, normalized, "show_surroundings") | {
        "target": _world_entity_ref(building),
        "side": "above",
        "roi": None,
        "selected_reference_frame": "current_camera_view",
        "viewpoint_policy": {
            "mode": "orbit",
            "altitude_m": 50,
            "standoff_m": 25,
        },
        "ambiguity_candidates": _camera_building_candidates(world),
    }


def _build_return_to_launch_contract(
    command_text: str,
    normalized: str,
    world: dict[str, Any],
    selection_context: dict[str, Any],
) -> dict[str, Any]:
    del world, selection_context
    return _base_contract(command_text, normalized, "return_to_launch") | {
        "target": None,
        "side": None,
        "roi": None,
        "selected_reference_frame": "launch_frame",
        "viewpoint_policy": None,
        "ambiguity_candidates": [],
    }


def _build_zoom_roi_contract(
    command_text: str,
    normalized: str,
    world: dict[str, Any],
    selection_context: dict[str, Any],
) -> dict[str, Any]:
    del selection_context
    target = _entity_by_id(world["search_targets"], DEFAULT_TARGET_ID)
    roi = _roi_from_target(target)
    return _base_contract(command_text, normalized, "zoom_roi") | {
        "target": None,
        "side": None,
        "roi": roi,
        "selected_reference_frame": "current_camera_view",
        "viewpoint_policy": {
            "mode": "roi_zoom",
            "altitude_m": 32,
            "standoff_m": 8,
        },
        "ambiguity_candidates": [
            {
                "candidate_id": roi["roi_id"],
                "candidate_type": "roi",
                "source": CAMERA_PROJECTION_SOURCE,
            }
        ],
    }


def _base_contract(command_text: str, normalized: str, task_type: str) -> dict[str, Any]:
    slug = normalized.replace(" ", "-")
    return {
        "schema_version": SCHEMA_VERSION,
        "contract_id": f"contract-{slug}",
        "task_instance_id": f"task-{slug}",
        "command_text": command_text,
        "task_type": task_type,
        "created_at": CREATED_AT,
        "constraints": {
            "safety_profile_id": "default-sitl",
            "requires_operator_approval": True,
        },
    }


def _selected_camera_building(
    world: dict[str, Any],
    selection_context: dict[str, Any],
) -> dict[str, Any]:
    visible_ids = set(world["camera_view"]["visible_building_ids"])
    selected_id = selection_context.get("selected_entity_id") or selection_context.get("building_entity_id")
    if selected_id in visible_ids:
        return _entity_by_id(world["buildings"], selected_id)
    return _entity_by_id(world["buildings"], DEFAULT_BUILDING_ID)


def _camera_building_candidates(world: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "candidate_id": building_id,
            "candidate_type": "building",
            "source": CAMERA_PROJECTION_SOURCE,
        }
        for building_id in world["camera_view"]["visible_building_ids"]
    ]


def _world_entity_ref(entity: dict[str, Any]) -> dict[str, str]:
    return {
        "entity_id": entity["id"],
        "entity_type": "building",
        "label": entity["label"],
    }


def _roi_from_target(target: dict[str, Any]) -> dict[str, str]:
    return {
        "roi_id": ZOOM_ROI_ID,
        "label": f"{target['label']} zoom ROI",
        "source_overlay_id": target["id"],
    }


def _entity_by_id(items: list[dict[str, Any]], entity_id: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == entity_id:
            return item
    raise KeyError(f"missing world entity {entity_id}")


def _base_trace(command_text: str, normalized: str, task_type: str) -> dict[str, Any]:
    return {
        "parser_mode": PARSER_MODE,
        "command_text": command_text,
        "normalized_command": normalized,
        "task_type": task_type,
        "world_scenario_id": "urban_collapse_v1",
    }


def _success_trace(
    command_text: str,
    normalized: str,
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    candidates = contract["ambiguity_candidates"] or []
    trace = _base_trace(command_text, normalized, contract["task_type"])
    trace.update(
        {
            "matched_command": normalized,
            "contract_id": contract["contract_id"],
            "task_instance_id": contract["task_instance_id"],
            "selected_reference_frame": contract["selected_reference_frame"],
            "selected_world_id": _selected_world_id(contract),
            "candidate_ids": [candidate["candidate_id"] for candidate in candidates],
            "camera_view_id": world["camera_view"]["id"],
            "schema_version": SCHEMA_VERSION,
            "schema_validation_status": "passed",
            "schema_valid": True,
            "error_reason": None,
        }
    )
    return trace


def _selected_world_id(contract: dict[str, Any]) -> str | None:
    if contract["target"] is not None:
        return contract["target"]["entity_id"]
    if contract["roi"] is not None:
        return contract["roi"]["source_overlay_id"]
    return None


class _FocusedSchemaValidator:
    """Minimal JSON Schema validator for the Observation Contract schema."""

    def __init__(self, schema: dict[str, Any]):
        self.schema = schema

    def validate(self, instance: Any) -> None:
        self._validate_schema(self.schema, instance, "$")

    def _resolve_ref(self, ref: str) -> dict[str, Any]:
        if not ref.startswith("#/"):
            raise ObservationContractValidationError(f"unsupported ref {ref}")
        node: Any = self.schema
        for part in ref[2:].split("/"):
            node = node[part]
        return node

    def _validate_schema(self, schema: dict[str, Any], instance: Any, path: str) -> None:
        if "$ref" in schema:
            self._validate_schema(self._resolve_ref(schema["$ref"]), instance, path)
            return

        if "anyOf" in schema:
            errors = []
            for option in schema["anyOf"]:
                try:
                    self._validate_schema(option, instance, path)
                    return
                except ObservationContractValidationError as exc:
                    errors.append(str(exc))
            raise ObservationContractValidationError(f"{path} did not match anyOf: {errors}")

        if "const" in schema and instance != schema["const"]:
            raise ObservationContractValidationError(f"{path} expected const {schema['const']!r}")

        if "enum" in schema and instance not in schema["enum"]:
            raise ObservationContractValidationError(f"{path} expected one of {schema['enum']!r}")

        if "type" in schema:
            self._validate_type(schema["type"], instance, path)

        if isinstance(instance, str) and len(instance) < schema.get("minLength", 0):
            raise ObservationContractValidationError(f"{path} shorter than minLength")

        if isinstance(instance, (int, float)) and "minimum" in schema and instance < schema["minimum"]:
            raise ObservationContractValidationError(f"{path} below minimum")

        if isinstance(instance, list):
            if "minItems" in schema and len(instance) < schema["minItems"]:
                raise ObservationContractValidationError(f"{path} has too few items")
            if "maxItems" in schema and len(instance) > schema["maxItems"]:
                raise ObservationContractValidationError(f"{path} has too many items")
            for index, item in enumerate(instance):
                if "items" in schema:
                    self._validate_schema(schema["items"], item, f"{path}[{index}]")

        if isinstance(instance, dict):
            for required in schema.get("required", []):
                if required not in instance:
                    raise ObservationContractValidationError(
                        f"{path} missing required property {required}"
                    )

            properties = schema.get("properties", {})
            if schema.get("additionalProperties") is False:
                extras = set(instance) - set(properties)
                if extras:
                    raise ObservationContractValidationError(
                        f"{path} has additional properties {sorted(extras)!r}"
                    )

            for key, subschema in properties.items():
                if key in instance:
                    self._validate_schema(subschema, instance[key], f"{path}.{key}")

        for subschema in schema.get("allOf", []):
            if self._matches_if(subschema.get("if"), instance):
                self._validate_schema(subschema["then"], instance, path)

    def _matches_if(self, if_schema: dict[str, Any] | None, instance: Any) -> bool:
        if if_schema is None:
            return True
        try:
            self._validate_schema(if_schema, instance, "$")
            return True
        except ObservationContractValidationError:
            return False

    def _validate_type(self, expected: str, instance: Any, path: str) -> None:
        type_checks = {
            "object": lambda value: isinstance(value, dict),
            "array": lambda value: isinstance(value, list),
            "string": lambda value: isinstance(value, str),
            "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": lambda value: isinstance(value, bool),
            "null": lambda value: value is None,
        }
        if not type_checks[expected](instance):
            raise ObservationContractValidationError(f"{path} expected type {expected}")
