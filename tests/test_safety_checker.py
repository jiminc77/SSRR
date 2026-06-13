import tempfile
import unittest
from pathlib import Path

from src.safety_checker import (
    evaluate_mission_altitude,
    evaluate_mission_link_distance,
    evaluate_mission_range,
)
from src.safety_config import load_safety_config


class SafetyCheckerAltitudeTests(unittest.TestCase):
    def test_altitude_decision_changes_with_loaded_config_bounds(self) -> None:
        permissive_config = _load_config_with_altitude_bounds(20, 120)
        restrictive_config = _load_config_with_altitude_bounds(30, 120)

        self.assertTrue(evaluate_mission_altitude(25, permissive_config).passed)

        restrictive_result = evaluate_mission_altitude(25, restrictive_config)
        self.assertFalse(restrictive_result.passed)
        self.assertIn("below configured minimum 30m", restrictive_result.reason)

    def test_altitude_above_loaded_maximum_is_rejected(self) -> None:
        config = _load_config_with_altitude_bounds(20, 80)

        result = evaluate_mission_altitude(90, config)

        self.assertFalse(result.passed)
        self.assertIn("above configured maximum 80m", result.reason)


class SafetyCheckerRangeTests(unittest.TestCase):
    def test_range_decision_changes_with_loaded_available_range(self) -> None:
        permissive_config = _load_config_with_range(2000, 25)
        restrictive_config = _load_config_with_range(1200, 25)

        self.assertTrue(evaluate_mission_range(1000, 250, permissive_config).passed)

        restrictive_result = evaluate_mission_range(1000, 250, restrictive_config)
        self.assertFalse(restrictive_result.passed)
        self.assertIn("exceeds configured usable range 900m", restrictive_result.reason)

    def test_range_decision_changes_with_loaded_reserve_margin(self) -> None:
        low_reserve_config = _load_config_with_range(2000, 25)
        high_reserve_config = _load_config_with_range(2000, 50)

        self.assertTrue(evaluate_mission_range(1000, 250, low_reserve_config).passed)

        high_reserve_result = evaluate_mission_range(1000, 250, high_reserve_config)
        self.assertFalse(high_reserve_result.passed)
        self.assertIn("after 50% reserve", high_reserve_result.reason)


class SafetyCheckerLinkDistanceTests(unittest.TestCase):
    def test_link_distance_decision_changes_with_loaded_config_limit(self) -> None:
        permissive_config = _load_config_with_link_distance_max(1000)
        restrictive_config = _load_config_with_link_distance_max(600)

        self.assertTrue(evaluate_mission_link_distance(800, permissive_config).passed)

        restrictive_result = evaluate_mission_link_distance(800, restrictive_config)
        self.assertFalse(restrictive_result.passed)
        self.assertIn("exceeds configured maximum 600m", restrictive_result.reason)


def _load_config_with_altitude_bounds(altitude_min_m: float, altitude_max_m: float):
    return _load_config(
        altitude_min_m=altitude_min_m,
        altitude_max_m=altitude_max_m,
        available_range_m=2500,
        battery_reserve_margin_percent=25,
        link_distance_max_m=1000,
    )


def _load_config_with_range(available_range_m: float, battery_reserve_margin_percent: float):
    return _load_config(
        altitude_min_m=20,
        altitude_max_m=120,
        available_range_m=available_range_m,
        battery_reserve_margin_percent=battery_reserve_margin_percent,
        link_distance_max_m=1000,
    )


def _load_config_with_link_distance_max(link_distance_max_m: float):
    return _load_config(
        altitude_min_m=20,
        altitude_max_m=120,
        available_range_m=2500,
        battery_reserve_margin_percent=25,
        link_distance_max_m=link_distance_max_m,
    )


def _load_config(
    altitude_min_m: float,
    altitude_max_m: float,
    available_range_m: float,
    battery_reserve_margin_percent: float,
    link_distance_max_m: float,
):
    with tempfile.TemporaryDirectory() as directory:
        config_path = Path(directory) / "safety.yaml"
        config_path.write_text(
            "\n".join(
                [
                    f"altitude_min_m: {altitude_min_m}",
                    f"altitude_max_m: {altitude_max_m}",
                    f"available_range_m: {available_range_m}",
                    f"battery_reserve_margin_percent: {battery_reserve_margin_percent}",
                    f"link_distance_max_m: {link_distance_max_m}",
                ]
            ),
            encoding="utf-8",
        )
        return load_safety_config(config_path)


if __name__ == "__main__":
    unittest.main()
