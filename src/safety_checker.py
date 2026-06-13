from dataclasses import dataclass

from src.safety_config import SafetyConfig


@dataclass(frozen=True)
class SafetyCheckResult:
    passed: bool
    reason: str


def evaluate_mission_altitude(planned_altitude_m: float, config: SafetyConfig) -> SafetyCheckResult:
    if planned_altitude_m < config.altitude_min_m:
        return SafetyCheckResult(
            passed=False,
            reason=(
                f"altitude {planned_altitude_m:g}m is below configured minimum "
                f"{config.altitude_min_m:g}m"
            ),
        )
    if planned_altitude_m > config.altitude_max_m:
        return SafetyCheckResult(
            passed=False,
            reason=(
                f"altitude {planned_altitude_m:g}m is above configured maximum "
                f"{config.altitude_max_m:g}m"
            ),
        )

    return SafetyCheckResult(
        passed=True,
        reason=(
            f"altitude {planned_altitude_m:g}m is within configured bounds "
            f"{config.altitude_min_m:g}-{config.altitude_max_m:g}m"
        ),
    )


def evaluate_mission_range(
    planned_mission_distance_m: float,
    rtl_distance_m: float,
    config: SafetyConfig,
) -> SafetyCheckResult:
    required_distance_m = planned_mission_distance_m + rtl_distance_m
    usable_range_m = config.available_range_m * (
        1 - config.battery_reserve_margin_percent / 100
    )

    if required_distance_m > usable_range_m:
        return SafetyCheckResult(
            passed=False,
            reason=(
                f"range requirement {required_distance_m:g}m exceeds configured usable "
                f"range {usable_range_m:g}m after {config.battery_reserve_margin_percent:g}% reserve"
            ),
        )

    return SafetyCheckResult(
        passed=True,
        reason=(
            f"range requirement {required_distance_m:g}m is within configured usable "
            f"range {usable_range_m:g}m after {config.battery_reserve_margin_percent:g}% reserve"
        ),
    )


def evaluate_mission_link_distance(
    max_distance_from_link_anchor_m: float,
    config: SafetyConfig,
) -> SafetyCheckResult:
    if max_distance_from_link_anchor_m > config.link_distance_max_m:
        return SafetyCheckResult(
            passed=False,
            reason=(
                f"link distance {max_distance_from_link_anchor_m:g}m exceeds configured "
                f"maximum {config.link_distance_max_m:g}m"
            ),
        )

    return SafetyCheckResult(
        passed=True,
        reason=(
            f"link distance {max_distance_from_link_anchor_m:g}m is within configured "
            f"maximum {config.link_distance_max_m:g}m"
        ),
    )
