from dataclasses import dataclass
from pathlib import Path


REQUIRED_KEYS = {
    "altitude_min_m",
    "altitude_max_m",
    "available_range_m",
    "battery_reserve_margin_percent",
    "link_distance_max_m",
}


@dataclass(frozen=True)
class SafetyConfig:
    altitude_min_m: float
    altitude_max_m: float
    available_range_m: float
    battery_reserve_margin_percent: float
    link_distance_max_m: float


def load_safety_config(path: str | Path = "config/safety.yaml") -> SafetyConfig:
    values = _parse_flat_numeric_yaml(Path(path))
    missing = REQUIRED_KEYS - values.keys()
    if missing:
        raise ValueError(f"Missing safety config keys: {', '.join(sorted(missing))}")

    return SafetyConfig(
        altitude_min_m=values["altitude_min_m"],
        altitude_max_m=values["altitude_max_m"],
        available_range_m=values["available_range_m"],
        battery_reserve_margin_percent=values["battery_reserve_margin_percent"],
        link_distance_max_m=values["link_distance_max_m"],
    )


def _parse_flat_numeric_yaml(path: Path) -> dict[str, float]:
    values: dict[str, float] = {}
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise ValueError(f"Invalid safety config line {line_number}: expected key: value")

        key, raw_value = line.split(":", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        if not key or not raw_value:
            raise ValueError(f"Invalid safety config line {line_number}: empty key or value")
        try:
            values[key] = float(raw_value)
        except ValueError as exc:
            raise ValueError(f"Invalid numeric value for {key} on line {line_number}") from exc

    return values
