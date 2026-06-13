import json
from pathlib import Path
import tempfile
import unittest

from sar_copilot.mission_preview import (
    approve_preview,
    build_approval_gate,
    build_artifact_log_record,
    build_mission_preview,
    evaluate_preview_safety,
)
from sar_copilot.observation_parser import parse_command, supported_commands
from src.safety_config import SafetyConfig


class MissionPreviewTest(unittest.TestCase):
    def preview_for(self, command_text):
        result = parse_command(command_text)
        self.assertTrue(result.ok)
        preview = build_mission_preview(result.observation_contract)
        safety = evaluate_preview_safety(preview)
        return result.observation_contract, preview, safety

    def test_previews_exist_for_all_supported_commands(self):
        for command_text in supported_commands():
            with self.subTest(command_text=command_text):
                contract, preview, safety = self.preview_for(command_text)

                self.assertEqual(preview["contract_id"], contract["contract_id"])
                self.assertTrue(preview["preview_id"].startswith("preview-"))
                self.assertEqual(preview["task_type"], contract["task_type"])
                self.assertEqual(preview["world_reference"]["scenario_id"], "urban_collapse_v1")
                self.assertEqual(preview["world_reference"]["camera_view_id"], "camera_view_alpha")
                self.assertEqual(preview["world_reference"]["map_view_id"], "map_view_alpha")
                self.assertIn("map_overlay_id", preview)
                self.assertIn("camera_overlay_id", preview)
                self.assertGreater(len(preview["waypoints"]), 0)
                self.assertGreater(len(preview["action_summaries"]), 0)
                self.assertGreater(preview["estimated_distance_m"], 0)
                self.assertGreaterEqual(preview["max_altitude_m"], 20)
                self.assertTrue(preview["requires_operator_approval"])
                self.assertEqual(preview["execution_status"], "preview_only")
                self.assertTrue(preview["execution_disabled"])
                self.assertFalse(preview["vehicle_command_emitted"])
                self.assertTrue(preview["no_vehicle_command"])
                self.assertTrue(safety["passed"])

    def test_inspect_and_surroundings_ground_building_and_viewpoint_policy(self):
        for command_text, expected_mode in (
            ("Check behind that building", "side_view"),
            ("Show surroundings from above that building", "orbit"),
        ):
            with self.subTest(command_text=command_text):
                _, preview, safety = self.preview_for(command_text)

                self.assertEqual(preview["target_entity_id"], "bldg_apartment_east")
                self.assertEqual(preview["viewpoint_policy"]["mode"], expected_mode)
                self.assertTrue(any(item["surface"] == "camera" for item in preview["overlays"]))
                self.assertTrue(any(item["surface"] == "map" for item in preview["overlays"]))
                self.assertTrue(safety["passed"])

    def test_selected_building_changes_computed_viewpoint_and_waypoint_ids(self):
        from sar_copilot.disaster_world import world_payload

        world = world_payload()
        result = parse_command("Check behind that building")
        self.assertTrue(result.ok)
        apartment_contract = json.loads(json.dumps(result.observation_contract))
        school_contract = json.loads(json.dumps(result.observation_contract))
        school_contract["target"] = {
            "entity_type": "building",
            "entity_id": "bldg_school_wing",
            "label": "School Wing",
        }

        apartment_preview = build_mission_preview(apartment_contract, world=world)
        school_preview = build_mission_preview(school_contract, world=world)

        apartment_waypoint = apartment_preview["waypoints"][0]
        school_waypoint = school_preview["waypoints"][0]
        self.assertEqual(apartment_waypoint["target_entity_id"], "bldg_apartment_east")
        self.assertEqual(school_waypoint["target_entity_id"], "bldg_school_wing")
        self.assertNotEqual((apartment_waypoint["x"], apartment_waypoint["y"]), (school_waypoint["x"], school_waypoint["y"]))
        self.assertIn("bldg_school_wing", school_waypoint["id"])
        self.assertNotIn("bldg_apartment_east", school_waypoint["id"])
        self.assertEqual(school_preview["viewpoint_computation"]["selected_building_id"], "bldg_school_wing")
        self.assertIn("current_pose", school_preview["viewpoint_computation"])

    def test_zoom_roi_and_return_to_launch_preview_boundaries(self):
        _, zoom_preview, _ = self.preview_for("Zoom in on that area")
        self.assertEqual(zoom_preview["roi_id"], "roi_target_rooftop_01_camera_view_alpha")
        self.assertEqual(zoom_preview["target_entity_id"], "target_rooftop_01")
        self.assertEqual(zoom_preview["source_overlay_id"], "target_rooftop_01")

        _, rtl_preview, _ = self.preview_for("Return to launch")
        self.assertEqual(rtl_preview["task_type"], "return_to_launch")
        self.assertIsNone(rtl_preview["target_entity_id"])
        self.assertIsNone(rtl_preview["roi_id"])
        self.assertFalse(rtl_preview["vehicle_command_emitted"])
        self.assertIn("rtl_preview_only", rtl_preview["waypoints"][0]["action"])

    def test_safety_report_contains_required_machine_readable_checks(self):
        _, preview, safety = self.preview_for("Check behind that building")

        check_ids = {check["check_id"] for check in safety["checks"]}
        self.assertEqual(
            check_ids,
            {
                "altitude_bounds",
                "range_with_reserve",
                "link_distance",
                "world_bounds",
                "hazard_collision_standoff",
            },
        )
        self.assertTrue(all(isinstance(check["passed"], bool) for check in safety["checks"]))
        self.assertTrue(all(check["reason"] for check in safety["checks"]))
        self.assertEqual(safety["safety_status"], "passed")

    def test_unsafe_altitude_and_world_or_hazard_fixtures_block_approval(self):
        _, preview, _ = self.preview_for("Check behind that building")

        high_altitude_preview = json.loads(json.dumps(preview))
        high_altitude_preview["max_altitude_m"] = 200
        high_altitude_preview["waypoints"][0]["altitude_m"] = 200
        altitude_safety = evaluate_preview_safety(high_altitude_preview)
        altitude_gate = build_approval_gate(high_altitude_preview, altitude_safety)
        self.assertFalse(altitude_safety["passed"])
        self.assertIn("altitude_bounds", self.failed_check_ids(altitude_safety))
        self.assertFalse(altitude_gate["can_approve"])
        self.assertEqual(altitude_gate["approval_status"], "blocked_unsafe")

        hazard_preview = json.loads(json.dumps(preview))
        hazard_preview["waypoints"][0]["x"] = 96
        hazard_preview["waypoints"][0]["y"] = 34
        hazard_safety = evaluate_preview_safety(hazard_preview)
        hazard_gate = build_approval_gate(hazard_preview, hazard_safety)
        self.assertFalse(hazard_safety["passed"])
        self.assertIn("hazard_collision_standoff", self.failed_check_ids(hazard_safety))
        self.assertFalse(hazard_gate["can_approve"])
        self.assertEqual(hazard_gate["approval_status"], "blocked_unsafe")

    def test_range_and_link_unsafe_fixtures_fail_deterministically(self):
        _, preview, _ = self.preview_for("Show surroundings from above that building")
        tight = SafetyConfig(
            altitude_min_m=20,
            altitude_max_m=120,
            available_range_m=80,
            battery_reserve_margin_percent=25,
            link_distance_max_m=50,
        )
        safety = evaluate_preview_safety(preview, config=tight, safety_config_source="test")
        self.assertFalse(safety["passed"])
        self.assertIn("range_with_reserve", self.failed_check_ids(safety))
        self.assertIn("link_distance", self.failed_check_ids(safety))

    def test_approval_writes_approved_preview_jsonl_only_for_safe_preview(self):
        _, preview, safety = self.preview_for("Return to launch")
        with tempfile.TemporaryDirectory() as dirname:
            log_path = Path(dirname) / "approval.jsonl"
            result = approve_preview(
                preview,
                safety,
                operator_id="operator_seed4",
                log_path=log_path,
                timestamp="2026-06-07T00:00:00Z",
            )

            self.assertEqual(result.approval_record["approval_status"], "approved_preview_only")
            self.assertEqual(result.artifact_log_record["record_type"], "approved_preview")
            self.assertFalse(result.artifact_log_record["vehicle_command_emitted"])
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0]), result.artifact_log_record)

            unsafe = json.loads(json.dumps(preview))
            unsafe["max_altitude_m"] = 200
            unsafe_safety = evaluate_preview_safety(unsafe)
            self.assertFalse(build_approval_gate(unsafe, unsafe_safety)["can_approve"])
            with self.assertRaises(ValueError):
                approve_preview(unsafe, unsafe_safety, operator_id="operator_seed4", log_path=log_path)
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 1)

    def test_blocked_audit_record_type_is_not_approved_preview(self):
        record = build_artifact_log_record(
            record_type="blocked_unsafe",
            mission_preview=None,
            safety_report={"safety_status": "failed"},
            approval_status="blocked_unsafe",
            operator_id="operator_seed4",
            timestamp="2026-06-07T00:00:00Z",
            command_text="Unsafe",
        )
        self.assertEqual(record["record_type"], "blocked_unsafe")
        self.assertNotEqual(record["record_type"], "approved_preview")
        self.assertFalse(record["vehicle_command_emitted"])

    def failed_check_ids(self, safety):
        return {check["check_id"] for check in safety["checks"] if not check["passed"]}


if __name__ == "__main__":
    unittest.main()
