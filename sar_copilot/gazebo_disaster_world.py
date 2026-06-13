"""Generate a Gazebo world from the deterministic urban_collapse_v1 payload."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from sar_copilot.disaster_world import world_payload

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PX4_GZ_ROOT = PROJECT_ROOT / "external/PX4-Autopilot/Tools/simulation/gz"
WORLD_PATH = PX4_GZ_ROOT / "worlds/urban_collapse_v1.sdf"
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
WORLD_MANIFEST_PATH = ARTIFACT_DIR / "seed5_1_world_manifest.json"
ENTITY_LIST_PATH = ARTIFACT_DIR / "seed5_1_gazebo_entity_list.json"
ORIGIN_ENU_M = {"x": 20.0, "y": 20.0, "z": 0.0}

BUILDING_COLORS = {
    "intact": (0.56, 0.62, 0.66, 1.0),
    "damaged": (0.72, 0.48, 0.32, 1.0),
    "collapsed": (0.64, 0.30, 0.24, 1.0),
}
HAZARD_COLORS = {
    "debris": (0.32, 0.26, 0.21, 1.0),
    "smoke": (0.18, 0.20, 0.22, 0.92),
    "powerline": (0.55, 0.05, 0.05, 1.0),
}
TARGET_COLOR = (0.02, 0.52, 0.48, 1.0)
ROAD_COLOR = (0.18, 0.19, 0.20, 1.0)
BLOCKED_ROAD_COLOR = (0.70, 0.10, 0.08, 1.0)


@dataclass(frozen=True)
class GeneratedEntity:
    source_id: str
    source_kind: str
    entity_kind: str
    gazebo_entity_name: str
    pose_xyz_rpy: tuple[float, float, float, float, float, float]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def world_hash(world: dict[str, Any]) -> str:
    return sha256(json.dumps(world, sort_keys=True).encode("utf-8")).hexdigest()


def required_source_ids(world: dict[str, Any] | None = None) -> dict[str, list[str]]:
    data = world or world_payload()
    return {
        "buildings": [item["id"] for item in data["buildings"]],
        "roads": [item["id"] for item in data["roads"]],
        "hazards": [item["id"] for item in data["hazards"]],
        "search_targets": [item["id"] for item in data["search_targets"]],
    }


def flatten_required_source_ids(world: dict[str, Any] | None = None) -> list[str]:
    ids = required_source_ids(world)
    return ids["buildings"] + ids["roads"] + ids["hazards"] + ids["search_targets"]


def source_to_gazebo_xy(x: float, y: float) -> tuple[float, float]:
    return float(x) - ORIGIN_ENU_M["x"], float(y) - ORIGIN_ENU_M["y"]


def material_rgba(color: tuple[float, float, float, float]) -> str:
    value = " ".join(f"{component:.3f}" for component in color)
    return f"""
          <material>
            <ambient>{value}</ambient>
            <diffuse>{value}</diffuse>
            <specular>0.08 0.08 0.08 1</specular>
          </material>"""


def box_model(name: str, pose: tuple[float, float, float, float, float, float], size: tuple[float, float, float], color: tuple[float, float, float, float]) -> str:
    x, y, z, roll, pitch, yaw = pose
    sx, sy, sz = size
    return f"""
    <model name=\"{escape(name)}\">
      <static>true</static>
      <pose>{x:.3f} {y:.3f} {z:.3f} {roll:.3f} {pitch:.3f} {yaw:.3f}</pose>
      <link name=\"link\">
        <collision name=\"collision\"><geometry><box><size>{sx:.3f} {sy:.3f} {sz:.3f}</size></box></geometry></collision>
        <visual name=\"visual_{escape(name)}\">
          <geometry><box><size>{sx:.3f} {sy:.3f} {sz:.3f}</size></box></geometry>{material_rgba(color)}
        </visual>
      </link>
    </model>"""


def cylinder_model(name: str, pose: tuple[float, float, float, float, float, float], radius: float, length: float, color: tuple[float, float, float, float]) -> str:
    x, y, z, roll, pitch, yaw = pose
    return f"""
    <model name=\"{escape(name)}\">
      <static>true</static>
      <pose>{x:.3f} {y:.3f} {z:.3f} {roll:.3f} {pitch:.3f} {yaw:.3f}</pose>
      <link name=\"link\">
        <collision name=\"collision\"><geometry><cylinder><radius>{radius:.3f}</radius><length>{length:.3f}</length></cylinder></geometry></collision>
        <visual name=\"visual_{escape(name)}\">
          <geometry><cylinder><radius>{radius:.3f}</radius><length>{length:.3f}</length></cylinder></geometry>{material_rgba(color)}
        </visual>
      </link>
    </model>"""


def sphere_model(name: str, pose: tuple[float, float, float, float, float, float], radius: float, color: tuple[float, float, float, float]) -> str:
    x, y, z, roll, pitch, yaw = pose
    return f"""
    <model name=\"{escape(name)}\">
      <static>true</static>
      <pose>{x:.3f} {y:.3f} {z:.3f} {roll:.3f} {pitch:.3f} {yaw:.3f}</pose>
      <link name=\"link\">
        <collision name=\"collision\"><geometry><sphere><radius>{radius:.3f}</radius></sphere></geometry></collision>
        <visual name=\"visual_{escape(name)}\">
          <geometry><sphere><radius>{radius:.3f}</radius></sphere></geometry>{material_rgba(color)}
        </visual>
      </link>
    </model>"""


def building_height_m(building: dict[str, Any]) -> float:
    if building["condition"] == "collapsed":
        return max(2.0, float(building["floors"]) * 1.1)
    return max(3.0, float(building["floors"]) * 3.0)


def generate_entities(world: dict[str, Any] | None = None) -> tuple[list[GeneratedEntity], list[str]]:
    data = world or world_payload()
    entities: list[GeneratedEntity] = []
    models: list[str] = []

    for building in data["buildings"]:
        gx, gy = source_to_gazebo_xy(building["x"] + building["width"] / 2.0, building["y"] + building["height"] / 2.0)
        height = building_height_m(building)
        name = f"uc1_{building['id']}"
        pose = (gx, gy, height / 2.0, 0.0, 0.0, -0.08 if building["condition"] == "collapsed" else 0.0)
        color = BUILDING_COLORS.get(building["condition"], BUILDING_COLORS["intact"])
        models.append(box_model(name, pose, (float(building["width"]), float(building["height"]), height), color))
        entities.append(GeneratedEntity(building["id"], "building", "model", name, pose))

    for road in data["roads"]:
        sx, sy = source_to_gazebo_xy(road["start"]["x"], road["start"]["y"])
        ex, ey = source_to_gazebo_xy(road["end"]["x"], road["end"]["y"])
        cx = (sx + ex) / 2.0
        cy = (sy + ey) / 2.0
        length = math.hypot(ex - sx, ey - sy)
        yaw = math.atan2(ey - sy, ex - sx)
        name = f"uc1_{road['id']}"
        pose = (cx, cy, 0.035, 0.0, 0.0, yaw)
        color = BLOCKED_ROAD_COLOR if road["status"] == "blocked" else ROAD_COLOR
        models.append(box_model(name, pose, (length, 2.6, 0.07), color))
        entities.append(GeneratedEntity(road["id"], "road", "model", name, pose))

    for hazard in data["hazards"]:
        gx, gy = source_to_gazebo_xy(hazard["x"], hazard["y"])
        name = f"uc1_{hazard['id']}"
        height = 3.8 if hazard["type"] == "smoke" else 0.35
        pose = (gx, gy, height / 2.0, 0.0, 0.0, 0.0)
        color = HAZARD_COLORS.get(hazard["type"], (0.4, 0.2, 0.1, 1.0))
        models.append(cylinder_model(name, pose, float(hazard["radius"]), height, color))
        entities.append(GeneratedEntity(hazard["id"], "hazard", "model", name, pose))

    for target in data["search_targets"]:
        gx, gy = source_to_gazebo_xy(target["x"], target["y"])
        name = f"uc1_{target['id']}"
        pose = (gx, gy, 2.2, 0.0, 0.0, 0.0)
        models.append(sphere_model(name, pose, 1.2, TARGET_COLOR))
        entities.append(GeneratedEntity(target["id"], "search_target", "model", name, pose))

    return entities, models


def build_world_sdf(world: dict[str, Any] | None = None) -> tuple[str, list[GeneratedEntity]]:
    data = world or world_payload()
    entities, model_blocks = generate_entities(data)
    models = "\n".join(model_blocks)
    sdf = f"""<?xml version="1.0" encoding="UTF-8"?>
