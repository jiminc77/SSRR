import ast
from pathlib import Path
import unittest

from sar_copilot import disaster_world


REQUIRED_WORLD_KEYS = {
    "scenario_id",
    "schema_version",
    "coordinate_frame",
    "world_bounds",
    "buildings",
    "roads",
    "hazards",
    "search_targets",
    "drone_pose",
    "camera_view",
    "map_view",
}

FORBIDDEN_SIMULATOR_IMPORT_ROOTS = {
    "gazebo",
    "mavlink",
    "mavsdk",
    "numpy",
    "px4",
    "requests",
}


class DisasterWorldTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = disaster_world.world_payload()

    def test_world_payload_has_required_schema_fields(self) -> None:
        self.assertTrue(REQUIRED_WORLD_KEYS.issubset(self.world))
        self.assertEqual(self.world["scenario_id"], "urban_collapse_v1")
        self.assertIsInstance(self.world["schema_version"], str)
        self.assertIsInstance(self.world["coordinate_frame"], str)
        self.assertIsInstance(self.world["world_bounds"], dict)
        self.assertIsInstance(self.world["buildings"], list)
        self.assertIsInstance(self.world["roads"], list)
        self.assertIsInstance(self.world["hazards"], list)
        self.assertIsInstance(self.world["search_targets"], list)
        self.assertIsInstance(self.world["drone_pose"], dict)
        self.assertIsInstance(self.world["camera_view"], dict)
        self.assertIsInstance(self.world["map_view"], dict)

    def test_required_entity_counts_and_stable_ids(self) -> None:
        self.assertGreaterEqual(len(self.world["buildings"]), 5)
        self.assertGreaterEqual(len(self.world["roads"]), 1)
        self.assertGreaterEqual(len(self.world["hazards"]), 1)
        self.assertGreaterEqual(len(self.world["search_targets"]), 1)

        self.assertIn(
            "bldg_apartment_east",
            {building["id"] for building in self.world["buildings"]},
        )
        self.assertIn(
            "road_main_avenue",
            {road["id"] for road in self.world["roads"]},
        )
        self.assertIn(
            "hazard_debris_main",
            {hazard["id"] for hazard in self.world["hazards"]},
        )
        self.assertIn(
            "target_rooftop_01",
            {target["id"] for target in self.world["search_targets"]},
        )

    def test_world_contains_disaster_features_required_by_ui_views(self) -> None:
        damaged_or_collapsed = [
            building
            for building in self.world["buildings"]
            if building["condition"] in {"collapsed", "damaged"}
        ]
        blocked_roads = [
            road for road in self.world["roads"] if road["status"] == "blocked"
        ]

        self.assertGreaterEqual(len(damaged_or_collapsed), 1)
        self.assertGreaterEqual(len(blocked_roads), 1)
        self.assertGreaterEqual(len(self.world["hazards"]), 1)
        self.assertGreaterEqual(len(self.world["search_targets"]), 1)

    def test_camera_and_map_views_cross_reference_world_entities(self) -> None:
        building_ids = {building["id"] for building in self.world["buildings"]}
        road_ids = {road["id"] for road in self.world["roads"]}
        hazard_ids = {hazard["id"] for hazard in self.world["hazards"]}
        target_ids = {target["id"] for target in self.world["search_targets"]}
        drone_pose_id = self.world["drone_pose"]["id"]

        camera = self.world["camera_view"]
        self.assertEqual(camera["viewpoint_pose_id"], drone_pose_id)
        self.assertTrue(set(camera["visible_building_ids"]).issubset(building_ids))
        self.assertTrue(set(camera["visible_hazard_ids"]).issubset(hazard_ids))
        self.assertTrue(set(camera["visible_target_ids"]).issubset(target_ids))

        map_view = self.world["map_view"]
        self.assertEqual(map_view["drone_pose_id"], drone_pose_id)
        self.assertTrue(set(map_view["building_ids"]).issubset(building_ids))
        self.assertTrue(set(map_view["road_ids"]).issubset(road_ids))
        self.assertTrue(set(map_view["blocked_road_ids"]).issubset(road_ids))
        self.assertTrue(set(map_view["hazard_ids"]).issubset(hazard_ids))
        self.assertTrue(set(map_view["target_ids"]).issubset(target_ids))

    def test_payload_is_deterministic_and_returned_as_copy(self) -> None:
        first = disaster_world.world_payload()
        second = disaster_world.world_payload()
        self.assertEqual(first, second)

        first["buildings"][0]["id"] = "mutated"
        self.assertNotEqual(first, disaster_world.world_payload())

    def test_world_summary_matches_payload(self) -> None:
        summary = disaster_world.world_summary()
        self.assertEqual(summary["scenario_id"], self.world["scenario_id"])
        self.assertEqual(summary["building_count"], len(self.world["buildings"]))
        self.assertEqual(summary["road_count"], len(self.world["roads"]))
        self.assertEqual(summary["hazard_count"], len(self.world["hazards"]))
        self.assertEqual(
            summary["search_target_count"],
            len(self.world["search_targets"]),
        )
        self.assertEqual(summary["drone_pose_id"], self.world["drone_pose"]["id"])

    def test_module_uses_no_external_simulator_dependencies(self) -> None:
        source = Path(disaster_world.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_roots: set[str] = set()

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(
                    alias.name.partition(".")[0].lower()
                    for alias in node.names
                )
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.partition(".")[0].lower())

        for forbidden in FORBIDDEN_SIMULATOR_IMPORT_ROOTS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, imported_roots)


if __name__ == "__main__":
    unittest.main()
