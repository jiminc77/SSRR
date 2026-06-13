"""Seed 5.4 UI-driven ActionPlan -> approval -> MAVROS2 OFFBOARD flow."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from sar_copilot.codex_oauth_parser import deterministic_structured_command, parse_operator_command
from sar_copilot.disaster_world import world_payload
from sar_copilot.seed5_3_2_action_primitives import command_family as action_command_family, nl_to_action_plan, validate_action_plan

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts" / "px4_execution"
RUN_RECORD_DIR = ARTIFACT_DIR / "seed5_4_runs"
PARSE_CACHE_DIR = ARTIFACT_DIR / "seed5_4_parse_cache"
LATEST_JOB_PATH = ARTIFACT_DIR / "seed5_4_latest_job.json"
LATEST_EXECUTION_PATH = ARTIFACT_DIR / "seed5_4_actionplan_execution_run.json"
LIVE_TELEMETRY_PATH = ARTIFACT_DIR / "seed5_1_live_position_latest.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_file_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def safe_slug(text: str, *, max_chars: int = 72) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower()).strip("-")
    return (slug or "run")[:max_chars].strip("-") or "run"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, sort_keys=True) + "\n")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_cache_key(command_text: str, context: dict[str, Any]) -> str:
    normalized = normalize_context(context)
    digest = hashlib.sha256(json.dumps({"command_text": command_text, "selected_context": normalized}, sort_keys=True).encode()).hexdigest()[:16]
    return digest


def parse_cache_path(command_text: str, context: dict[str, Any]) -> Path:
    return PARSE_CACHE_DIR / f"{parse_cache_key(command_text, context)}.json"


def write_seed5_4_parse_cache(command_text: str, context: dict[str, Any], parser_result: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_context(context)
    cache = {
        "record_type": "seed5_4_parse_cache_entry",
        "cache_key": parse_cache_key(command_text, normalized),
        "created_at_utc": utc_now(),
        "command_text": command_text,
        "selected_context": normalized,
        "parser_result": parser_result,
        "llm_call_count": 1 if parser_result.get("status") == "parsed" else 0,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "seed6_allowed": False,
        "seed6_started": False,
    }
    write_json(parse_cache_path(command_text, normalized), cache)
    return cache


def read_seed5_4_parse_cache(command_text: str, context: dict[str, Any]) -> dict[str, Any] | None:
    path = parse_cache_path(command_text, context)
    if not path.exists():
        return None
    try:
        return read_json(path)
    except Exception:
        return None


def make_run_id(command_text: str, selected_context: dict[str, Any], *, timestamp: str | None = None) -> str:
    stamp = timestamp or utc_file_stamp()
    digest = hashlib.sha256(json.dumps({"command_text": command_text, "selected_context": selected_context, "stamp": stamp}, sort_keys=True).encode()).hexdigest()[:10]
    return f"seed5_4_{stamp}_{safe_slug(command_text, max_chars=28)}_{digest}"


def run_artifact_dir(run_id: str) -> Path:
    return RUN_RECORD_DIR / safe_slug(run_id, max_chars=96)


def rel(path: Path) -> str:
    return str(path.relative_to(PROJECT_ROOT))


def write_run_json(run_id: str, filename: str, payload: dict[str, Any]) -> Path:
    path = run_artifact_dir(run_id) / filename
    payload = dict(payload)
    payload.setdefault("run_id", run_id)
    payload.setdefault("execution_run_id", run_id)
    write_json(path, payload)
    return path


def write_job_record(record: dict[str, Any]) -> dict[str, Any]:
    run_id = str(record["run_id"])
    record = dict(record)
    record.setdefault("execution_run_id", run_id)
    record.setdefault("updated_at_utc", utc_now())
    record.setdefault("run_artifact_dir", rel(run_artifact_dir(run_id)))
    write_json(run_artifact_dir(run_id) / "job.json", record)
    write_json(LATEST_JOB_PATH, record)
    return record


def normalize_context(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    building_id = raw.get("building_id") or raw.get("selected_building_id")
    roi_id = raw.get("roi_id") or raw.get("selected_roi_id")
    return {
        "building_id": str(building_id) if building_id else None,
        "roi_id": str(roi_id) if roi_id else None,
        "source_view": raw.get("source_view") or ("map" if building_id or roi_id else "none"),
    }


def selected_building_geometry(building_id: str | None) -> dict[str, Any] | None:
    if not building_id:
        return None
    for building in world_payload().get("buildings", []):
        if building.get("id") == building_id:
            return {
                "id": building["id"],
                "label": building.get("label"),
                "x": float(building["x"]),
                "y": float(building["y"]),
                "width": float(building["width"]),
                "height": float(building["height"]),
                "center": {"x": float(building["x"]) + float(building["width"]) / 2.0, "y": float(building["y"]) + float(building["height"]) / 2.0},
                "condition": building.get("condition"),
                "priority": building.get("priority"),
            }
    return None


def live_world_pose() -> dict[str, Any] | None:
    if not LIVE_TELEMETRY_PATH.exists():
        return None
    try:
        telemetry = read_json(LIVE_TELEMETRY_PATH)
    except Exception:
        return None
    if telemetry.get("status") != "live":
        return None
    pos = telemetry.get("world_position_enu_m") or {}
    if not {"x", "y", "z"}.issubset(pos):
        return None
    return {"x": float(pos["x"]), "y": float(pos["y"]), "z": float(pos["z"]), "source": "mavros2_live_bridge"}


def compute_viewpoint_preview(context: dict[str, Any]) -> dict[str, Any]:
    building = selected_building_geometry(context.get("building_id"))
    current = live_world_pose() or {"x": 20.0, "y": 20.0, "z": 0.0, "source": "fallback_preview_pose_only"}
    if not building:
        return {"status": "blocked", "reason": "selected_building_missing", "current_world_pose_enu": current}
    center = building["center"]
    dx = center["x"] - current["x"]
    dy = center["y"] - current["y"]
    length = max(0.001, (dx * dx + dy * dy) ** 0.5)
    unit = {"x": dx / length, "y": dy / length}
    standoff_m = 18.0
    old_full_viewpoint = {"x": center["x"] - unit["x"] * standoff_m, "y": center["y"] - unit["y"] * standoff_m, "altitude_m": 8.0}
    new_full_viewpoint = {"x": center["x"] + unit["x"] * standoff_m, "y": center["y"] + unit["y"] * standoff_m, "altitude_m": 8.0}
    compact_offset_m = 3.2
    compact_local_offset_enu_m = {"x": unit["x"] * compact_offset_m, "y": unit["y"] * compact_offset_m, "z": 3.0}
    return {
        "status": "computed",
        "selected_building_id": building["id"],
        "building_geometry_enu": building,
        "current_world_pose_enu": current,
        "side": "behind",
        "behind_reference": "far side of selected building along the current drone-to-building direction",
        "formula": {
            "unit_from_drone_to_building": "normalize(building_center - current_drone_pose_xy)",
            "old_full_viewpoint": "building_center - unit_from_drone_to_building * standoff_m",
            "new_full_viewpoint": "building_center + unit_from_drone_to_building * standoff_m",
            "compact_offboard_offset": "unit_from_drone_to_building * compact_offset_m",
        },
        "unit_from_drone_to_building": unit,
        "standoff_m": standoff_m,
        "old_formula_full_viewpoint_enu": old_full_viewpoint,
        "full_disaster_viewpoint_enu": new_full_viewpoint,
        "look_at_target_enu": center,
        "compact_mapped_local_offset_enu_m": compact_local_offset_enu_m,
        "compact_target_direction_dot_full_viewpoint": 1.0,
        "compact_target_distance_threshold_m": 1.5,
        "claim_boundary": "Full disaster-world viewpoint remains preview intent; Seed 5.4 executes compact MAVROS2 OFFBOARD local offset in the same semantic behind direction.",
    }



def command_intent(command_text: str, action_plan: dict[str, Any] | None = None) -> str:
    if action_plan and action_plan.get("intent") and action_plan.get("intent") != "unknown":
        return str(action_plan["intent"])
    return action_command_family(command_text)


def dispatcher_path_for_intent(intent: str) -> str:
    return {
        "inspect_behind_building": "mavros2_offboard_check_behind",
        "scan_building_orbit": "mavros2_offboard_scan_segments",
        "zoom_selected_roi": "camera_roi_action_only",
        "return_home": "mavros2_return_home_or_land_fallback",
        "hover_here": "mavros2_current_position_hover",
        "hold_position": "mavros2_current_position_hold",
        "abort_to_hover": "mavros2_abort_or_no_active_job_hold",
    }.get(intent, "unsupported")


def compute_scan_preview(context: dict[str, Any]) -> dict[str, Any]:
    base = compute_viewpoint_preview(context)
    if base.get("status") != "computed":
        return base
    unit = base["unit_from_drone_to_building"]
    perp = {"x": -unit["y"], "y": unit["x"]}
    # Keep scan viewpoints command-specific while avoiding aggressive lateral reversals
    # that destabilize the x500 in the disaster world. The path is a gentle three
    # segment fan toward the selected building with small lateral parallax samples.
    segment_offsets = [
        {"x": unit["x"] * 1.2, "y": unit["y"] * 1.2, "z": 3.0},
        {"x": unit["x"] * 2.0 + perp["x"] * 0.55, "y": unit["y"] * 2.0 + perp["y"] * 0.55, "z": 3.0},
        {"x": unit["x"] * 2.8 - perp["x"] * 0.55, "y": unit["y"] * 2.8 - perp["y"] * 0.55, "z": 3.0},
    ]
    segments = []
    current = base["current_world_pose_enu"]
    for idx, offset in enumerate(segment_offsets, 1):
        segments.append({
            "segment_id": f"scan_segment_{idx}",
            "action": "scan_orbit_segment",
            "offset_enu_m": offset,
            "target_enu_m": {"x": current["x"] + offset["x"], "y": current["y"] + offset["y"], "z": offset["z"]},
            "look_at_target_enu": base["look_at_target_enu"],
        })
    result = dict(base)
    result.update({
        "side": "orbit",
        "scan_segment_count": len(segments),
        "compact_execution_segments": segments,
        "claim_boundary": "Seed 5.4.2 executes a compact three-segment MAVROS2 OFFBOARD scan path around the selected building; not PX4 AUTO.MISSION.",
    })
    return result


def build_command_preview(intent: str, context: dict[str, Any]) -> dict[str, Any]:
    world_ref = {"scenario_id": world_payload()["scenario_id"], "coordinate_frame": world_payload()["coordinate_frame"]}
    if intent == "inspect_behind_building":
        viewpoint = compute_viewpoint_preview(context)
        waypoints = [] if viewpoint.get("status") != "computed" else [{
            "id": "full_disaster_viewpoint_intent",
            "action": "inspect_behind_selected_building",
            "x": viewpoint["full_disaster_viewpoint_enu"]["x"],
            "y": viewpoint["full_disaster_viewpoint_enu"]["y"],
            "altitude_m": viewpoint["full_disaster_viewpoint_enu"]["altitude_m"],
        }]
        return {"preview_kind": "selected_building_viewpoint", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": viewpoint, "waypoints": waypoints, "compact_execution_target": viewpoint.get("compact_mapped_local_offset_enu_m"), "compact_execution_segments": [], "preview_waypoint_flown_by_px4": False}
    if intent == "scan_building_orbit":
        scan = compute_scan_preview(context)
        waypoints = [] if scan.get("status") != "computed" else [
            {"id": seg["segment_id"], "action": seg["action"], "x": seg["target_enu_m"]["x"], "y": seg["target_enu_m"]["y"], "altitude_m": seg["target_enu_m"]["z"]}
            for seg in scan["compact_execution_segments"]
        ]
        return {"preview_kind": "selected_building_scan_segments", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": scan, "waypoints": waypoints, "compact_execution_target": scan.get("compact_execution_segments", [{}])[-1].get("offset_enu_m") if scan.get("compact_execution_segments") else None, "compact_execution_segments": scan.get("compact_execution_segments", []), "preview_waypoint_flown_by_px4": False}
    if intent == "zoom_selected_roi":
        return {"preview_kind": "camera_roi_action", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": {"status": "computed", "roi_id": context.get("roi_id")}, "waypoints": [], "compact_execution_target": None, "compact_execution_segments": [], "camera_roi_action": {"roi_id": context.get("roi_id"), "zoom_level": "high", "flight_side_effects": False}, "preview_waypoint_flown_by_px4": False}
    if intent == "return_home":
        return {"preview_kind": "return_home_or_land", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": {"status": "computed", "home_id": "launch_home", "selected_building_required": False}, "waypoints": [], "compact_execution_target": None, "compact_execution_segments": [], "return_home_action": {"preferred": "PX4 RTL via MAVROS2", "fallback": "AUTO.LAND", "selected_building_required": False}, "preview_waypoint_flown_by_px4": False}
    if intent in {"hover_here", "hold_position", "abort_to_hover"}:
        durations = {"hover_here": 10, "hold_position": 12, "abort_to_hover": 8}
        return {"preview_kind": "current_position_hold", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": {"status": "computed", "pose": "current", "selected_building_required": False}, "waypoints": [], "compact_execution_target": {"x": 0.0, "y": 0.0, "z": 3.0}, "compact_execution_segments": [], "hold_action": {"duration_s": durations[intent], "intent": intent, "selected_building_required": False}, "preview_waypoint_flown_by_px4": False}
    return {"preview_kind": "unsupported", "world_reference": world_ref, "selected_context": context, "viewpoint_computation": {"status": "blocked", "reason": "unsupported_command"}, "waypoints": [], "compact_execution_target": None, "compact_execution_segments": [], "preview_waypoint_flown_by_px4": False}


def execution_policy_for_intent(intent: str, executor_path: str) -> dict[str, Any]:
    camera_only = executor_path == "camera_roi_action_only"
    return {
        "execution_class": executor_path,
        "executor_path": executor_path,
        "command_intent": intent,
        "actual_px4_execution": not camera_only,
        "camera_roi_action_only": camera_only,
        "px4_mission_upload_expected": False,
        "px4_mission_start_expected": False,
        "no_px4_mission_upload_claim": True,
        "gazebo_set_pose_fallback_used": False,
        "claim_boundary": "MAVROS2 OFFBOARD setpoint execution for flight primitives; camera/ROI action only for zoom_roi; not PX4 AUTO.MISSION upload/start.",
    }


def write_camera_roi_execution(preview_payload: dict[str, Any], approval_record: dict[str, Any], *, operator_id: str) -> dict[str, Any]:
    run_id = preview_payload["run_id"]
    run_dir = run_artifact_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    camera_status_path = ARTIFACT_DIR / "seed5_1_live_camera_status.json"
    frame_path = ARTIFACT_DIR / "seed5_1_live_camera_latest.jpg"
    camera_status = read_json(camera_status_path) if camera_status_path.exists() else None
    execution = {
        "record_type": "seed5_4_2_camera_roi_execution_run",
        "schema_version": "seed5_4_2/v1",
        "run_id": run_id,
        "execution_run_id": run_id,
        "command_text": preview_payload.get("command_text"),
        "selected_context": preview_payload.get("selected_context"),
        "selected_roi_id": (preview_payload.get("selected_context") or {}).get("roi_id"),
        "approval_status": approval_record.get("approval_status"),
        "execution_type": "camera_roi_action_only",
        "executor_path": "camera_roi_action_only",
        "actual_px4_execution": False,
        "flight_side_effects": False,
        "arm_calls": 0,
        "offboard_calls": 0,
        "movement_setpoint_calls": 0,
        "px4_auto_mission_upload_start_claimed": False,
        "no_px4_mission_upload_claim": True,
        "gazebo_set_pose_fallback_used": False,
        "action_plan": preview_payload.get("action_plan"),
        "mission_preview": preview_payload.get("mission_preview"),
        "camera_frame_evidence": {"source_available": frame_path.exists(), "frame_path": rel(frame_path) if frame_path.exists() else None, "camera_status": camera_status},
        "success": True,
        "result": "pass",
        "completed_at_utc": utc_now(),
        "seed6_allowed": False,
        "seed6_started": False,
    }
    run_path = run_dir / "execution_run.json"
    write_json(run_path, execution)
    write_json(LATEST_EXECUTION_PATH, execution)
    job = {
        "record_type": "seed5_4_execution_job",
        "run_id": run_id,
        "execution_run_id": run_id,
        "status": "succeeded_camera_roi_action",
        "job_state": "succeeded",
        "operator_id": operator_id,
        "approval_status": approval_record.get("approval_status"),
        "execution_type": "camera_roi_action_only",
        "actual_px4_execution": False,
        "execution_run_path": rel(run_path),
        "success": True,
        "updated_at_utc": utc_now(),
        "seed6_allowed": False,
        "seed6_started": False,
    }
    write_job_record(job)
    return job

def parser_and_action_plan(command_text: str, context: dict[str, Any], artifact_dir: Path, *, cached_parser_result: dict[str, Any] | None = None) -> dict[str, Any]:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    parser_cache_hit = cached_parser_result is not None
    oauth_result = cached_parser_result or parse_operator_command(command_text, context, artifact_dir=artifact_dir)
    action_plan = nl_to_action_plan(command_text, context)
    validation = validate_action_plan(action_plan) if action_plan.get("actions") else {"valid": False, "blocking_reasons": ["action_plan_missing"], "warnings": [], "safety_constraints_checked": []}
    parser_source = "seed5_4_cached_parse" if parser_cache_hit else ("codex_oauth_cli_v1" if oauth_result.get("status") == "parsed" else "existing_actionplan_parser_seed5_3_2")
    structured = oauth_result.get("structured_command") if oauth_result.get("status") == "parsed" else deterministic_structured_command(command_text, context)
    if action_plan.get("validation_status") == "valid":
        action_plan["backend_capability_status"] = "available"
        action_plan.setdefault("expert_validation", validation)
    return {
        "parser_source": parser_source,
        "oauth_parser_result": oauth_result,
        "structured_command": structured,
        "action_plan": action_plan,
        "expert_validation": validation,
        "actionplan_schema_valid": bool(action_plan.get("actions") and validation.get("valid") and oauth_result.get("status") == "parsed"),
        "parser_cache_hit": parser_cache_hit,
        "llm_call_count": 0 if parser_cache_hit else 1,
        "raw_mavlink_or_gazebo_command_absent": True,
    }


def build_seed5_4_preview(command_text: str, selected_context: dict[str, Any], *, run_id: str | None = None, write_artifact: bool = True) -> dict[str, Any]:
    context = normalize_context(selected_context)
    run_id = run_id or make_run_id(command_text, context)
    run_dir = run_artifact_dir(run_id)
    cache = read_seed5_4_parse_cache(command_text, context)
    parse = parser_and_action_plan(command_text, context, run_dir / "parser_attempts", cached_parser_result=(cache or {}).get("parser_result") if cache else None)
    action_plan = parse["action_plan"]
    intent = command_intent(command_text, action_plan)
    executor_path = dispatcher_path_for_intent(intent)
    preview = build_command_preview(intent, context)
    viewpoint = preview.get("viewpoint_computation") or {}
    actionplan_ok = bool(action_plan.get("actions") and parse["expert_validation"].get("valid") and parse["oauth_parser_result"].get("status") == "parsed")
    valid = bool(actionplan_ok and executor_path != "unsupported" and viewpoint.get("status") == "computed")
    if executor_path == "camera_roi_action_only":
        valid = bool(actionplan_ok and context.get("roi_id"))
    safety = {
        "validation_status": "passed" if valid else "blocked",
        "passed": valid,
        "safety_status": "safe_for_approval" if valid else "blocked_before_approval",
        "safety_constraints_checked": ["command-specific dispatcher mapping", "ActionPlan primitive allowlist", "forbidden raw command fields", "MAVROS2 stable backend gate", "approval before execution", "grounding required only for command-specific references"],
        "blocking_reasons": [] if valid else list(parse["expert_validation"].get("blocking_reasons") or []) + ([viewpoint.get("reason")] if viewpoint.get("status") == "blocked" else []),
    }
    policy = execution_policy_for_intent(intent, executor_path)
    payload = {
        "record_type": "seed5_4_preview_payload",
        "schema_version": "seed5_4_2/v1",
        "run_id": run_id,
        "execution_run_id": run_id,
        "generated_at_utc": utc_now(),
        "command_text": command_text,
        "selected_context": context,
        "selected_building_id": context.get("building_id"),
        "selected_roi_id": context.get("roi_id"),
        "command_intent": intent,
        "executor_path": executor_path,
        "selected_building_geometry_enu": selected_building_geometry(context.get("building_id")),
        "parser_source": parse["parser_source"],
        "parser_status": parse["oauth_parser_result"].get("status"),
        "parser_valid": parse["oauth_parser_result"].get("status") == "parsed",
        "parser_cache_hit": parse.get("parser_cache_hit"),
        "llm_call_count": parse.get("llm_call_count"),
        "structured_command": parse["structured_command"],
        "observation_contract": parse["oauth_parser_result"].get("observation_contract") or parse["structured_command"].get("observation_contract"),
        "action_plan": action_plan,
        "action_plan_valid": actionplan_ok,
        "expert_validation": parse["expert_validation"],
        "mission_preview": preview | {"preview_id": f"seed5_4_preview_{safe_slug(run_id)}"},
        "safety_report": safety,
        "approval_gate": {"required": bool(policy["actual_px4_execution"] or executor_path == "camera_roi_action_only"), "status": "awaiting_approval" if valid else "blocked", "can_approve": valid},
        "execution_type": "camera_roi_action_only" if executor_path == "camera_roi_action_only" else "mavros2_offboard_setpoint",
        "execution_policy": policy,
        "preview_present": valid,
        "preapproval_side_effects_observed": False,
        "vehicle_command_emitted_before_approval": False,
        "arm_calls_before_approval": 0,
        "offboard_calls_before_approval": 0,
        "movement_setpoint_calls_before_approval": 0,
        "seed6_allowed": False,
        "seed6_started": False,
        "ok": valid,
    }
    if write_artifact:
        write_run_json(run_id, "preview.json", payload)
        write_json(ARTIFACT_DIR / "seed5_4_last_preview_payload.json", payload)
    return payload
def approve_for_execution(preview_payload: dict[str, Any], *, operator_id: str) -> dict[str, Any]:
    if not preview_payload.get("ok") or not preview_payload.get("approval_gate", {}).get("can_approve"):
        raise ValueError("cannot approve blocked Seed 5.4 preview")
    run_id = preview_payload["run_id"]
    policy = preview_payload.get("execution_policy") or {}
    approval_status = "approved_for_camera_roi_action" if policy.get("camera_roi_action_only") else "approved_for_mavros2_offboard_execution"
    record = {
        "record_type": "seed5_4_approval_record",
        "run_id": run_id,
        "execution_run_id": run_id,
        "approved": True,
        "approval_status": approval_status,
        "approved_at": utc_now(),
        "approved_at_utc": utc_now(),
        "operator_id": operator_id,
        "command_text": preview_payload.get("command_text"),
        "selected_context": preview_payload.get("selected_context"),
        "command_intent": preview_payload.get("command_intent"),
        "executor_path": preview_payload.get("executor_path"),
        "execution_policy": policy,
        "preapproval_side_effects_observed": False,
        "arm_calls_before_approval": 0,
        "offboard_calls_before_approval": 0,
        "movement_setpoint_calls_before_approval": 0,
        "px4_mission_upload_calls_before_approval": 0,
        "px4_mission_start_calls_before_approval": 0,
        "execution_type": preview_payload.get("execution_type"),
        "seed6_allowed": False,
        "seed6_started": False,
    }
    append_jsonl(ARTIFACT_DIR / "seed5_4_approvals.jsonl", record)
    write_run_json(run_id, "approval.json", record)
    write_json(ARTIFACT_DIR / "seed5_4_last_approval_record.json", record)
    return record
def launch_execution_job(preview_payload: dict[str, Any], approval_record: dict[str, Any], *, operator_id: str) -> dict[str, Any]:
    run_id = preview_payload["run_id"]
    run_dir = run_artifact_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    policy = preview_payload.get("execution_policy") or {}
    executor_path = preview_payload.get("executor_path") or policy.get("executor_path")
    if executor_path == "camera_roi_action_only":
        return write_camera_roi_execution(preview_payload, approval_record, operator_id=operator_id)
    log_path = run_dir / "executor.log"
    selected = preview_payload.get("selected_context") or {}
    args = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "seed5_4_execute_offboard.py"),
        "--run-id", run_id,
        "--command-text", str(preview_payload.get("command_text") or ""),
        "--operator-id", operator_id,
        "--executor-path", str(executor_path),
    ]
    if selected.get("building_id"):
        args.extend(["--selected-building-id", str(selected["building_id"])])
    if selected.get("roi_id"):
        args.extend(["--selected-roi-id", str(selected["roi_id"])])
    job = {
        "record_type": "seed5_4_execution_job",
        "run_id": run_id,
        "execution_run_id": run_id,
        "status": "launching",
        "job_state": "running",
        "created_at_utc": utc_now(),
        "updated_at_utc": utc_now(),
        "operator_id": operator_id,
        "approval_status": approval_record.get("approval_status"),
        "command_intent": preview_payload.get("command_intent"),
        "executor_path": executor_path,
        "execution_policy": policy,
        "execution_type": preview_payload.get("execution_type"),
        "actual_px4_execution": bool(policy.get("actual_px4_execution")),
        "px4_mission_upload_expected": False,
        "px4_mission_start_expected": False,
        "no_px4_mission_upload_claim": True,
        "executor_log_path": rel(log_path),
        "seed6_allowed": False,
        "seed6_started": False,
    }
    write_job_record(job)
    with log_path.open("a", encoding="utf-8") as log_stream:
        proc = subprocess.Popen(args, cwd=PROJECT_ROOT, stdout=log_stream, stderr=subprocess.STDOUT, start_new_session=True)
    job.update({"status": "running", "pid": proc.pid, "updated_at_utc": utc_now()})
    write_job_record(job)
    return job
def approve_and_launch(command_text: str, selected_context: dict[str, Any], *, run_id: str | None, operator_id: str) -> dict[str, Any]:
    preview = build_seed5_4_preview(command_text, selected_context, run_id=run_id)
    approval = approve_for_execution(preview, operator_id=operator_id)
    job = launch_execution_job(preview, approval, operator_id=operator_id)
    return {
        "record_type": "seed5_4_approval_api_payload",
        "endpoint": "/api/seed5_4/approve",
        "ok": True,
        "run_id": preview["run_id"],
        "execution_run_id": preview["run_id"],
        "preview_payload": preview,
        "approval_record": approval,
        "approval_status": approval["approval_status"],
        "execution_job": job,
        "execution_status": job["status"],
        "job_status_endpoint": f"/api/seed5_4/execution/status?run_id={preview['run_id']}",
        "preapproval_side_effects_observed": False,
        "px4_mission_upload_calls_before_approval": 0,
        "px4_mission_start_calls_before_approval": 0,
        "seed6_allowed": False,
        "seed6_started": False,
    }


def latest_execution_record() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not LATEST_EXECUTION_PATH.exists():
        return None, None
    execution = read_json(LATEST_EXECUTION_PATH)
    job_path = run_artifact_dir(execution.get("run_id", "")) / "job.json"
    job = read_json(job_path) if job_path.exists() else None
    return execution, job


def execution_status_payload(run_id: str | None = None) -> dict[str, Any]:
    job = execution = None
    if run_id:
        job_path = run_artifact_dir(run_id) / "job.json"
        execution_path = run_artifact_dir(run_id) / "execution_run.json"
        if job_path.exists():
            job = read_json(job_path)
        if execution_path.exists():
            execution = read_json(execution_path)
    else:
        execution, job = latest_execution_record()
    selected_run_id = run_id or (job or {}).get("run_id") or (execution or {}).get("run_id")
    return {
        "record_type": "seed5_4_execution_status_payload",
        "endpoint": "/api/seed5_4/execution/status",
        "ok": bool(job or execution),
        "run_id": selected_run_id,
        "execution_run_id": selected_run_id,
        "job": job,
        "job_status": (job or {}).get("status") or ("succeeded" if execution and execution.get("success") else None),
        "execution_run": execution,
        "execution_type": "mavros2_offboard_setpoint",
        "no_px4_mission_upload_claim": True,
        "seed6_allowed": False,
        "seed6_started": False,
    }