<sdf version="1.9">
  <world name="urban_collapse_v1">
    <physics type="ode"><max_step_size>0.004</max_step_size><real_time_factor>1.0</real_time_factor><real_time_update_rate>250</real_time_update_rate></physics>
    <gravity>0 0 -9.8</gravity>
    <magnetic_field>6e-06 2.3e-05 -4.2e-05</magnetic_field>
    <atmosphere type="adiabatic"/>
    <scene><grid>false</grid><ambient>0.52 0.52 0.52 1</ambient><background>0.72 0.75 0.78 1</background><shadows>true</shadows></scene>
    <model name="ground_plane"><static>true</static><link name="link"><collision name="collision"><geometry><plane><normal>0 0 1</normal><size>1 1</size></plane></geometry></collision><visual name="visual"><geometry><plane><normal>0 0 1</normal><size>500 500</size></plane></geometry><material><ambient>0.46 0.50 0.47 1</ambient><diffuse>0.46 0.50 0.47 1</diffuse><specular>0.1 0.1 0.1 1</specular></material></visual></link></model>
    <light name="sunUTC" type="directional"><pose>0 0 500 0 0 0</pose><cast_shadows>true</cast_shadows><intensity>1</intensity><direction>0.001 0.625 -0.78</direction><diffuse>0.904 0.904 0.904 1</diffuse><specular>0.271 0.271 0.271 1</specular><attenuation><range>2000</range><linear>0</linear><constant>1</constant><quadratic>0</quadratic></attenuation></light>
    <spherical_coordinates><surface_model>EARTH_WGS84</surface_model><world_frame_orientation>ENU</world_frame_orientation><latitude_deg>47.397971057728974</latitude_deg><longitude_deg>8.546163739800146</longitude_deg><elevation>0</elevation></spherical_coordinates>
{models}
  </world>
