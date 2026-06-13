import unittest

from src.safety_config import SafetyConfig, load_safety_config


class SafetyConfigTests(unittest.TestCase):
    def test_loads_required_safety_values(self):
        config = load_safety_config()

        self.assertEqual(
            config,
            SafetyConfig(
                altitude_min_m=20.0,
                altitude_max_m=120.0,
                available_range_m=2500.0,
                battery_reserve_margin_percent=25.0,
                link_distance_max_m=1000.0,
            ),
        )


if __name__ == "__main__":
    unittest.main()
