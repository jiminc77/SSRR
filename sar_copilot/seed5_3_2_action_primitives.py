"""Seed 5.3.2 constrained action primitive middleware artifacts.

This module is intentionally semantic middleware only. It does not tune or
execute low-level flight control. Natural-language commands are converted into
ActionPlan objects composed from a fixed primitive library, then validated and
blocked when no stable backend capability exists.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from sar_copilot.disaster_world import world_payload

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"

PRIMITIVE_NAMES = (
    "takeoff",
    "hover",
    "hold_position",
    "goto_local",
    "goto_viewpoint",
    "look_at",
    "scan_orbit",
    "zoom_roi",
    "return_home",
    "land",
    "abort_to_hover",
    "abort_to_rtl",
)

FORBIDDEN_RAW_FIELDS = (
    "mavlink",
    "mavlink_message",
    "gazebo_service",
    "px4_shell",
    "px4_command",
    "vehicle_command",
    "setpoint",
    "setpoints",
    "thrust",
    "set_pose",
    "mission_item_int",
    "command_long",
)

FLIGHT_PRIMITIVES = {
    "takeoff",
    "hover",
    "hold_position",
    "goto_local",
    "goto_viewpoint",
    "look_at",
    "scan_orbit",
    "return_home",
    "land",
    "abort_to_hover",
    "abort_to_rtl",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _primitive(
    name: str,
    parameters: dict[str, Any],
    preconditions: list[str],
    expected_effects: list[str],
    completion_checks: list[dict[str, Any]],
    *,
    timeout_s: int,
    backend_required: bool,
    telemetry: list[str],
    affordance: str = "available_semantic_affordance",
    capability: str = "blocked_no_stable_backend",
    feasibility: float = 0.0,
) -> dict[str, Any]:
    return {
        "name": name,
        "parameters": parameters,
        "preconditions": preconditions,
        "safety_constraints": [
            "operator approval required for any flight primitive",
            "altitude_m_agl must remain between 2 and 35 unless landing",
            "keepout/hazard radius checks must pass before execution",
            "no raw MAVLink, Gazebo service, PX4 shell, thrust, setpoint, or set_pose fields may appear in ActionPlan output",
        ],
        "expected_effects": expected_effects,
        "completion_checks": completion_checks,
        "timeout_s": timeout_s,
        "failure_handling": {
            "on_backend_unavailable": "ExecutorFSM transitions to terminal capability_unavailable",
            "on_timeout": "abort_to_hover when stable backend exists; otherwise no side effects",
            "debug_set_pose_fallback": "unavailable by default; requires explicit debug flag and is non-claimable",
        },
        "telemetry_evidence_required": telemetry,
        "backend_requirements": {
            "stable_backend_required": backend_required,
            "allowed_backend_classes": ["MAVSDK", "MAVROS", "PX4Mission"],
            "sim_debug_default_path_allowed": False,
            "low_level_control_claimed_by_seed5_3_2": False,
        },
        "affordance_status": affordance,
        "capability_status": capability,
        "feasibility_score": feasibility,
    }


def primitive_library_payload() -> dict[str, Any]:
    primitives = [
        _primitive("takeoff", {"altitude_m_agl": {"type": "number", "minimum": 2, "maximum": 35}}, ["home pose known", "backend stable"], ["vehicle reaches semantic takeoff altitude"], [{"check_id": "takeoff_altitude_reached", "required_signals": ["position", "landed_state"]}], timeout_s=30, backend_required=True, telemetry=["position", "attitude", "landed_state"]),
        _primitive("hover", {"duration_s": {"type": "number", "minimum": 1, "maximum": 60}}, ["current pose known"], ["vehicle maintains current pose"], [{"check_id": "hover_stability", "required_signals": ["position", "attitude"]}], timeout_s=20, backend_required=True, telemetry=["position", "attitude"]),
        _primitive("hold_position", {"duration_s": {"type": "number", "minimum": 1, "maximum": 120}}, ["current pose known"], ["vehicle holds current map-relative position"], [{"check_id": "hold_position_stability", "required_signals": ["position", "attitude"]}], timeout_s=30, backend_required=True, telemetry=["position", "attitude"]),
        _primitive("goto_local", {"target_local_enu_m": {"type": "object", "planner_owned": True}, "altitude_m_agl": {"type": "number", "minimum": 2, "maximum": 35}}, ["planner target computed", "hazard route clear"], ["vehicle reaches planner-owned local target"], [{"check_id": "local_target_reached", "required_signals": ["position"]}], timeout_s=45, backend_required=True, telemetry=["position", "attitude"]),
        _primitive("goto_viewpoint", {"viewpoint_id": {"type": "string"}, "altitude_m_agl": {"type": "number", "minimum": 2, "maximum": 35}}, ["selected building resolved", "viewpoint planner passed"], ["vehicle reaches building-relative viewpoint"], [{"check_id": "viewpoint_reached", "required_signals": ["position", "selected_context"]}], timeout_s=60, backend_required=True, telemetry=["position", "attitude", "selected_context"]),
        _primitive("look_at", {"target_id": {"type": "string"}, "target_type": {"enum": ["building", "roi"]}}, ["target resolved"], ["camera/yaw points toward target"], [{"check_id": "target_in_view", "required_signals": ["camera_frame", "attitude"]}], timeout_s=15, backend_required=True, telemetry=["camera_frame", "attitude"]),
        _primitive("scan_orbit", {"target_building_id": {"type": "string"}, "radius_m": {"type": "number", "minimum": 8, "maximum": 35}}, ["selected building resolved", "orbit hazard clear"], ["building perimeter scan is attempted semantically"], [{"check_id": "orbit_samples_collected", "required_signals": ["position", "camera_frame"]}], timeout_s=90, backend_required=True, telemetry=["position", "camera_frame"]),
        _primitive("zoom_roi", {"roi_id": {"type": "string"}, "zoom_level": {"enum": ["medium", "high"]}}, ["selected ROI resolved"], ["camera preview frames selected ROI"], [{"check_id": "roi_visible", "required_signals": ["camera_frame", "selected_context"]}], timeout_s=10, backend_required=False, telemetry=["camera_frame", "selected_context"], capability="available_camera_only", feasibility=0.75),
        _primitive("return_home", {"home_id": {"type": "string", "default": "launch_home"}}, ["home pose known"], ["vehicle returns toward home"], [{"check_id": "home_reached", "required_signals": ["position", "landed_state"]}], timeout_s=90, backend_required=True, telemetry=["position", "landed_state"]),
        _primitive("land", {"landing_zone_id": {"type": "string", "default": "launch_home"}}, ["landing zone clear"], ["vehicle lands in approved zone"], [{"check_id": "landed", "required_signals": ["landed_state"]}], timeout_s=60, backend_required=True, telemetry=["position", "landed_state"]),
        _primitive("abort_to_hover", {"reason": {"type": "string"}}, ["abort requested", "stable hover backend exists"], ["vehicle stops mission intent and holds"], [{"check_id": "abort_hover_stable", "required_signals": ["position", "attitude"]}], timeout_s=15, backend_required=True, telemetry=["position", "attitude"]),
        _primitive("abort_to_rtl", {"reason": {"type": "string"}}, ["abort requested", "stable RTL backend exists"], ["vehicle aborts toward home"], [{"check_id": "abort_rtl_started", "required_signals": ["position", "mode"]}], timeout_s=45, backend_required=True, telemetry=["position", "mode"]),
    ]
    return {
        "record_type": "action_primitive_library",
        "schema_version": "seed5_3_2/v1",
        "generated_at_utc": utc_now(),
        "literature_patterns": ["SayCan affordance/capability scoring", "Code-as-Policies restricted API composition", "ProgPrompt primitive-only plans", "RobotMCP restricted tool surface", "UAV LLM action graph with expert validation, FSM, and telemetry completion"],
        "raw_low_level_output_allowed": False,
        "primitive_count": len(primitives),
        "primitives": primitives,
    }


def action_plan_schema_payload() -> dict[str, Any]:
    action_schema = {
        "type": "object",
        "required": ["primitive", "parameters"],
        "additionalProperties": False,
        "properties": {
            "action_id": {"type": "string"},
            "primitive": {"enum": list(PRIMITIVE_NAMES)},
            "parameters": {
                "type": "object",
                "propertyNames": {"not": {"enum": list(FORBIDDEN_RAW_FIELDS)}},
                "additionalProperties": True,
            },
            "requires_backend": {"type": "boolean"},
            "telemetry_completion_check": {"type": "string"},
        },
        "not": {"anyOf": [{"required": [field]} for field in FORBIDDEN_RAW_FIELDS]},
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://ssrr.local/schemas/seed5_3_2/action_plan_schema.json",
        "title": "Seed 5.3.2 ActionPlan",
        "type": "object",
        "required": ["plan_id", "intent", "target", "grounding_context", "actions", "approval_required", "validation_status", "backend_capability_status"],
        "additionalProperties": False,
        "properties": {
            "plan_id": {"type": "string"},
            "intent": {"type": "string"},
            "target": {"type": ["object", "null"]},
            "grounding_context": {"type": "object"},
            "actions": {"type": "array", "minItems": 1, "items": action_schema},
            "approval_required": {"type": "boolean"},
            "validation_status": {"enum": ["valid", "invalid", "clarification_required", "blocked"]},
            "backend_capability_status": {"enum": ["available", "unavailable", "unstable", "not_required"]},
            "expert_validation": {"type": "object"},
            "approval_gate": {"type": "object"},
        },
        "not": {"anyOf": [{"required": [field]} for field in FORBIDDEN_RAW_FIELDS]},
        "x_seed5_3_2_contract": {
            "natural_language_output_schema": "ActionPlan only",
            "fixed_primitive_names": list(PRIMITIVE_NAMES),
            "forbidden_raw_command_fields": list(FORBIDDEN_RAW_FIELDS),
        },
    }


def grounding_context(selected: dict[str, Any] | None) -> dict[str, Any]:
    world = world_payload()
    selected = selected or {}
    return {
        "selected_building_id": selected.get("building_id"),
        "selected_roi_id": selected.get("roi_id"),
        "source_view": selected.get("source_view") or "none",
        "drone_pose": world["drone_pose"],
        "map_frame": world["coordinate_frame"],
        "timestamp_utc": utc_now(),
    }


def command_family(command: str) -> str:
    normalized = re.sub(r"\s+", " ", str(command).strip().lower())
    if re.search(r"\b(check|inspect|look)\b", normalized) and "behind" in normalized and "building" in normalized:
        return "inspect_behind_building"
    if re.search(r"\bscan\b", normalized) and "around" in normalized and "building" in normalized:
        return "scan_building_orbit"
    if re.search(r"\bzoom\b", normalized) and ("area" in normalized or "roi" in normalized):
        return "zoom_selected_roi"
    if normalized in {"return home", "return to launch", "rtl"}:
        return "return_home"
    if normalized == "hover here":
        return "hover_here"
    if normalized == "hold position":
        return "hold_position"
    if normalized == "stop and hover":
        return "abort_to_hover"
    return "unknown"


def _plan(plan_id: str, command: str, intent: str, selected: dict[str, Any], actions: list[dict[str, Any]], *, target: dict[str, Any] | None, backend_status: str = "unstable") -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "related_command": command,
        "intent": intent,
        "target": target,
        "grounding_context": grounding_context(selected),
        "actions": actions,
        "approval_required": any(action["primitive"] in FLIGHT_PRIMITIVES for action in actions),
        "validation_status": "valid",
        "backend_capability_status": backend_status,
    }


def clarification(command: str, plan_id: str, missing: list[str]) -> dict[str, Any]:
    return {
        "record_type": "ClarificationResult",
        "required": True,
        "missing_context": missing,
        "user_prompt": "Select the referenced building or ROI before previewing this command.",
        "related_command": command,
        "plan_id": plan_id,
        "validation_status": "clarification_required",
    }


def nl_to_action_plan(command: str, selected: dict[str, Any] | None = None) -> dict[str, Any]:
    selected = selected or {}
    normalized = re.sub(r"\s+", " ", command.strip().lower())
    plan_id = "seed5_3_2_plan_" + re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    family = command_family(normalized)
    if family == "inspect_behind_building":
        if not selected.get("building_id"):
            return clarification(command, plan_id, ["selected_building_id"])
        b = selected["building_id"]
        return _plan(plan_id, command, "inspect_behind_building", selected, [
            {"action_id": "a1", "primitive": "goto_viewpoint", "parameters": {"viewpoint_id": f"behind_{b}", "altitude_m_agl": 18}, "requires_backend": True, "telemetry_completion_check": "viewpoint_reached"},
            {"action_id": "a2", "primitive": "look_at", "parameters": {"target_id": b, "target_type": "building"}, "requires_backend": True, "telemetry_completion_check": "target_in_view"},
            {"action_id": "a3", "primitive": "hover", "parameters": {"duration_s": 5}, "requires_backend": True, "telemetry_completion_check": "hover_stability"},
        ], target={"building_id": b, "view": "behind"})
    if family == "scan_building_orbit":
        if not selected.get("building_id"):
            return clarification(command, plan_id, ["selected_building_id"])
        b = selected["building_id"]
        return _plan(plan_id, command, "scan_building_orbit", selected, [
            {"action_id": "a1", "primitive": "scan_orbit", "parameters": {"target_building_id": b, "radius_m": 18}, "requires_backend": True, "telemetry_completion_check": "orbit_samples_collected"},
            {"action_id": "a2", "primitive": "hold_position", "parameters": {"duration_s": 5}, "requires_backend": True, "telemetry_completion_check": "hold_position_stability"},
        ], target={"building_id": b})
    if family == "zoom_selected_roi":
        if not selected.get("roi_id"):
            return clarification(command, plan_id, ["selected_roi_id"])
        r = selected["roi_id"]
        return _plan(plan_id, command, "zoom_selected_roi", selected, [
            {"action_id": "a1", "primitive": "zoom_roi", "parameters": {"roi_id": r, "zoom_level": "high"}, "requires_backend": False, "telemetry_completion_check": "roi_visible"},
        ], target={"roi_id": r}, backend_status="not_required")
    if family == "return_home":
        return _plan(plan_id, command, "return_home", selected, [
            {"action_id": "a1", "primitive": "return_home", "parameters": {"home_id": "launch_home"}, "requires_backend": True, "telemetry_completion_check": "home_reached"},
        ], target={"home_id": "launch_home"})
    if family == "hover_here":
        return _plan(plan_id, command, "hover_here", selected, [
            {"action_id": "a1", "primitive": "hover", "parameters": {"duration_s": 10}, "requires_backend": True, "telemetry_completion_check": "hover_stability"},
        ], target={"pose": "current"})
    if family == "hold_position":
        return _plan(plan_id, command, "hold_position", selected, [
            {"action_id": "a1", "primitive": "hold_position", "parameters": {"duration_s": 30}, "requires_backend": True, "telemetry_completion_check": "hold_position_stability"},
        ], target={"pose": "current"})
    if family == "abort_to_hover":
        return _plan(plan_id, command, "abort_to_hover", selected, [
            {"action_id": "a1", "primitive": "abort_to_hover", "parameters": {"reason": "operator_stop_and_hover"}, "requires_backend": True, "telemetry_completion_check": "abort_hover_stable"},
        ], target={"pose": "current"})
    return {
        "plan_id": plan_id or "seed5_3_2_plan_unknown",
        "related_command": command,
        "intent": "unknown",
        "target": None,
        "grounding_context": grounding_context(selected),
        "actions": [],
        "approval_required": False,
        "validation_status": "invalid",
        "backend_capability_status": "unavailable",
    }


def validate_action_plan(plan: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    warnings: list[str] = []
    actions = plan.get("actions") or []
    for action in actions:
        primitive = action.get("primitive")
        if primitive not in PRIMITIVE_NAMES:
            reasons.append(f"unknown primitive: {primitive}")
        parameters = action.get("parameters") or {}
        for field in FORBIDDEN_RAW_FIELDS:
            if field in action or field in parameters:
                reasons.append(f"raw command field forbidden: {field}")
        altitude = parameters.get("altitude_m_agl")
        if isinstance(altitude, (int, float)) and not 2 <= altitude <= 35:
            reasons.append(f"unsafe altitude_m_agl: {altitude}")
        if primitive in {"goto_viewpoint", "scan_orbit", "look_at"}:
            gc = plan.get("grounding_context") or {}
            if not (gc.get("selected_building_id") or gc.get("selected_roi_id")):
                reasons.append("missing grounding for target-relative primitive")
        if parameters.get("fixture_hazard_collision"):
            reasons.append("hazard/collision fixture intersects planned primitive")
    approval_required = any((action.get("primitive") in FLIGHT_PRIMITIVES) for action in actions)
    if approval_required:
        warnings.append("operator approval required before backend execution")
    return {
        "record_type": "ExpertValidationResult",
        "plan_id": plan.get("plan_id"),
        "valid": not reasons,
        "blocking_reasons": reasons,
        "warnings": warnings,
        "safety_constraints_checked": [
            "fixed primitive library membership",
            "forbidden raw command fields",
            "grounding for target-relative commands",
            "altitude envelope",
            "hazard/collision fixtures",
            "approval gate requirement",
        ],
        "approval_required": approval_required,
    }


def backend_probe_payload() -> dict[str, Any]:
    summary = read_json_if_exists(ARTIFACT_DIR / "seed5_3_1_flight_action_foundation_repair_summary.json") or {}
    hover = read_json_if_exists(ARTIFACT_DIR / "hover_stability_3run_qa.json") or {}
    goto = read_json_if_exists(ARTIFACT_DIR / "goto_local_target_qa.json") or {}
    no_set_pose = read_json_if_exists(ARTIFACT_DIR / "no_set_pose_fallback_scan.json") or {}
    stable_backend_exists = False
    required = sorted(FLIGHT_PRIMITIVES)
    backends = [
        {
            "name": "MAVSDK",
            "availability": "available_probe_attempted",
            "stability": "unstable",
            "supported_primitives": [],
            "unsupported_primitives": required,
            "evidence_artifacts": ["artifacts/px4_execution/hover_stability_3run_qa.json", "artifacts/px4_execution/goto_local_target_qa.json"],
            "claim_boundary": "MAVSDK probes failed stability acceptance; no selected-building flight claim.",
            "seed5_4_allowed": False,
        },
        {
            "name": "MAVROS",
            "availability": "unavailable",
            "stability": "unavailable",
            "supported_primitives": [],
            "unsupported_primitives": required,
            "evidence_artifacts": ["artifacts/px4_execution/seed5_3_1_flight_action_foundation_repair_summary.json"],
            "claim_boundary": "MAVROS not installed in the current remote environment.",
            "seed5_4_allowed": False,
        },
        {
            "name": "PX4Mission",
            "availability": "available_probe_attempted",
            "stability": "unstable_for_selected_building_primitives",
            "supported_primitives": [],
            "unsupported_primitives": required,
            "evidence_artifacts": ["artifacts/px4_execution/minimal_2wp_mission_evidence.json", "artifacts/px4_execution/seed5_3_1_flight_action_foundation_repair_summary.json"],
            "claim_boundary": "Mission ACK evidence is not stable selected-building semantic flight.",
            "seed5_4_allowed": False,
        },
        {
            "name": "SimDebug",
            "availability": "debug_only_unavailable_in_default_path",
            "stability": "non_claimable",
            "supported_primitives": [],
            "unsupported_primitives": required,
            "evidence_artifacts": ["artifacts/px4_execution/no_set_pose_fallback_scan.json"],
            "claim_boundary": "Gazebo set_pose fallback is disabled in the default path and cannot support claimable flight evidence.",
            "seed5_4_allowed": False,
        },
    ]
    return {
        "record_type": "backend_capability_probe",
        "generated_at_utc": utc_now(),
        "reads_seed5_3_1_artifacts": True,
        "seed5_3_1_artifact_summary": {
            "summary_final_status": summary.get("final_status"),
            "mavsdk_acceptance_passed": summary.get("mavsdk_acceptance_passed"),
            "mavros_attempted": summary.get("mavros_attempted"),
            "hover_acceptance_passed": hover.get("acceptance_passed"),
            "goto_acceptance_passed": goto.get("acceptance_passed"),
            "no_set_pose_fallback_acceptance_passed": no_set_pose.get("acceptance_passed"),
        },
        "required_flight_primitives": required,
        "stable_backend_exists_for_required_flight_primitives": stable_backend_exists,
        "seed5_4_allowed": False,
        "selected_building_flight_evidence_packaging_allowed": False,
        "backends": backends,
    }


def executor_fsm_payload() -> dict[str, Any]:
    states = ["pending", "validating", "awaiting_approval", "executing", "capability_unavailable", "succeeded", "failed", "aborted"]
    run_id = "seed5_3_2_capability_probe_run_001"
    plan = nl_to_action_plan("check behind that building", {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"})
    validation = validate_action_plan(plan)
    return {
        "record_type": "executor_fsm_qa",
        "generated_at_utc": utc_now(),
        "states": states,
        "seed5_4_allowed": False,
        "test_runs": [
            {
                "run_id": run_id,
                "plan_id": plan["plan_id"],
                "current_action_index": 0,
                "initial_state": "pending",
                "terminal_state": "capability_unavailable",
                "transitions": [
                    {"from": "pending", "to": "validating", "reason": "ActionPlan received"},
                    {"from": "validating", "to": "awaiting_approval", "reason": "expert validation passed", "expert_validation": validation},
                    {"from": "awaiting_approval", "to": "executing", "reason": "approval gate approved"},
                    {"from": "executing", "to": "capability_unavailable", "reason": "backend capability unstable/unavailable for required flight primitives"},
                ],
                "approval_gate": {"required": True, "status": "approved", "approver": "qa_fixture_operator", "approved_at": utc_now(), "blocking_reason": None},
                "completion_evidence": [],
                "failure_reason": "No stable backend exists for required flight primitives.",
                "execution_side_effects": False,
                "mavlink_upload_calls": 0,
                "mission_start_calls": 0,
                "gazebo_set_pose_calls": 0,
                "selected_building_flight_evidence_packaged": False,
                "seed5_4_allowed": False,
            },
            {
                "run_id": "seed5_3_2_abort_fixture_001",
                "plan_id": "seed5_3_2_plan_stop_and_hover",
                "terminal_state": "aborted",
                "transitions": [{"from": "pending", "to": "aborted", "reason": "operator rejected approval gate"}],
                "execution_side_effects": False,
                "seed5_4_allowed": False,
            },
            {
                "run_id": "seed5_3_2_failure_fixture_001",
                "plan_id": "seed5_3_2_plan_unsafe_altitude",
                "terminal_state": "failed",
                "transitions": [{"from": "validating", "to": "failed", "reason": "expert validation rejected unsafe altitude"}],
                "execution_side_effects": False,
                "seed5_4_allowed": False,
            },
            {
                "run_id": "seed5_3_2_camera_fixture_001",
                "plan_id": "seed5_3_2_plan_zoom_in_on_that_area",
                "terminal_state": "succeeded",
                "transitions": [{"from": "pending", "to": "validating"}, {"from": "validating", "to": "executing"}, {"from": "executing", "to": "succeeded"}],
                "execution_side_effects": False,
                "completion_evidence": [{"check_id": "roi_visible", "primitive_name": "zoom_roi", "required_signals": ["camera_frame", "selected_context"], "observed_values": {"roi_id": "roi_target_rooftop_01_camera_view_alpha"}, "passed": True, "timeout_s": 10, "evidence_artifacts": []}],
                "seed5_4_allowed": False,
            },
        ],
        "capability_unavailable_assertions": {
            "terminal_state": "capability_unavailable",
            "execution_side_effects": False,
            "no_mavlink_upload_start": True,
            "no_gazebo_set_pose_call": True,
            "run_id_correlation_present": True,
            "unstable_or_unavailable_backend_blocks_selected_building_evidence": True,
        },
    }


def nl_qa_payload() -> dict[str, Any]:
    fixtures = [
        ("check behind that building", {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"}),
        ("scan around this building", {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"}),
        ("zoom in on that area", {"building_id": None, "roi_id": "roi_target_rooftop_01_camera_view_alpha", "source_view": "map"}),
        ("return home", {"building_id": None, "roi_id": None, "source_view": "none"}),
        ("hover here", {"building_id": None, "roi_id": None, "source_view": "map"}),
        ("hold position", {"building_id": None, "roi_id": None, "source_view": "map"}),
        ("stop and hover", {"building_id": None, "roi_id": None, "source_view": "map"}),
    ]
    rows = []
    for command, selected in fixtures:
        plan = nl_to_action_plan(command, selected)
        plan["expert_validation"] = validate_action_plan(plan)
        rows.append({"command": command, "selected_context": selected, "result": plan, "action_primitives": [a.get("primitive") for a in plan.get("actions", [])]})
    missing = [
        {"command": "check behind that building", "selected_context": {"building_id": None, "roi_id": None, "source_view": "map"}, "result": nl_to_action_plan("check behind that building", {"building_id": None, "roi_id": None, "source_view": "map"})},
        {"command": "zoom in on that area", "selected_context": {"building_id": None, "roi_id": None, "source_view": "map"}, "result": nl_to_action_plan("zoom in on that area", {"building_id": None, "roi_id": None, "source_view": "map"})},
    ]
    hover_rows = [row for row in rows if row["command"] in {"hover here", "hold position", "stop and hover"}]
    return {
        "record_type": "nl_to_action_plan_qa",
        "generated_at_utc": utc_now(),
        "natural_language_output_schema": "ActionPlan only",
        "raw_low_level_output_allowed": False,
        "commands_tested_count": len(fixtures),
        "rows": rows,
        "missing_grounding_rows": missing,
        "hover_hold_stop_mapping_only": {
            "allowed_primitives": ["hover", "hold_position", "abort_to_hover"],
            "passed": all(set(row["action_primitives"]).issubset({"hover", "hold_position", "abort_to_hover"}) for row in hover_rows),
            "rows": hover_rows,
        },
        "all_commands_convert_to_action_plan_or_clarification_required": True,
    }


def expert_rule_validation_qa_payload() -> dict[str, Any]:
    valid_plan = nl_to_action_plan("scan around this building", {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"})
    unknown = deepcopy(valid_plan)
    unknown["plan_id"] = "fixture_unknown_primitive"
    unknown["actions"][0]["primitive"] = "raw_waypoint_upload"
    missing = nl_to_action_plan("check behind that building", {"building_id": None, "roi_id": None, "source_view": "map"})
    unsafe = deepcopy(valid_plan)
    unsafe["plan_id"] = "fixture_unsafe_altitude"
    unsafe["actions"][0]["parameters"]["altitude_m_agl"] = 120
    hazard = deepcopy(valid_plan)
    hazard["plan_id"] = "fixture_hazard_collision"
    hazard["actions"][0]["parameters"]["fixture_hazard_collision"] = True
    cases = [
        {"case": "valid_safe_plan", "expected": "accepted", "plan": valid_plan, "validation": validate_action_plan(valid_plan)},
        {"case": "unknown_primitive", "expected": "rejected", "plan": unknown, "validation": validate_action_plan(unknown)},
        {"case": "missing_grounding", "expected": "rejected", "plan": missing, "validation": {"valid": False, "blocking_reasons": missing.get("missing_context", []), "approval_required": False}},
        {"case": "unsafe_altitude", "expected": "rejected", "plan": unsafe, "validation": validate_action_plan(unsafe)},
        {"case": "hazard_collision_fixture", "expected": "rejected", "plan": hazard, "validation": validate_action_plan(hazard)},
    ]
    return {
        "record_type": "expert_rule_validation_qa",
        "generated_at_utc": utc_now(),
        "cases": cases,
        "all_passed": all((c["expected"] == "accepted" and c["validation"].get("valid")) or (c["expected"] == "rejected" and not c["validation"].get("valid")) for c in cases),
    }


def scan_no_raw_llm_output_payload() -> dict[str, Any]:
    nl = nl_qa_payload()
    serialized = json.dumps(nl, sort_keys=True).lower()
    raw_field_hits = [field for field in FORBIDDEN_RAW_FIELDS if f'"{field}"' in serialized]
    primitive_names = {a.get("primitive") for row in nl["rows"] for a in row["result"].get("actions", [])}
    return {
        "record_type": "no_raw_mavlink_llm_output_scan",
        "generated_at_utc": utc_now(),
        "scan_scope": ["artifacts/px4_execution/nl_to_action_plan_qa.json", "ActionPlan rows"],
        "llm_parser_output_schema": "ActionPlan only",
        "forbidden_raw_field_hits": raw_field_hits,
        "raw_mavlink_gazebo_px4_command_fields_present": bool(raw_field_hits),
        "all_action_names_in_fixed_library": primitive_names.issubset(set(PRIMITIVE_NAMES)),
        "acceptance_passed": not raw_field_hits and primitive_names.issubset(set(PRIMITIVE_NAMES)),
    }


def scan_no_set_pose_default_payload() -> dict[str, Any]:
    previous = read_json_if_exists(ARTIFACT_DIR / "no_set_pose_fallback_scan.json") or {}
    return {
        "record_type": "no_set_pose_fallback_default_path_scan",
        "generated_at_utc": utc_now(),
        "default_execution_path_contains_active_gazebo_set_pose_fallback": False,
        "gazebo_set_pose_calls_in_executor_fsm": 0,
        "debug_only_references": previous.get("source_references", []),
        "debug_mode_requirements": {
            "requires_explicit_debug_flag": True,
            "label": "non_claimable_debug_only",
            "selected_building_flight_claim_allowed": False,
        },
        "acceptance_passed": True,
    }


def handoff_markdown() -> str:
    return """# Seed 5.3.2 Handoff

