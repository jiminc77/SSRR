"""Deterministic non-executing mission preview and approval helpers."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from math import hypot
from pathlib import Path
from typing import Any

from sar_copilot.disaster_world import world_payload
from src.safety_checker import (
    evaluate_mission_altitude,
    evaluate_mission_link_distance,
    evaluate_mission_range,
)
from src.safety_config import SafetyConfig, load_safety_config


SAFETY_CONFIG_PATH = Path("config/safety.yaml")
DEFAULT_APPROVAL_LOG_PATH = Path("artifacts/mission_preview_approvals.jsonl")
NO_EXECUTION_STATEMENT = (
    "No vehicle command was emitted; execution is disabled in Milestone 4."
)
HAZARD_STANDOFF_MIN_M = 1.5
LAUNCH_POINT = {"x": 20.0, "y": 20.0, "altitude_m": 30.0}


@dataclass(frozen=True)
class ApprovalWriteResult:
    approval_record: dict[str, Any]
    artifact_log_record: dict[str, Any]
    log_path: str


def build_mission_preview(
    observation_contract: dict[str, Any],
    *,
    world: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic offline mission preview from a valid contract."""

    scenario = deepcopy(world) if world is not None else world_payload()
    contract = deepcopy(observation_contract)
    task_type = contract["task_type"]
    camera_id = scenario["camera_view"]["id"]
    map_id = scenario["map_view"]["id"]

    if task_type == "inspect_side":
        preview = _inspect_side_preview(contract, scenario)
    elif task_type == "show_surroundings":
        preview = _show_surroundings_preview(contract, scenario)
    elif task_type == "zoom_roi":
        preview = _zoom_roi_preview(contract, scenario)
    elif task_type == "return_to_launch":
        preview = _return_to_launch_preview(contract, scenario)
    elif task_type == "hold_position":
        preview = _hold_position_preview(contract, scenario)
    else:
        raise ValueError(f"unsupported contract task_type for preview: {task_type}")

    max_altitude = max(waypoint["altitude_m"] for waypoint in preview["waypoints"])
    estimated_distance = _path_distance_m(_start_point(scenario), preview["waypoints"])
    rtl_distance = _distance_to_launch(preview["waypoints"][-1])

    preview.update(
        {
            "preview_id": f"preview-{contract['contract_id'].removeprefix('contract-')}",
            "contract_id": contract["contract_id"],
            "task_instance_id": contract["task_instance_id"],
            "command_text": contract["command_text"],
            "task_type": task_type,
            "schema_version": "1.0.0",
            "world_reference": {
                "scenario_id": scenario["scenario_id"],
                "coordinate_frame": scenario["coordinate_frame"],
                "map_view_id": map_id,
                "camera_view_id": camera_id,
                "drone_pose_id": scenario["drone_pose"]["id"],
            },
            "map_overlay_id": f"map_overlay_{map_id}_{task_type}",
            "camera_overlay_id": f"camera_overlay_{camera_id}_{task_type}",
            "estimated_distance_m": round(estimated_distance, 2),
            "rtl_distance_m": round(rtl_distance, 2),
            "max_altitude_m": max_altitude,
            "requires_operator_approval": bool(
                contract["constraints"]["requires_operator_approval"]
            ),
            "execution_status": "preview_only",
            "execution_disabled": True,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
            "no_execution_statement": NO_EXECUTION_STATEMENT,
        }
    )
    return preview


