import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "observation_contract.schema.json"


class SchemaValidationError(AssertionError):
    pass


class FocusedDraft202012Validator:
    """Minimal JSON Schema validator for the keywords used by this artifact."""

    def __init__(self, schema):
        self.schema = schema

    def validate(self, instance):
        self._validate_schema(self.schema, instance, "$")

    def _resolve_ref(self, ref):
        if not ref.startswith("#/"):
            raise SchemaValidationError(f"unsupported ref {ref}")
        node = self.schema
        for part in ref[2:].split("/"):
            node = node[part]
        return node

    def _validate_schema(self, schema, instance, path):
        if "$ref" in schema:
            self._validate_schema(self._resolve_ref(schema["$ref"]), instance, path)
            return

        if "anyOf" in schema:
            errors = []
            for option in schema["anyOf"]:
                try:
                    self._validate_schema(option, instance, path)
                    return
                except SchemaValidationError as exc:
                    errors.append(str(exc))
            raise SchemaValidationError(f"{path} did not match anyOf: {errors}")

        if "const" in schema and instance != schema["const"]:
            raise SchemaValidationError(f"{path} expected const {schema['const']!r}")

        if "enum" in schema and instance not in schema["enum"]:
            raise SchemaValidationError(f"{path} expected one of {schema['enum']!r}")

        if "type" in schema:
            self._validate_type(schema["type"], instance, path)

        if isinstance(instance, str) and len(instance) < schema.get("minLength", 0):
            raise SchemaValidationError(f"{path} shorter than minLength")

        if isinstance(instance, (int, float)) and "minimum" in schema and instance < schema["minimum"]:
            raise SchemaValidationError(f"{path} below minimum")

        if isinstance(instance, list):
            if "minItems" in schema and len(instance) < schema["minItems"]:
                raise SchemaValidationError(f"{path} has too few items")
            if "maxItems" in schema and len(instance) > schema["maxItems"]:
                raise SchemaValidationError(f"{path} has too many items")
            for index, item in enumerate(instance):
                if "items" in schema:
                    self._validate_schema(schema["items"], item, f"{path}[{index}]")

        if isinstance(instance, dict):
            for required in schema.get("required", []):
                if required not in instance:
                    raise SchemaValidationError(f"{path} missing required property {required}")

            properties = schema.get("properties", {})
            if schema.get("additionalProperties") is False:
                extras = set(instance) - set(properties)
                if extras:
                    raise SchemaValidationError(f"{path} has additional properties {sorted(extras)!r}")

            for key, subschema in properties.items():
                if key in instance:
                    self._validate_schema(subschema, instance[key], f"{path}.{key}")

        for subschema in schema.get("allOf", []):
            if self._matches_if(subschema.get("if"), instance):
                self._validate_schema(subschema["then"], instance, path)

    def _matches_if(self, if_schema, instance):
        if if_schema is None:
            return True
        try:
            self._validate_schema(if_schema, instance, "$")
            return True
        except SchemaValidationError:
            return False

    def _validate_type(self, expected, instance, path):
        type_checks = {
            "object": lambda value: isinstance(value, dict),
            "array": lambda value: isinstance(value, list),
            "string": lambda value: isinstance(value, str),
            "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": lambda value: isinstance(value, bool),
            "null": lambda value: value is None,
        }
        if not type_checks[expected](instance):
            raise SchemaValidationError(f"{path} expected type {expected}")


def valid_inspect_side_contract():
    return {
        "schema_version": "1.0.0",
        "contract_id": "contract-inspect-001",
        "task_instance_id": "inspect-side-001",
        "command_text": "Check behind that building",
        "task_type": "inspect_side",
        "created_at": "2026-06-07T09:00:00Z",
        "target": {
            "entity_id": "bldg_apartment_east",
            "entity_type": "building",
            "label": "Apartment East"
        },
        "side": "behind",
        "roi": None,
        "selected_reference_frame": "current_camera_view",
        "viewpoint_policy": {
            "mode": "side_view",
            "altitude_m": 35,
            "standoff_m": 18
        },
        "constraints": {
            "safety_profile_id": "default-sitl",
            "requires_operator_approval": True
        },
        "ambiguity_candidates": [
                {
                    "candidate_id": "bldg_apartment_east",
                    "candidate_type": "building",
                    "source": "simulator_world_model_camera_projection"
                }
        ]
    }


