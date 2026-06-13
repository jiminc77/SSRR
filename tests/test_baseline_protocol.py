import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluation import BaselineProtocol, load_baseline_protocol


class BaselineProtocolTests(unittest.TestCase):
    def test_loads_expected_baseline_protocol_artifact(self) -> None:
        protocol = load_baseline_protocol()

        self.assertIsInstance(protocol, BaselineProtocol)
        self.assertEqual(protocol.schema_version, "baseline-protocol/v1")
        self.assertEqual(protocol.timing_rules["unit"], "seconds")
        self.assertEqual(
            protocol.timing_rules["measurement_window"]["start_event"]["id"],
            "operator_begins_task_setup",
        )
        self.assertEqual(
            protocol.timing_rules["measurement_window"]["stop_event"]["id"],
            "mission_preview_ready_for_approval",
        )
        self.assertEqual(
            protocol.baseline_tool_assumptions["tool_name"],
            "manual_qgroundcontrol_style_setup",
        )
        self.assertIn("interaction_count", protocol.per_task_measurements)
        self.assertEqual(protocol.aggregate_reduction["minimum_required_fraction"], 0.30)

    def test_parsed_protocol_has_required_top_level_key_types(self) -> None:
        protocol = load_baseline_protocol()

        self.assertIsInstance(protocol.schema_version, str)
        self.assertIsInstance(protocol.timing_rules, dict)
        self.assertIsInstance(protocol.interaction_count_rules, dict)
        self.assertIsInstance(protocol.baseline_tool_assumptions, dict)
        self.assertIsInstance(protocol.per_task_measurements, list)
        self.assertIsInstance(protocol.per_task_recording_format, dict)
        self.assertIsInstance(protocol.aggregate_reduction, dict)

    def test_timing_start_and_stop_events_are_structured_and_testable(self) -> None:
        protocol = load_baseline_protocol()
        measurement_window = protocol.timing_rules["measurement_window"]

        for event_name in ("start_event", "stop_event"):
            event = measurement_window[event_name]
            self.assertIsInstance(event, dict)
            self.assertIsInstance(event["id"], str)
            self.assertIsInstance(event["actor"], str)
            self.assertIsInstance(event["occurs_when"], str)
            self.assertTrue(event["id"])
            self.assertTrue(event["actor"])
            self.assertTrue(event["occurs_when"])

    def test_interaction_count_rules_are_structured_and_schema_validated(self) -> None:
        protocol = load_baseline_protocol()
        rules = protocol.interaction_count_rules

        self.assertEqual(rules["counting_unit"], "operator_action")
        self.assertGreaterEqual(len(rules["counted_events"]), 4)
        self.assertEqual(rules["counted_events"][0]["id"], "command_submission")
        self.assertEqual(rules["counted_events"][0]["count_increment"], 1)

        for event in rules["counted_events"]:
            self.assertIsInstance(event, dict)
            self.assertIsInstance(event["id"], str)
            self.assertIsInstance(event["actor"], str)
            self.assertIsInstance(event["count_increment"], int)
            self.assertIsInstance(event["counted_when"], str)
            self.assertGreater(event["count_increment"], 0)
            self.assertTrue(event["id"])
            self.assertTrue(event["actor"])
            self.assertTrue(event["counted_when"])

        for event in rules["excluded_events"]:
            self.assertIsInstance(event, dict)
            self.assertIsInstance(event["id"], str)
            self.assertIsInstance(event["excluded_when"], str)
            self.assertTrue(event["id"])
            self.assertTrue(event["excluded_when"])

    def test_baseline_tool_assumptions_are_structured_and_testable(self) -> None:
        protocol = load_baseline_protocol()
        assumptions = protocol.baseline_tool_assumptions

        self.assertEqual(
            assumptions["operator_interface"],
            "QGroundControl-style mission planning with manual waypoint placement",
        )
        self.assertIn("camera-overlay candidate selection", assumptions["disallowed_assistance"])
        self.assertIn("place or adjust mission waypoints", assumptions["operator_actions"])
        self.assertIsInstance(assumptions["allowed_information"], list)
        self.assertIsInstance(assumptions["disallowed_assistance"], list)
        self.assertIsInstance(assumptions["operator_actions"], list)

    def test_per_task_recording_format_is_structured_and_schema_validated(self) -> None:
        protocol = load_baseline_protocol()
        recording_format = protocol.per_task_recording_format

        self.assertEqual(recording_format["record_type"], "baseline_task_measurement")
        required_fields = recording_format["required_fields"]
        self.assertEqual(required_fields["task_id"]["type"], "string")
        self.assertEqual(required_fields["workflow"]["type"], "string")
        self.assertIn(
            "manual_qgroundcontrol_style_setup",
            required_fields["workflow"]["allowed_values"],
        )
        self.assertIn(
            "operator_copilot",
            required_fields["workflow"]["allowed_values"],
        )
        self.assertEqual(required_fields["setup_time_seconds"]["type"], "number")
        self.assertEqual(required_fields["interaction_count"]["type"], "integer")
        self.assertEqual(required_fields["setup_time_seconds"]["minimum"], 0)
        self.assertEqual(required_fields["interaction_count"]["minimum"], 0)

        for field_name in protocol.per_task_measurements:
            self.assertIn(field_name, required_fields)
            self.assertIsInstance(required_fields[field_name]["description"], str)
            self.assertTrue(required_fields[field_name]["description"])

    def test_total_across_five_tasks_reduction_is_structured_and_testable(self) -> None:
        protocol = load_baseline_protocol()
        aggregate_reduction = protocol.aggregate_reduction
        total_reduction = aggregate_reduction["total_across_five_tasks"]

        self.assertEqual(aggregate_reduction["metric"], "interaction_count")
        self.assertEqual(total_reduction["scripted_task_count"], 5)
        self.assertEqual(total_reduction["group_by"], "workflow")
        self.assertEqual(
            total_reduction["manual_total"]["workflow"],
            "manual_qgroundcontrol_style_setup",
        )
        self.assertEqual(total_reduction["manual_total"]["sum_field"], "interaction_count")
        self.assertEqual(total_reduction["copilot_total"]["workflow"], "operator_copilot")
        self.assertEqual(total_reduction["copilot_total"]["sum_field"], "interaction_count")
        self.assertEqual(
            total_reduction["reduction_fraction"]["formula"],
            "(manual_total - copilot_total) / manual_total",
        )
        self.assertEqual(
            total_reduction["reduction_fraction"]["requires_manual_total_greater_than"],
            0,
        )
        self.assertEqual(total_reduction["pass_condition"]["operator"], ">=")
        self.assertEqual(total_reduction["pass_condition"]["threshold_fraction"], 0.30)

        manual_total = 50
        copilot_total = 30
        reduction = (manual_total - copilot_total) / manual_total
        self.assertGreaterEqual(reduction, total_reduction["pass_condition"]["threshold_fraction"])

    def test_rejects_missing_total_across_five_tasks_reduction_section(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {
            "unit": "seconds",
            "measurement_window": {
              "start_event": {
                "id": "operator_begins_task_setup",
                "actor": "operator",
                "occurs_when": "operator submits or begins configuring the scripted task command"
              },
              "stop_event": {
                "id": "mission_preview_ready_for_approval",
                "actor": "system",
                "occurs_when": "validated mission preview and safety checklist are ready for operator approval"
              }
            }
          },
          "interaction_count_rules": {
            "counting_unit": "operator_action",
            "counted_events": [
              {
                "id": "command_submission",
                "actor": "operator",
                "count_increment": 1,
                "counted_when": "operator submits one natural-language command or starts manual task setup"
              }
            ],
            "excluded_events": [
              {
                "id": "passive_map_or_camera_viewing",
                "excluded_when": "operator only observes the camera feed, map, preview, or safety checklist without changing setup state"
              }
            ]
          },
          "baseline_tool_assumptions": {},
          "per_task_measurements": [
            "task_id",
            "workflow",
            "setup_time_seconds",
            "interaction_count"
          ],
          "per_task_recording_format": {
            "record_type": "baseline_task_measurement",
            "required_fields": {
              "task_id": {
                "type": "string",
                "description": "Scripted task identifier"
              },
              "workflow": {
                "type": "string",
                "allowed_values": [
                  "manual_qgroundcontrol_style_setup",
                  "operator_copilot"
                ],
                "description": "Workflow used for the recorded task measurement"
              },
              "setup_time_seconds": {
                "type": "number",
                "minimum": 0,
                "description": "Elapsed setup time"
              },
              "interaction_count": {
                "type": "integer",
                "minimum": 0,
                "description": "Operator action count"
              }
            }
          },
          "aggregate_reduction": {
            "metric": "interaction_count",
            "calculation": "(manual_total - copilot_total) / manual_total",
            "minimum_required_fraction": 0.30
          }
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "total_across_five_tasks"):
                load_baseline_protocol(protocol_path)

    def test_rejects_missing_per_task_recording_format(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {},
          "interaction_count_rules": {},
          "baseline_tool_assumptions": {},
          "per_task_measurements": [],
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "per_task_recording_format"):
                load_baseline_protocol(protocol_path)

    def test_rejects_invalid_per_task_recording_format_schema(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {
            "unit": "seconds",
            "measurement_window": {
              "start_event": {
                "id": "operator_begins_task_setup",
                "actor": "operator",
                "occurs_when": "operator submits or begins configuring the scripted task command"
              },
              "stop_event": {
                "id": "mission_preview_ready_for_approval",
                "actor": "system",
                "occurs_when": "validated mission preview and safety checklist are ready for operator approval"
              }
            }
          },
          "interaction_count_rules": {
            "counting_unit": "operator_action",
            "counted_events": [
              {
                "id": "command_submission",
                "actor": "operator",
                "count_increment": 1,
                "counted_when": "operator submits one natural-language command or starts manual task setup"
              }
            ],
            "excluded_events": [
              {
                "id": "passive_map_or_camera_viewing",
                "excluded_when": "operator only observes the camera feed, map, preview, or safety checklist without changing setup state"
              }
            ]
          },
          "baseline_tool_assumptions": {},
          "per_task_measurements": [
            "task_id",
            "workflow",
            "setup_time_seconds",
            "interaction_count"
          ],
          "per_task_recording_format": {
            "record_type": "baseline_task_measurement",
            "required_fields": {
              "task_id": {
                "type": "string",
                "description": "Scripted task identifier"
              },
              "workflow": {
                "type": "string",
                "description": "Workflow used for the recorded task measurement"
              },
              "setup_time_seconds": {
                "type": "number",
                "minimum": 0,
                "description": "Elapsed setup time"
              }
            }
          },
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "interaction_count"):
                load_baseline_protocol(protocol_path)

    def test_rejects_missing_baseline_tool_assumptions(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {},
          "interaction_count_rules": {},
          "per_task_measurements": [],
          "per_task_recording_format": {},
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "baseline_tool_assumptions"):
                load_baseline_protocol(protocol_path)

    def test_rejects_invalid_top_level_value_types(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": [],
          "interaction_count_rules": {},
          "baseline_tool_assumptions": {},
          "per_task_measurements": [],
          "per_task_recording_format": {},
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(TypeError, "timing_rules"):
                load_baseline_protocol(protocol_path)

    def test_rejects_missing_structured_timing_window(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {
            "unit": "seconds"
          },
          "interaction_count_rules": {},
          "baseline_tool_assumptions": {},
          "per_task_measurements": [],
          "per_task_recording_format": {},
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "measurement_window"):
                load_baseline_protocol(protocol_path)

    def test_rejects_missing_structured_interaction_count_rules(self) -> None:
        invalid_protocol = """{
          "schema_version": "baseline-protocol/v1",
          "timing_rules": {
            "unit": "seconds",
            "measurement_window": {
              "start_event": {
                "id": "operator_begins_task_setup",
                "actor": "operator",
                "occurs_when": "operator submits or begins configuring the scripted task command"
              },
              "stop_event": {
                "id": "mission_preview_ready_for_approval",
                "actor": "system",
                "occurs_when": "validated mission preview and safety checklist are ready for operator approval"
              }
            }
          },
          "interaction_count_rules": {
            "counted_events": [],
            "excluded_events": []
          },
          "baseline_tool_assumptions": {},
          "per_task_measurements": [],
          "per_task_recording_format": {},
          "aggregate_reduction": {}
        }"""
        with TemporaryDirectory() as temp_dir:
            protocol_path = Path(temp_dir) / "baseline_protocol.yaml"
            protocol_path.write_text(invalid_protocol, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "counting_unit"):
                load_baseline_protocol(protocol_path)


if __name__ == "__main__":
    unittest.main()