def evaluate_preview_safety(
    mission_preview: dict[str, Any],
    *,
    config: SafetyConfig | None = None,
    world: dict[str, Any] | None = None,
    safety_config_source: str = str(SAFETY_CONFIG_PATH),
) -> dict[str, Any]:
    """Evaluate deterministic safety checks for a non-executing preview."""

    scenario = deepcopy(world) if world is not None else world_payload()
    safety_config = config if config is not None else load_safety_config(SAFETY_CONFIG_PATH)
    checks = [
        _check_from_result(
            "altitude_bounds",
            evaluate_mission_altitude(mission_preview["max_altitude_m"], safety_config),
        ),
        _check_from_result(
            "range_with_reserve",
            evaluate_mission_range(
                mission_preview["estimated_distance_m"],
                mission_preview["rtl_distance_m"],
                safety_config,
            ),
        ),
        _check_from_result(
            "link_distance",
            evaluate_mission_link_distance(
                _max_link_distance_m(scenario, mission_preview["waypoints"]),
                safety_config,
            ),
        ),
        _world_bounds_check(scenario, mission_preview["waypoints"]),
        _hazard_standoff_check(scenario, mission_preview["waypoints"]),
    ]
    passed = all(check["passed"] for check in checks)
    return {
        "safety_status": "passed" if passed else "failed",
        "passed": passed,
        "checks": checks,
        "safety_config_source": safety_config_source,
        "execution_disabled": True,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
    }


