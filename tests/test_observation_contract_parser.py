import copy
import unittest

from sar_copilot.disaster_world import world_payload
from sar_copilot.observation_parser import (
    parse_command,
    supported_commands,
    validate_observation_contract,
)


class ObservationContractParserTest(unittest.TestCase):
    def assert_success(self, command):
        result = parse_command(command)
        self.assertTrue(result.ok)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.schema_valid)
        self.assertIsNone(result.error)
        self.assertIsInstance(result.observation_contract, dict)
        validate_observation_contract(result.observation_contract)
        return result

    def test_supported_command_set_is_exact_for_milestone_3(self):
        self.assertEqual(
            supported_commands(),
            [
                "Check behind that building",
                "Show surroundings from above that building",
                "Return to launch",
                "Zoom in on that area",
            ],
        )

    def test_check_behind_that_building_maps_to_inspect_side_contract(self):
        result = self.assert_success("Check behind that building")
        contract = result.observation_contract

        self.assertEqual(contract["schema_version"], "1.0.0")
        self.assertEqual(contract["task_type"], "inspect_side")
        self.assertEqual(contract["side"], "behind")
        self.assertEqual(contract["selected_reference_frame"], "current_camera_view")
        self.assertEqual(contract["target"]["entity_id"], "bldg_apartment_east")
        self.assertEqual(contract["target"]["label"], "Apartment East")
        self.assertEqual(contract["viewpoint_policy"]["mode"], "side_view")
        self.assertEqual(
            [candidate["candidate_id"] for candidate in contract["ambiguity_candidates"]],
            world_payload()["camera_view"]["visible_building_ids"],
        )
        self.assertEqual(result.parser_trace["selected_world_id"], "bldg_apartment_east")
        self.assertEqual(result.parser_trace["schema_validation_status"], "passed")

    def test_show_surroundings_maps_to_orbit_contract(self):
        result = self.assert_success("Show surroundings from above that building")
        contract = result.observation_contract

        self.assertEqual(contract["task_type"], "show_surroundings")
        self.assertEqual(contract["side"], "above")
        self.assertIsNone(contract["roi"])
        self.assertEqual(contract["selected_reference_frame"], "current_camera_view")
        self.assertEqual(contract["target"]["entity_id"], "bldg_apartment_east")
        self.assertEqual(contract["viewpoint_policy"]["mode"], "orbit")
        self.assertIn("bldg_apartment_east", result.parser_trace["candidate_ids"])

    def test_return_to_launch_has_no_target_roi_or_viewpoint_policy(self):
        result = self.assert_success("Return to launch")
        contract = result.observation_contract

        self.assertEqual(contract["task_type"], "return_to_launch")
        self.assertIsNone(contract["target"])
        self.assertIsNone(contract["side"])
        self.assertIsNone(contract["roi"])
        self.assertEqual(contract["selected_reference_frame"], "launch_frame")
        self.assertIsNone(contract["viewpoint_policy"])
        self.assertEqual(contract["ambiguity_candidates"], [])
        self.assertIsNone(result.parser_trace["selected_world_id"])

    def test_zoom_in_on_that_area_maps_to_target_rooftop_roi(self):
        result = self.assert_success("Zoom in on that area")
        contract = result.observation_contract

        self.assertEqual(contract["task_type"], "zoom_roi")
        self.assertIsNone(contract["target"])
        self.assertIsNone(contract["side"])
        self.assertEqual(contract["selected_reference_frame"], "current_camera_view")
        self.assertEqual(contract["roi"]["source_overlay_id"], "target_rooftop_01")
        self.assertEqual(contract["roi"]["roi_id"], "roi_target_rooftop_01_camera_view_alpha")
        self.assertEqual(contract["viewpoint_policy"]["mode"], "roi_zoom")
        self.assertEqual(
            contract["ambiguity_candidates"],
            [
                {
                    "candidate_id": "roi_target_rooftop_01_camera_view_alpha",
                    "candidate_type": "roi",
                    "source": "simulator_world_model_camera_projection",
                }
            ],
        )
        self.assertEqual(result.parser_trace["selected_world_id"], "target_rooftop_01")

    def test_selection_context_can_choose_visible_camera_building_deterministically(self):
        result = parse_command(
            "Check behind that building",
            {"selected_entity_id": "bldg_school_wing"},
        )

        self.assertEqual(result.observation_contract["target"]["entity_id"], "bldg_school_wing")
        self.assertIn("bldg_school_wing", result.parser_trace["candidate_ids"])

    def test_unsupported_command_returns_structured_error_without_contract(self):
        result = parse_command("Inspect the bridge")

        self.assertFalse(result.ok)
        self.assertEqual(result.status_code, 400)
        self.assertFalse(result.schema_valid)
        self.assertIsNone(result.observation_contract)
        self.assertEqual(result.error["code"], "unsupported_command")
        self.assertEqual(result.parser_trace["task_type"], "unsupported")
        self.assertEqual(result.parser_trace["schema_validation_status"], "not_run")

    def test_repeated_parse_is_deterministic(self):
        first = parse_command("  Check   behind THAT building ")
        second = parse_command("Check behind that building")

        self.assertEqual(first.normalized_command, second.normalized_command)
        first_payload = copy.deepcopy(first.to_payload())
        second_payload = copy.deepcopy(second.to_payload())
        first_payload["command_text"] = second_payload["command_text"]
        first_payload["observation_contract"]["command_text"] = second_payload["observation_contract"]["command_text"]
        first_payload["parser_trace"]["command_text"] = second_payload["parser_trace"]["command_text"]
        self.assertEqual(first_payload, second_payload)


if __name__ == "__main__":
    unittest.main()