</sdf>
"""
    return sdf, entities


def write_world() -> dict[str, Any]:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    WORLD_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = world_payload()
    sdf, entities = build_world_sdf(data)
    WORLD_PATH.write_text(sdf, encoding="utf-8")
    manifest = {
        "scenario_id": data["scenario_id"],
        "world_file": str(WORLD_PATH.relative_to(PROJECT_ROOT)),
        "coordinate_frame": data["coordinate_frame"],
        "incident_origin_enu_m": ORIGIN_ENU_M,
        "source_world_hash": world_hash(data),
        "required_source_ids": flatten_required_source_ids(data),
        "generated_model_or_visual_names": [entity.gazebo_entity_name for entity in entities],
        "entity_presence_by_source_id": [
            {
                "source_id": entity.source_id,
                "source_kind": entity.source_kind,
                "entity_kind": entity.entity_kind,
                "gazebo_entity_name": entity.gazebo_entity_name,
                "pose_xyz_rpy": list(entity.pose_xyz_rpy),
                "presence_verified": False,
            }
            for entity in entities
        ],
        "generated_at_utc": utc_now(),
    }
    WORLD_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def build_presence_from_model_list(model_names: list[str]) -> dict[str, Any]:
    manifest = json.loads(WORLD_MANIFEST_PATH.read_text(encoding="utf-8")) if WORLD_MANIFEST_PATH.exists() else write_world()
    model_set = set(model_names)
    entries = []
    for entry in manifest["entity_presence_by_source_id"]:
        item = dict(entry)
        item["presence_verified"] = item["gazebo_entity_name"] in model_set
        entries.append(item)
    return {
        "world_name": "urban_collapse_v1",
        "collected_at_utc": utc_now(),
        "model_names": sorted(model_names),
        "entity_presence_by_source_id": entries,
        "all_required_source_ids_present": all(item["presence_verified"] for item in entries),
    }


if __name__ == "__main__":
    print(json.dumps(write_world(), indent=2, sort_keys=True))