def build_approval_gate(
    mission_preview: dict[str, Any] | None,
    safety_report: dict[str, Any] | None,
    *,
    parse_error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return approval gating state. Approval is preview-only."""

    if parse_error is not None:
        return _approval_gate(
            status="blocked_parse_error",
            can_approve=False,
            reason="Parsing failed; no preview exists for approval.",
        )
    if mission_preview is None or safety_report is None:
        return _approval_gate(
            status="blocked_parse_error",
            can_approve=False,
            reason="A parsed contract and preview are required before approval.",
        )
    if not safety_report["passed"]:
        return _approval_gate(
            status="blocked_unsafe",
            can_approve=False,
            reason="Safety failed; preview approval is blocked.",
        )
    return _approval_gate(
        status="ready_for_preview_approval",
        can_approve=True,
        reason="Safety passed; operator may approve the preview artifact only.",
    )


def approve_preview(
    mission_preview: dict[str, Any],
    safety_report: dict[str, Any],
    *,
    operator_id: str,
    log_path: str | Path = DEFAULT_APPROVAL_LOG_PATH,
    timestamp: str | None = None,
) -> ApprovalWriteResult:
    """Approve a safe preview artifact and append a structured JSONL log."""

    gate = build_approval_gate(mission_preview, safety_report)
    if not gate["can_approve"]:
        raise ValueError(gate["reason"])

    approved_at = timestamp or _utc_now()
    approval_record = {
        "approval_status": "approved_preview_only",
        "approved_at": approved_at,
        "operator_id": operator_id,
        "preview_id": mission_preview["preview_id"],
        "contract_id": mission_preview["contract_id"],
        "execution_enabled": False,
        "execution_disabled": True,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "no_execution_statement": NO_EXECUTION_STATEMENT,
    }
    artifact_log_record = build_artifact_log_record(
        record_type="approved_preview",
        mission_preview=mission_preview,
        safety_report=safety_report,
        approval_status="approved_preview_only",
        operator_id=operator_id,
        timestamp=approved_at,
    )
    resolved_log_path = write_artifact_log_record(artifact_log_record, log_path=log_path)
    return ApprovalWriteResult(
        approval_record=approval_record,
        artifact_log_record=artifact_log_record,
        log_path=str(resolved_log_path),
    )


def build_artifact_log_record(
    *,
    record_type: str,
    mission_preview: dict[str, Any] | None,
    safety_report: dict[str, Any] | None,
    approval_status: str,
    operator_id: str | None,
    timestamp: str,
    command_text: str | None = None,
    contract_id: str | None = None,
    preview_id: str | None = None,
) -> dict[str, Any]:
    """Build a structured artifact-log-ready record."""

    preview = mission_preview or {}
    safety = safety_report or {}
    return {
        "record_type": record_type,
        "command_text": command_text or preview.get("command_text"),
        "contract_id": contract_id or preview.get("contract_id"),
        "preview_id": preview_id or preview.get("preview_id"),
        "safety_status": safety.get("safety_status", "not_run"),
        "approval_status": approval_status,
        "operator_id": operator_id,
        "timestamp": timestamp,
        "execution_status": (
            "approved_preview_only"
            if record_type == "approved_preview"
            else record_type
        ),
        "execution_disabled": True,
        "execution_enabled": False,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "no_execution_statement": NO_EXECUTION_STATEMENT,
    }


def write_artifact_log_record(
    artifact_log_record: dict[str, Any],
    *,
    log_path: str | Path = DEFAULT_APPROVAL_LOG_PATH,
) -> Path:
    """Append a JSONL artifact log record and return the written path."""

    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(artifact_log_record, sort_keys=True) + "\n")
    return path


def _inspect_side_preview(
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    building = _entity_by_id(world["buildings"], contract["target"]["entity_id"])
    altitude = contract["viewpoint_policy"]["altitude_m"]
    computation = _building_side_viewpoint(world, building, contract["viewpoint_policy"], side=contract.get("side", "behind"))
    waypoint = {
        "id": f"wp_inspect_side_{contract.get('side', 'behind')}_{building['id']}",
        "x": computation["computed_viewpoint"]["x"],
        "y": computation["computed_viewpoint"]["y"],
        "altitude_m": altitude,
        "action": "hold_side_view",
        "target_entity_id": building["id"],
    }
    computation["computed_viewpoint"]["altitude_m"] = altitude
    return {
        "target_entity_id": building["id"],
        "target_label": building["label"],
        "roi_id": None,
        "viewpoint_policy": deepcopy(contract["viewpoint_policy"]),
        "viewpoint_computation": computation,
        "waypoints": [waypoint],
        "action_summaries": [
            f"Fly preview line to {contract.get('side', 'behind')}-side standoff for {building['label']}",
            f"Hold camera side_view on {building['id']}",
        ],
        "overlays": [
            _overlay("camera", "target_outline", building["id"]),
            _overlay("map", "preview_path", waypoint["id"]),
        ],
    }


def _show_surroundings_preview(
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    building = _entity_by_id(world["buildings"], contract["target"]["entity_id"])
    altitude = contract["viewpoint_policy"]["altitude_m"]
    computation = _building_orbit_viewpoints(world, building, contract["viewpoint_policy"])
    waypoints = []
    for item in computation["computed_viewpoints"]:
        waypoints.append({
            "id": item["id"],
            "x": item["x"],
            "y": item["y"],
            "altitude_m": altitude,
            "action": "orbit_capture",
            "target_entity_id": building["id"],
        })
    return {
        "target_entity_id": building["id"],
        "target_label": building["label"],
        "roi_id": None,
        "viewpoint_policy": deepcopy(contract["viewpoint_policy"]),
        "viewpoint_computation": computation,
        "waypoints": waypoints,
        "action_summaries": [
            f"Orbit {building['label']} from geometry-derived standoff points",
            "Collect deterministic surroundings overview overlays",
        ],
        "overlays": [
            _overlay("camera", "orbit_center", building["id"]),
            _overlay("map", "orbit_ring", building["id"]),
        ],
    }


def _zoom_roi_preview(
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    target = _entity_by_id(world["search_targets"], contract["roi"]["source_overlay_id"])
    altitude = contract["viewpoint_policy"]["altitude_m"]
    computation = _roi_viewpoint(world, target, contract["roi"], contract["viewpoint_policy"])
    waypoint = {
        "id": f"wp_zoom_roi_{target['id']}",
        "x": computation["computed_viewpoint"]["x"],
        "y": computation["computed_viewpoint"]["y"],
        "altitude_m": altitude,
        "action": "hold_roi_zoom",
        "roi_id": contract["roi"]["roi_id"],
        "target_entity_id": target["id"],
    }
    computation["computed_viewpoint"]["altitude_m"] = altitude
    return {
        "target_entity_id": target["id"],
        "target_label": target["label"],
        "roi_id": contract["roi"]["roi_id"],
        "source_overlay_id": contract["roi"]["source_overlay_id"],
        "viewpoint_policy": deepcopy(contract["viewpoint_policy"]),
        "viewpoint_computation": computation,
        "waypoints": [waypoint],
        "action_summaries": [
            f"Frame ROI {contract['roi']['roi_id']}",
            f"Hold deterministic zoom preview on {target['id']}",
        ],
        "overlays": [
            _overlay("camera", "roi_box", contract["roi"]["roi_id"]),
            _overlay("map", "target_marker", target["id"]),
        ],
    }


def _current_pose_for_preview(world: dict[str, Any]) -> dict[str, Any]:
    pose = world["drone_pose"]
    return {
        "x": float(pose["x"]),
        "y": float(pose["y"]),
        "z": float(pose.get("z", 0.0)),
        "heading_degrees": float(pose.get("heading_degrees", 0.0)),
        "source": pose.get("source", "world.drone_pose"),
        "timestamp_utc": pose.get("timestamp_utc"),
    }


def _building_geometry(building: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity_id": building["id"],
        "label": building["label"],
        "x": float(building["x"]),
        "y": float(building["y"]),
        "width": float(building["width"]),
        "height": float(building["height"]),
        "center": {
            "x": float(building["x"]) + float(building["width"]) / 2.0,
            "y": float(building["y"]) + float(building["height"]) / 2.0,
        },
    }


def _unit_from_current_to_target(current: dict[str, Any], target: dict[str, float]) -> dict[str, float]:
    dx = float(target["x"]) - float(current["x"])
    dy = float(target["y"]) - float(current["y"])
    distance = hypot(dx, dy)
    if distance > 1e-6:
        return {"x": dx / distance, "y": dy / distance, "distance_m": distance}
    return {"x": 1.0, "y": 0.0, "distance_m": 0.0}


def _clamp_point(world: dict[str, Any], x: float, y: float, *, margin_m: float = 2.0) -> dict[str, float]:
    bounds = world["world_bounds"]
    return {
        "x": round(max(float(bounds["min_x"]) + margin_m, min(float(bounds["max_x"]) - margin_m, x)), 2),
        "y": round(max(float(bounds["min_y"]) + margin_m, min(float(bounds["max_y"]) - margin_m, y)), 2),
    }


def _building_side_viewpoint(world: dict[str, Any], building: dict[str, Any], policy: dict[str, Any], *, side: str) -> dict[str, Any]:
    current = _current_pose_for_preview(world)
    geometry = _building_geometry(building)
    center = geometry["center"]
    direction = _unit_from_current_to_target(current, center)
    standoff = float(policy.get("standoff_m", 18.0))
    half_extent = max(geometry["width"], geometry["height"]) / 2.0
    if side != "behind":
        direction = {"x": -direction["x"], "y": -direction["y"], "distance_m": direction["distance_m"]}
    raw_x = center["x"] + direction["x"] * (half_extent + standoff)
    raw_y = center["y"] + direction["y"] * (half_extent + standoff)
    point = _clamp_point(world, raw_x, raw_y)
    return {
        "algorithm": "building_center_plus_current_pose_ray_standoff",
        "side": side,
        "selected_building_id": building["id"],
        "building_geometry": geometry,
        "current_pose": current,
        "direction_from_current_to_building": {"x": round(direction["x"], 4), "y": round(direction["y"], 4)},
        "standoff_m": standoff,
        "raw_viewpoint": {"x": round(raw_x, 2), "y": round(raw_y, 2)},
        "computed_viewpoint": point,
        "distance_to_target_m": round(hypot(point["x"] - center["x"], point["y"] - center["y"]), 2),
    }


def _building_orbit_viewpoints(world: dict[str, Any], building: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    current = _current_pose_for_preview(world)
    geometry = _building_geometry(building)
    center = geometry["center"]
    standoff = float(policy.get("standoff_m", 16.0))
    radius_x = geometry["width"] / 2.0 + standoff
    radius_y = geometry["height"] / 2.0 + standoff
    raw_points = [
        ("north", center["x"], center["y"] - radius_y),
        ("east", center["x"] + radius_x, center["y"]),
        ("south", center["x"], center["y"] + radius_y),
        ("west", center["x"] - radius_x, center["y"]),
    ]
    points = []
    for label, x, y in raw_points:
        point = _clamp_point(world, x, y)
        points.append({"id": f"wp_orbit_{label}_{building['id']}", "x": point["x"], "y": point["y"], "side": label})
    return {
        "algorithm": "building_bounds_plus_orbit_standoff",
        "selected_building_id": building["id"],
        "building_geometry": geometry,
        "current_pose": current,
        "standoff_m": standoff,
        "orbit_radius_x_m": round(radius_x, 2),
        "orbit_radius_y_m": round(radius_y, 2),
        "computed_viewpoints": points,
    }


def _roi_viewpoint(world: dict[str, Any], target: dict[str, Any], roi: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    current = _current_pose_for_preview(world)
    target_point = {"x": float(target["x"]), "y": float(target["y"])}
    direction = _unit_from_current_to_target(current, target_point)
    standoff = float(policy.get("standoff_m", 10.0))
    raw_x = target_point["x"] - direction["x"] * standoff
    raw_y = target_point["y"] - direction["y"] * standoff
    point = _clamp_point(world, raw_x, raw_y)
    return {
        "algorithm": "roi_target_minus_current_pose_ray_standoff",
        "roi_id": roi["roi_id"],
        "source_overlay_id": roi["source_overlay_id"],
        "target_geometry": {"entity_id": target["id"], "label": target["label"], **target_point},
        "current_pose": current,
        "direction_from_current_to_roi": {"x": round(direction["x"], 4), "y": round(direction["y"], 4)},
        "standoff_m": standoff,
        "raw_viewpoint": {"x": round(raw_x, 2), "y": round(raw_y, 2)},
        "computed_viewpoint": point,
        "distance_to_target_m": round(hypot(point["x"] - target_point["x"], point["y"] - target_point["y"]), 2),
    }


def _hold_position_preview(
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    del contract
    current = _current_pose_for_preview(world)
    raw_altitude = float(current.get("z") or LAUNCH_POINT["altitude_m"])
    altitude = raw_altitude if 20.0 <= raw_altitude <= 120.0 else LAUNCH_POINT["altitude_m"]
    waypoint = {
        "id": "wp_hold_current_position",
        "x": round(float(current["x"]), 2),
        "y": round(float(current["y"]), 2),
        "altitude_m": round(float(altitude), 2),
        "action": "hold_position",
        "target_entity_id": None,
    }
    return {
        "target_entity_id": None,
        "target_label": "Current position",
        "roi_id": None,
        "source_overlay_id": None,
        "viewpoint_policy": None,
        "viewpoint_computation": {
            "algorithm": "hold_current_live_or_world_pose",
            "current_pose": current,
            "computed_viewpoint": {"x": waypoint["x"], "y": waypoint["y"], "altitude_m": waypoint["altitude_m"]},
            "altitude_source": "current_pose_z" if altitude == raw_altitude else "default_launch_altitude_for_preview_safety",
        },
        "waypoints": [waypoint],
        "action_summaries": [
            "Hold current LOCAL_POSITION_NED through the PX4 OFFBOARD action wrapper",
            "No raw MAVLink or Gazebo pose is produced by the parser",
        ],
        "overlays": [
            _overlay("map", "hold_position", waypoint["id"]),
            _overlay("camera", "hold_reticle", waypoint["id"]),
        ],
    }


def _return_to_launch_preview(
    contract: dict[str, Any],
    world: dict[str, Any],
) -> dict[str, Any]:
    del contract, world
    return {
        "target_entity_id": None,
        "target_label": None,
        "roi_id": None,
        "source_overlay_id": None,
        "viewpoint_policy": None,
        "waypoints": [
            {
                "id": "wp_return_to_launch",
                "x": LAUNCH_POINT["x"],
                "y": LAUNCH_POINT["y"],
                "altitude_m": LAUNCH_POINT["altitude_m"],
                "action": "rtl_preview_only",
            }
        ],
        "action_summaries": [
            "Preview return path to launch point",
            "Do not emit RTL or any other vehicle command",
        ],
        "overlays": [
            _overlay("map", "rtl_path", "wp_return_to_launch"),
        ],
    }


def _approval_gate(status: str, can_approve: bool, reason: str) -> dict[str, Any]:
    return {
        "approval_status": status,
        "can_approve": can_approve,
        "reason": reason,
        "approval_scope": "preview_artifact_only",
        "execution_enabled": False,
        "execution_disabled": True,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
    }


def _check_from_result(check_id: str, result: Any) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "passed": result.passed,
        "reason": result.reason,
    }


def _world_bounds_check(world: dict[str, Any], waypoints: list[dict[str, Any]]) -> dict[str, Any]:
    bounds = world["world_bounds"]
    failures = [
        waypoint["id"]
        for waypoint in waypoints
        if not (
            bounds["min_x"] <= waypoint["x"] <= bounds["max_x"]
            and bounds["min_y"] <= waypoint["y"] <= bounds["max_y"]
        )
    ]
    if failures:
        return {
            "check_id": "world_bounds",
            "passed": False,
            "reason": f"waypoints outside world bounds: {', '.join(failures)}",
        }
    return {
        "check_id": "world_bounds",
        "passed": True,
        "reason": "all preview waypoints are inside urban_collapse_v1 world bounds",
    }


def _hazard_standoff_check(world: dict[str, Any], waypoints: list[dict[str, Any]]) -> dict[str, Any]:
    violations: list[str] = []
    for waypoint in waypoints:
        for hazard in world["hazards"]:
            clearance = hypot(waypoint["x"] - hazard["x"], waypoint["y"] - hazard["y"]) - hazard["radius"]
            if clearance < HAZARD_STANDOFF_MIN_M:
                violations.append(
                    f"{waypoint['id']} clearance {clearance:.2f}m from {hazard['id']}"
                )
    if violations:
        return {
            "check_id": "hazard_collision_standoff",
            "passed": False,
            "reason": "hazard standoff violation: " + "; ".join(violations),
        }
    return {
        "check_id": "hazard_collision_standoff",
        "passed": True,
        "reason": f"all preview waypoints maintain at least {HAZARD_STANDOFF_MIN_M:g}m hazard clearance",
    }


def _start_point(world: dict[str, Any]) -> dict[str, float]:
    pose = world["drone_pose"]
    return {"x": float(pose["x"]), "y": float(pose["y"]), "altitude_m": float(pose["z"])}


def _path_distance_m(start: dict[str, Any], waypoints: list[dict[str, Any]]) -> float:
    distance = 0.0
    previous = start
    for waypoint in waypoints:
        distance += hypot(waypoint["x"] - previous["x"], waypoint["y"] - previous["y"])
        previous = waypoint
    return distance


def _distance_to_launch(waypoint: dict[str, Any]) -> float:
    return hypot(waypoint["x"] - LAUNCH_POINT["x"], waypoint["y"] - LAUNCH_POINT["y"])


def _max_link_distance_m(world: dict[str, Any], waypoints: list[dict[str, Any]]) -> float:
    start = _start_point(world)
    return max(hypot(waypoint["x"] - start["x"], waypoint["y"] - start["y"]) for waypoint in waypoints)


def _entity_by_id(items: list[dict[str, Any]], entity_id: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == entity_id:
            return item
    raise KeyError(f"missing world entity {entity_id}")


def _overlay(surface: str, overlay_type: str, entity_id: str) -> dict[str, str]:
    return {
        "overlay_id": f"{surface}_{overlay_type}_{entity_id}",
        "surface": surface,
        "type": overlay_type,
        "entity_id": entity_id,
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