def valid_show_surroundings_contract():
    contract = valid_inspect_side_contract()
    contract.update(
        {
            "contract_id": "contract-surroundings-001",
            "task_instance_id": "show-surroundings-001",
            "command_text": "Show surroundings from above that building",
            "task_type": "show_surroundings",
            "target": {
                "entity_id": "bldg_apartment_east",
                "entity_type": "building",
                "label": "Apartment East"
            },
            "side": "above",
            "roi": None,
            "selected_reference_frame": "current_camera_view",
            "viewpoint_policy": {
                "mode": "orbit",
                "altitude_m": 50,
                "standoff_m": 25
            },
            "ambiguity_candidates": [
                {
                    "candidate_id": "bldg_apartment_east",
                    "candidate_type": "building",
                    "source": "simulator_world_model_camera_projection"
                }
            ],
        }
    )
    return contract


def valid_return_to_launch_contract():
    contract = valid_inspect_side_contract()
    contract.update(
        {
            "contract_id": "contract-rtl-001",
            "task_instance_id": "return-to-launch-001",
            "command_text": "Return to launch",
            "task_type": "return_to_launch",
            "target": None,
            "side": None,
            "roi": None,
            "selected_reference_frame": "launch_frame",
            "viewpoint_policy": None,
            "ambiguity_candidates": [],
        }
    )
    return contract


def valid_zoom_roi_contract():
    contract = valid_inspect_side_contract()
    contract.update(
        {
            "contract_id": "contract-zoom-roi-001",
            "task_instance_id": "zoom-roi-001",
            "command_text": "Zoom in on that area",
            "task_type": "zoom_roi",
            "target": None,
            "side": None,
            "roi": {
                "roi_id": "roi_target_rooftop_01_camera_view_alpha",
                "label": "Rooftop signal zoom ROI",
                "source_overlay_id": "target_rooftop_01"
            },
            "selected_reference_frame": "current_camera_view",
            "viewpoint_policy": {
                "mode": "roi_zoom",
                "altitude_m": 32,
                "standoff_m": 8
            },
            "ambiguity_candidates": [
                {
                    "candidate_id": "roi_target_rooftop_01_camera_view_alpha",
                    "candidate_type": "roi",
                    "source": "simulator_world_model_camera_projection"
                }
            ],
        }
    )
    return contract


class ObservationContractSchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads(SCHEMA_PATH.read_text())
        cls.validator = FocusedDraft202012Validator(cls.schema)

    def test_schema_declares_version_metadata(self):
        self.assertEqual("1.0.0", self.schema["properties"]["schema_version"]["const"])
        self.assertIn("schema_version", self.schema["required"])

    def test_valid_base_observation_contract_passes_schema_validation(self):
        self.validator.validate(valid_inspect_side_contract())

    def test_valid_inspect_side_contract_passes_task_specific_validation(self):
        contract = valid_inspect_side_contract()

        self.validator.validate(contract)

    def test_invalid_inspect_side_contracts_fail_task_specific_validation(self):
        invalid_examples = []

        null_target = valid_inspect_side_contract()
        null_target["target"] = None
        invalid_examples.append(("null_target", null_target))

        null_side = valid_inspect_side_contract()
        null_side["side"] = None
        invalid_examples.append(("null_side", null_side))

        above_side = valid_inspect_side_contract()
        above_side["side"] = "above"
        invalid_examples.append(("above_side", above_side))

        map_reference_frame = valid_inspect_side_contract()
        map_reference_frame["selected_reference_frame"] = "incident_map"
        invalid_examples.append(("map_reference_frame", map_reference_frame))

        null_viewpoint_policy = valid_inspect_side_contract()
        null_viewpoint_policy["viewpoint_policy"] = None
        invalid_examples.append(("null_viewpoint_policy", null_viewpoint_policy))

        no_camera_overlay_candidates = valid_inspect_side_contract()
        no_camera_overlay_candidates["ambiguity_candidates"] = []
        invalid_examples.append(("no_camera_overlay_candidates", no_camera_overlay_candidates))

        null_camera_overlay_candidates = valid_inspect_side_contract()
        null_camera_overlay_candidates["ambiguity_candidates"] = None
        invalid_examples.append(("null_camera_overlay_candidates", null_camera_overlay_candidates))

        for label, invalid_contract in invalid_examples:
            with self.subTest(label=label):
                with self.assertRaises(SchemaValidationError):
                    self.validator.validate(invalid_contract)

    def test_valid_show_surroundings_contract_passes_task_specific_validation(self):
        self.validator.validate(valid_show_surroundings_contract())

    def test_invalid_show_surroundings_contracts_fail_task_specific_validation(self):
        invalid_examples = []

        null_target = valid_show_surroundings_contract()
        null_target["target"] = None
        invalid_examples.append(("null_target", null_target))

        side_from_inspect_task = valid_show_surroundings_contract()
        side_from_inspect_task["side"] = "behind"
        invalid_examples.append(("side_from_inspect_task", side_from_inspect_task))

        roi_selection = valid_show_surroundings_contract()
        roi_selection["roi"] = {
            "roi_id": "roi_target_rooftop_01_camera_view_alpha",
            "label": "Rooftop signal zoom ROI",
            "source_overlay_id": "target_rooftop_01"
        }
        invalid_examples.append(("roi_selection", roi_selection))

        map_reference_frame = valid_show_surroundings_contract()
        map_reference_frame["selected_reference_frame"] = "incident_map"
        invalid_examples.append(("map_reference_frame", map_reference_frame))

        null_viewpoint_policy = valid_show_surroundings_contract()
        null_viewpoint_policy["viewpoint_policy"] = None
        invalid_examples.append(("null_viewpoint_policy", null_viewpoint_policy))

        no_camera_overlay_candidates = valid_show_surroundings_contract()
        no_camera_overlay_candidates["ambiguity_candidates"] = []
        invalid_examples.append(("no_camera_overlay_candidates", no_camera_overlay_candidates))

        null_camera_overlay_candidates = valid_show_surroundings_contract()
        null_camera_overlay_candidates["ambiguity_candidates"] = None
        invalid_examples.append(("null_camera_overlay_candidates", null_camera_overlay_candidates))

        for label, invalid_contract in invalid_examples:
            with self.subTest(label=label):
                with self.assertRaises(SchemaValidationError):
                    self.validator.validate(invalid_contract)

    def test_valid_return_to_launch_contract_passes_task_specific_validation(self):
        self.validator.validate(valid_return_to_launch_contract())

        nullable_candidates = valid_return_to_launch_contract()
        nullable_candidates["selected_reference_frame"] = None
        nullable_candidates["ambiguity_candidates"] = None
        self.validator.validate(nullable_candidates)

    def test_invalid_return_to_launch_contracts_fail_task_specific_validation(self):
        invalid_examples = []

        target_selection = valid_return_to_launch_contract()
        target_selection["target"] = {
            "entity_id": "bldg_apartment_east",
            "entity_type": "building",
            "label": "Apartment East"
        }
        invalid_examples.append(("target_selection", target_selection))

        side_selection = valid_return_to_launch_contract()
        side_selection["side"] = "behind"
        invalid_examples.append(("side_selection", side_selection))

        roi_selection = valid_return_to_launch_contract()
        roi_selection["roi"] = {
            "roi_id": "roi_target_rooftop_01_camera_view_alpha",
            "label": "Rooftop signal zoom ROI",
            "source_overlay_id": "target_rooftop_01"
        }
        invalid_examples.append(("roi_selection", roi_selection))

        camera_reference_frame = valid_return_to_launch_contract()
        camera_reference_frame["selected_reference_frame"] = "current_camera_view"
        invalid_examples.append(("camera_reference_frame", camera_reference_frame))

        viewpoint_policy = valid_return_to_launch_contract()
        viewpoint_policy["viewpoint_policy"] = {
            "mode": "side_view",
            "altitude_m": 35,
            "standoff_m": 18
        }
        invalid_examples.append(("viewpoint_policy", viewpoint_policy))

        camera_overlay_candidates = valid_return_to_launch_contract()
        camera_overlay_candidates["ambiguity_candidates"] = [
            {
                "candidate_id": "bldg_apartment_east",
                "candidate_type": "building",
                "source": "simulator_world_model_camera_projection"
            }
        ]
        invalid_examples.append(("camera_overlay_candidates", camera_overlay_candidates))

        for label, invalid_contract in invalid_examples:
            with self.subTest(label=label):
                with self.assertRaises(SchemaValidationError):
                    self.validator.validate(invalid_contract)

    def test_valid_zoom_roi_contract_passes_task_specific_validation(self):
        self.validator.validate(valid_zoom_roi_contract())

    def test_invalid_zoom_roi_contracts_fail_task_specific_validation(self):
        invalid_examples = []

        target_selection = valid_zoom_roi_contract()
        target_selection["target"] = {
            "entity_id": "bldg_apartment_east",
            "entity_type": "building",
            "label": "Apartment East"
        }
        invalid_examples.append(("target_selection", target_selection))

        side_selection = valid_zoom_roi_contract()
        side_selection["side"] = "behind"
        invalid_examples.append(("side_selection", side_selection))

        null_roi = valid_zoom_roi_contract()
        null_roi["roi"] = None
        invalid_examples.append(("null_roi", null_roi))

        missing_roi_overlay_source = valid_zoom_roi_contract()
        missing_roi_overlay_source["roi"].pop("source_overlay_id")
        invalid_examples.append(("missing_roi_overlay_source", missing_roi_overlay_source))

        map_reference_frame = valid_zoom_roi_contract()
        map_reference_frame["selected_reference_frame"] = "incident_map"
        invalid_examples.append(("map_reference_frame", map_reference_frame))

        side_view_policy = valid_zoom_roi_contract()
        side_view_policy["viewpoint_policy"]["mode"] = "side_view"
        invalid_examples.append(("side_view_policy", side_view_policy))

        null_viewpoint_policy = valid_zoom_roi_contract()
        null_viewpoint_policy["viewpoint_policy"] = None
        invalid_examples.append(("null_viewpoint_policy", null_viewpoint_policy))

        no_camera_overlay_candidates = valid_zoom_roi_contract()
        no_camera_overlay_candidates["ambiguity_candidates"] = []
        invalid_examples.append(("no_camera_overlay_candidates", no_camera_overlay_candidates))

        null_camera_overlay_candidates = valid_zoom_roi_contract()
        null_camera_overlay_candidates["ambiguity_candidates"] = None
        invalid_examples.append(("null_camera_overlay_candidates", null_camera_overlay_candidates))

        building_candidate = valid_zoom_roi_contract()
        building_candidate["ambiguity_candidates"] = [
            {
                "candidate_id": "bldg_apartment_east",
                "candidate_type": "building",
                "source": "simulator_world_model_camera_projection"
            }
        ]
        invalid_examples.append(("building_candidate", building_candidate))

        for label, invalid_contract in invalid_examples:
            with self.subTest(label=label):
                with self.assertRaises(SchemaValidationError):
                    self.validator.validate(invalid_contract)

    def test_invalid_base_observation_contracts_fail_schema_validation(self):
        invalid_examples = []

        missing_version = valid_inspect_side_contract()
        missing_version.pop("schema_version")
        invalid_examples.append(missing_version)

        invalid_task = valid_inspect_side_contract()
        invalid_task["task_type"] = "survey_everything"
        invalid_examples.append(invalid_task)

        missing_command = valid_inspect_side_contract()
        missing_command["command_text"] = ""
        invalid_examples.append(missing_command)

        extra_property = valid_inspect_side_contract()
        extra_property["unmodeled_autonomy"] = True
        invalid_examples.append(extra_property)

        for invalid_contract in invalid_examples:
            with self.subTest(task_type=invalid_contract.get("task_type")):
                with self.assertRaises(SchemaValidationError):
                    self.validator.validate(invalid_contract)


if __name__ == "__main__":
    unittest.main()
