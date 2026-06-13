"""Deterministic simulated disaster world for Milestone 2 UI views."""

from __future__ import annotations

from copy import deepcopy
from typing import Any


SCENARIO_ID = "urban_collapse_v1"
SCHEMA_VERSION = "1.0"
COORDINATE_FRAME = "local_enu_meters"


_WORLD: dict[str, Any] = {
    "scenario_id": SCENARIO_ID,
    "schema_version": SCHEMA_VERSION,
    "coordinate_frame": COORDINATE_FRAME,
    "world_bounds": {
        "min_x": 0,
        "min_y": 0,
        "max_x": 120,
        "max_y": 90,
        "units": "meters",
    },
    "buildings": [
        {
            "id": "bldg_triage_hall",
            "label": "Triage Hall",
            "x": 12,
            "y": 12,
            "width": 22,
            "height": 20,
            "floors": 2,
            "condition": "intact",
            "priority": "support",
        },
        {
            "id": "bldg_market_row",
            "label": "Market Row",
            "x": 45,
            "y": 8,
            "width": 25,
            "height": 18,
            "floors": 3,
            "condition": "damaged",
            "priority": "survey",
        },
        {
            "id": "bldg_apartment_east",
            "label": "Apartment East",
            "x": 82,
            "y": 10,
            "width": 24,
            "height": 28,
            "floors": 5,
            "condition": "collapsed",
            "priority": "rescue",
        },
        {
            "id": "bldg_clinic",
            "label": "Clinic",
            "x": 18,
            "y": 54,
            "width": 24,
            "height": 18,
            "floors": 2,
            "condition": "intact",
            "priority": "medical",
        },
        {
            "id": "bldg_school_wing",
            "label": "School Wing",
            "x": 58,
            "y": 50,
            "width": 32,
            "height": 24,
            "floors": 3,
            "condition": "damaged",
            "priority": "search",
        },
    ],
    "roads": [
        {
            "id": "road_main_avenue",
            "label": "Main Avenue",
            "start": {"x": 0, "y": 42},
            "end": {"x": 120, "y": 42},
            "status": "blocked",
            "blocked_by": "hazard_debris_main",
        },
        {
            "id": "road_north_service",
            "label": "North Service Road",
            "start": {"x": 0, "y": 6},
            "end": {"x": 120, "y": 6},
            "status": "open",
            "blocked_by": None,
        },
        {
            "id": "road_clinic_lane",
            "label": "Clinic Lane",
            "start": {"x": 30, "y": 0},
            "end": {"x": 30, "y": 90},
            "status": "open",
            "blocked_by": None,
        },
        {
            "id": "road_east_cut",
            "label": "East Cut",
            "start": {"x": 94, "y": 0},
            "end": {"x": 94, "y": 90},
            "status": "restricted",
            "blocked_by": "hazard_smoke_east",
        },
    ],
    "hazards": [
        {
            "id": "hazard_debris_main",
            "label": "Debris field",
            "type": "debris",
            "severity": "high",
            "x": 76,
            "y": 42,
            "radius": 8,
            "related_entity_id": "bldg_apartment_east",
        },
        {
            "id": "hazard_smoke_east",
            "label": "Smoke plume",
            "type": "smoke",
            "severity": "medium",
            "x": 96,
            "y": 34,
            "radius": 11,
            "related_entity_id": "bldg_apartment_east",
        },
        {
            "id": "hazard_powerline_school",
            "label": "Downed power line",
            "type": "powerline",
            "severity": "high",
            "x": 60,
            "y": 76,
            "radius": 5,
            "related_entity_id": "bldg_school_wing",
        },
    ],
    "search_targets": [
        {
            "id": "target_rooftop_01",
            "label": "Rooftop signal",
            "type": "visual_signal",
            "priority": "critical",
            "x": 88,
            "y": 24,
            "related_entity_id": "bldg_apartment_east",
        },
        {
            "id": "target_courtyard_02",
            "label": "Courtyard heat source",
            "type": "thermal_signature",
            "priority": "high",
            "x": 68,
            "y": 62,
            "related_entity_id": "bldg_school_wing",
        },
    ],
    "drone_pose": {
        "id": "drone_alpha",
        "x": 38,
        "y": 38,
        "z": 46,
        "heading_degrees": 72,
        "gimbal_pitch_degrees": -34,
        "camera_mode": "simulated_rgb",
    },
    "camera_view": {
        "id": "camera_view_alpha",
        "label": "Drone Alpha simulated camera",
        "viewpoint_pose_id": "drone_alpha",
        "visible_building_ids": [
            "bldg_market_row",
            "bldg_apartment_east",
            "bldg_school_wing",
        ],
        "visible_hazard_ids": ["hazard_debris_main", "hazard_smoke_east"],
        "visible_target_ids": ["target_rooftop_01"],
        "horizon_label": "east district collapse zone",
    },
    "map_view": {
        "id": "map_view_alpha",
        "label": "Incident map overview",
        "building_ids": [
            "bldg_triage_hall",
            "bldg_market_row",
            "bldg_apartment_east",
            "bldg_clinic",
            "bldg_school_wing",
        ],
        "road_ids": [
            "road_main_avenue",
            "road_north_service",
            "road_clinic_lane",
            "road_east_cut",
        ],
        "blocked_road_ids": ["road_main_avenue"],
        "hazard_ids": [
            "hazard_debris_main",
            "hazard_smoke_east",
            "hazard_powerline_school",
        ],
        "target_ids": ["target_rooftop_01", "target_courtyard_02"],
        "drone_pose_id": "drone_alpha",
    },
}


def world_payload() -> dict[str, Any]:
    """Return a copy of the deterministic disaster world payload."""

    return deepcopy(_WORLD)


def world_summary() -> dict[str, Any]:
    """Return compact world fields for embedding in /api/state."""

    world = _WORLD
    blocked_roads = [
        road["id"]
        for road in world["roads"]
        if road["status"] == "blocked"
    ]
    return {
        "scenario_id": world["scenario_id"],
        "schema_version": world["schema_version"],
        "coordinate_frame": world["coordinate_frame"],
        "building_count": len(world["buildings"]),
        "road_count": len(world["roads"]),
        "blocked_road_count": len(blocked_roads),
        "hazard_count": len(world["hazards"]),
        "search_target_count": len(world["search_targets"]),
        "drone_pose_id": world["drone_pose"]["id"],
        "camera_view_id": world["camera_view"]["id"],
        "map_view_id": world["map_view"]["id"],
    }