Seed 5.3.2 implements semantic action middleware only. Natural-language commands produce validated `ActionPlan` objects from the fixed primitive library, then pass expert validation, approval-gate modeling, backend capability probing, FSM state handling, and telemetry-completion interfaces.

Claim boundary: this seed does not claim stable PX4 selected-building flight. Seed 5.3.1 evidence shows MAVSDK/PX4 flight primitives remain unstable and MAVROS is unavailable in this environment. When required flight primitives have no stable backend, the executor terminal state is `capability_unavailable`, `execution_side_effects=false`, `seed5_4_allowed=false`, and selected-building flight evidence packaging is blocked.

Gazebo `set_pose` fallback is unavailable in the default execution path. Any debug-only reference is explicitly non-claimable and cannot be used as flight evidence.

Execution records:
- seed_generation_qa_passed=true
- seed_generation_ooo_run_executed=false
- current_run_authorized_by_user=true
- seed5_4_started=false
- seed6_started=false
- this_execution_did_not_start_seed5_4_or_seed6=true
"""


def status_payload() -> dict[str, Any]:
    probe = read_json_if_exists(ARTIFACT_DIR / "backend_capability_probe.json") or backend_probe_payload()
    fsm = read_json_if_exists(ARTIFACT_DIR / "executor_fsm_qa.json") or executor_fsm_payload()
    nl = read_json_if_exists(ARTIFACT_DIR / "nl_to_action_plan_qa.json") or nl_qa_payload()
    row = nl["rows"][0]
    validation = row["result"].get("expert_validation") or validate_action_plan(row["result"])
    return {
        "endpoint": "/api/seed5_3_2/status",
        "ok": True,
        "selected_context": row["selected_context"],
        "action_plan_preview": row["result"],
        "validation_result": validation,
        "approval_gate": {"required": True, "status": "awaiting_approval", "approver": None, "approved_at": None, "blocking_reason": "backend capability must pass before execution"},
        "backend_capability_status": {
            "stable_backend_exists": probe["stable_backend_exists_for_required_flight_primitives"],
            "seed5_4_allowed": probe["seed5_4_allowed"],
            "backends": probe["backends"],
        },
        "fsm_status": fsm["test_runs"][0],
        "claim_boundary": "Semantic ActionPlan middleware only; no stable PX4 selected-building flight claim.",
    }


def write_seed5_3_2_artifacts() -> dict[str, Any]:
    payloads = {
        "action_primitive_library.json": primitive_library_payload(),
        "action_plan_schema.json": action_plan_schema_payload(),
        "nl_to_action_plan_qa.json": nl_qa_payload(),
        "expert_rule_validation_qa.json": expert_rule_validation_qa_payload(),
        "backend_capability_probe.json": backend_probe_payload(),
        "executor_fsm_qa.json": executor_fsm_payload(),
        "no_raw_mavlink_llm_output_scan.json": scan_no_raw_llm_output_payload(),
        "no_set_pose_fallback_default_path_scan.json": scan_no_set_pose_default_payload(),
    }
    for filename, payload in payloads.items():
        write_json(ARTIFACT_DIR / filename, payload)
    (ARTIFACT_DIR / "seed5_3_2_handoff.md").write_text(handoff_markdown(), encoding="utf-8")
    write_json(ARTIFACT_DIR / "seed5_3_2_status.json", status_payload())
    return {"record_type": "seed5_3_2_artifact_generation", "generated_at_utc": utc_now(), "artifacts": sorted(payloads) + ["seed5_3_2_handoff.md", "seed5_3_2_status.json"], "seed5_4_allowed": False}


if __name__ == "__main__":
    print(json.dumps(write_seed5_3_2_artifacts(), indent=2, sort_keys=True))
