"""Dry-run PX4/Gazebo/MAVLink integration bridge surfaces.

Milestone 5 intentionally stops at deterministic mission-plan drafting and
readiness gating. This module never uploads a mission, sends a MAVLink message,
arms a vehicle, changes mode, or streams setpoints.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from sar_copilot.mission_interface_verifier import (
    DEFAULT_MAVLINK_TCP_ENDPOINT,
    verify_mavlink_mission_interface,
)
from sar_copilot.mission_preview import (
    DEFAULT_APPROVAL_LOG_PATH,
    NO_EXECUTION_STATEMENT,
    build_approval_gate,
    build_mission_preview,
    evaluate_preview_safety,
    write_artifact_log_record,
)
from sar_copilot.observation_parser import parse_command, supported_commands
from sar_copilot.remote_env import EXPECTED_REMOTE_HOST
from sar_copilot.simulation_stack_verifier import verify_simulation_stack_readiness


INTEGRATION_STATUS_VALUES = (
    "ready_for_dry_run_bridge",
    "dry_run_plan_ready",
    "blocked_integration_unavailable",
    "blocked_parse_error",
    "blocked_unsafe",
    "deferred_real_execution",
)
RECORD_TYPE_VALUES = (
    "approved_preview",
    "integration_plan",
    "blocked_integration_unavailable",
    "blocked_parse_error",
    "blocked_unsafe",
    "executed_vehicle_command",
)
PROHIBITED_RECORD_TYPE = "executed_vehicle_command"
DEFAULT_INTEGRATION_LOG_PATH = Path("artifacts/mavlink_integration_attempts.jsonl")
DEFAULT_ACCEPTANCE_RADIUS_M = 3.0
DRY_RUN_FRAME = {
    "frame_id": "seed2_local_xy_alt",
    "mav_frame": "MAV_FRAME_LOCAL_NED_DRY_RUN",
    "coordinate_source": "Seed 2 deterministic disaster world local x/y coordinates",
    "altitude_reference": "relative_altitude_m",
}


def integration_no_command_markers() -> dict[str, bool]:
    """Return the required no-command response markers."""

    return {
        "execution_enabled": False,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
    }


def load_or_rebuild_approved_preview_input(
    command_text: str,
    *,
    operator_id: str,
    approval_log_path: str | Path = DEFAULT_APPROVAL_LOG_PATH,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Load an approved-preview record or rebuild equivalent preview context."""

    parse_result = parse_command(command_text)
    if not parse_result.ok:
        return {
            "ok": False,
            "parse_result": parse_result.to_payload(),
            "observation_contract": None,
            "mission_preview": None,
            "safety_report": None,
            "approval_gate": build_approval_gate(None, None, parse_error=parse_result.error),
            "approval_record_context": None,
            "integration_status": "blocked_parse_error",
            "record_type": "blocked_parse_error",
        }

    mission_preview = build_mission_preview(parse_result.observation_contract)
    safety_report = evaluate_preview_safety(mission_preview)
    approval_gate = build_approval_gate(mission_preview, safety_report)
    if not approval_gate["can_approve"]:
        return {
            "ok": False,
            "parse_result": parse_result.to_payload(),
            "observation_contract": parse_result.observation_contract,
            "mission_preview": mission_preview,
            "safety_report": safety_report,
            "approval_gate": approval_gate,
            "approval_record_context": None,
            "integration_status": "blocked_unsafe",
            "record_type": "blocked_unsafe",
        }

    approved_record = _latest_approved_preview_record(
        command_text=mission_preview["command_text"],
        preview_id=mission_preview["preview_id"],
        approval_log_path=approval_log_path,
    )
    context_source = "approved_preview_jsonl" if approved_record else "regenerated_safe_preview"
    approval_context = {
        "approval_context_source": context_source,
        "approval_authorizes": "dry_run_mission_plan_draft_only",
        "approval_record": approved_record,
        "operator_id": operator_id,
        "preview_id": mission_preview["preview_id"],
        "contract_id": mission_preview["contract_id"],
        "timestamp": timestamp or _utc_now(),
        **integration_no_command_markers(),
        "execution_disabled": True,
    }
    return {
        "ok": True,
        "parse_result": parse_result.to_payload(),
        "observation_contract": parse_result.observation_contract,
        "mission_preview": mission_preview,
        "safety_report": safety_report,
        "approval_gate": approval_gate,
        "approval_record_context": approval_context,
        "integration_status": "ready_for_dry_run_bridge",
        "record_type": "integration_plan",
    }


def build_mavlink_mission_plan(
    approved_preview_input: dict[str, Any],
    *,
    acceptance_radius_m: float = DEFAULT_ACCEPTANCE_RADIUS_M,
) -> dict[str, Any]:
    """Convert a safe preview into a deterministic MAVLink-like draft."""

    mission_preview = approved_preview_input["mission_preview"]
    observation_contract = approved_preview_input["observation_contract"]
    mission_items = [
        _mission_item_from_waypoint(index, waypoint, acceptance_radius_m)
        for index, waypoint in enumerate(mission_preview["waypoints"])
    ]
    return {
        "plan_id": f"mavlink-plan-{mission_preview['preview_id'].removeprefix('preview-')}",
        "source_preview_id": mission_preview["preview_id"],
        "contract_id": mission_preview["contract_id"],
        "task_instance_id": mission_preview["task_instance_id"],
        "command_text": mission_preview["command_text"],
        "task_type": mission_preview["task_type"],
        "frame": deepcopy(DRY_RUN_FRAME),
        "mission_item_count": len(mission_items),
        "mission_items": mission_items,
        "acceptance_radius_m": acceptance_radius_m,
        "dry_run": True,
        "no_send": True,
        "no_upload": True,
        "no_vehicle_command": True,
        "vehicle_command_emitted": False,
        "execution_enabled": False,
        "deferred_real_execution": True,
        "observation_contract_schema_version": observation_contract["schema_version"],
    }


def check_integration_readiness(
    *,
    simulation_report: Any | None = None,
    mavlink_report: Any | None = None,
    endpoint: str = DEFAULT_MAVLINK_TCP_ENDPOINT,
    host: str = EXPECTED_REMOTE_HOST,
    timeout_seconds: float = 1.0,
) -> dict[str, Any]:
    """Combine PX4, Gazebo, and MAVLink readiness into one report."""

    try:
        sim_report = simulation_report or verify_simulation_stack_readiness(
            host=host,
            timeout_seconds=max(1, int(timeout_seconds)),
        )
        sim_dict = _to_dict(sim_report)
    except Exception as exc:  # pragma: no cover - defensive around host tooling
        sim_dict = _failed_simulation_report(host, exc)

    try:
        mav_report = mavlink_report or verify_mavlink_mission_interface(
            endpoint,
            timeout_seconds=timeout_seconds,
        )
        mav_dict = _to_dict(mav_report)
    except Exception as exc:  # pragma: no cover - defensive around endpoint parsing
        mav_dict = _failed_mavlink_report(endpoint, exc)

    px4 = _subsystem_report("px4", sim_dict, ("px4_sitl_executable", "px4_sitl_startup"))
    gazebo = _subsystem_report("gazebo", sim_dict, ("gazebo_executable", "gazebo_startup"))
    mavlink = {
        "name": "mavlink",
        "endpoint": mav_dict.get("endpoint", endpoint),
        "connected": bool(mav_dict.get("connected")),
        "heartbeat_observed": bool(mav_dict.get("heartbeat_observed")),
        "protocol_version": mav_dict.get("protocol_version"),
        "passed": bool(mav_dict.get("passed")),
        "reason": str(mav_dict.get("reason", "MAVLink readiness unavailable")),
    }

    failed_probe_names = []
    failed_probe_names.extend(px4["failed_probe_names"])
    failed_probe_names.extend(gazebo["failed_probe_names"])
    if not mavlink["passed"]:
        failed_probe_names.append("mavlink_heartbeat")

    reasons = []
    reasons.extend(px4["reasons"])
    reasons.extend(gazebo["reasons"])
    if not mavlink["passed"]:
        reasons.append(mavlink["reason"])

    overall_ready = bool(px4["passed"] and gazebo["passed"] and mavlink["passed"])
    return {
        "endpoint": mavlink["endpoint"],
        "host": host,
        "px4": px4,
        "gazebo": gazebo,
        "mavlink": mavlink,
        "overall_ready": overall_ready,
        "failed_probe_names": failed_probe_names,
        "reasons": reasons,
        "integration_status": (
            "ready_for_dry_run_bridge"
            if overall_ready
            else "blocked_integration_unavailable"
        ),
        **integration_no_command_markers(),
    }


def build_integration_gate(
    *,
    approved_preview_input: dict[str, Any],
    readiness_report: dict[str, Any],
) -> dict[str, Any]:
    """Return the dry-run integration gate state."""

    if approved_preview_input["integration_status"] == "blocked_parse_error":
        status = "blocked_parse_error"
        allowed = False
        reasons = ["Parsing failed; no integration plan can be drafted."]
    elif approved_preview_input["integration_status"] == "blocked_unsafe":
        status = "blocked_unsafe"
        allowed = False
        reasons = ["Safety failed; dry-run integration plan is blocked."]
    elif not readiness_report["overall_ready"]:
        status = "blocked_integration_unavailable"
        allowed = False
        reasons = list(readiness_report["reasons"])
    else:
        status = "dry_run_plan_ready"
        allowed = True
        reasons = ["Readiness passed; dry-run MAVLink mission-plan draft is available."]

    return {
        "integration_status": status,
        "dry_run_plan_export_allowed": allowed,
        "real_execution_status": "deferred_real_execution",
        "failed_probe_names": list(readiness_report.get("failed_probe_names", [])),
        "reasons": reasons,
        "dry_run": True,
        **integration_no_command_markers(),
    }


def build_integration_attempt_record(
    *,
    record_type: str,
    command_text: str,
    operator_id: str,
    readiness_report: dict[str, Any] | None,
    integration_gate: dict[str, Any] | None,
    mission_preview: dict[str, Any] | None = None,
    safety_report: dict[str, Any] | None = None,
    mavlink_mission_plan: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Build an integration JSONL record without ever using the prohibited type."""

    if record_type == PROHIBITED_RECORD_TYPE:
        raise ValueError("Milestone 5 must never write executed_vehicle_command records")
    if record_type not in RECORD_TYPE_VALUES:
        raise ValueError(f"unsupported integration record_type: {record_type}")

    preview = mission_preview or {}
    gate = integration_gate or {}
    return {
        "record_type": record_type,
        "command_text": command_text,
        "operator_id": operator_id,
        "timestamp": timestamp or _utc_now(),
        "preview_id": preview.get("preview_id"),
        "contract_id": preview.get("contract_id"),
        "safety_status": (safety_report or {}).get("safety_status", "not_run"),
        "integration_status": gate.get("integration_status", record_type),
        "readiness_overall_ready": (
            None if readiness_report is None else readiness_report.get("overall_ready")
        ),
        "failed_probe_names": (
            [] if readiness_report is None else list(readiness_report.get("failed_probe_names", []))
        ),
        "reasons": gate.get("reasons", []),
        "mavlink_mission_plan": deepcopy(mavlink_mission_plan),
        "execution_status": gate.get("integration_status", record_type),
        "dry_run": True,
        "no_send": True,
        "no_upload": True,
        "execution_disabled": True,
        "no_execution_statement": NO_EXECUTION_STATEMENT,
        **integration_no_command_markers(),
    }


def write_integration_attempt_record(
    artifact_log_record: dict[str, Any],
    *,
    log_path: str | Path = DEFAULT_INTEGRATION_LOG_PATH,
) -> Path:
    """Append an integration record unless it is the prohibited execution type."""

    if artifact_log_record.get("record_type") == PROHIBITED_RECORD_TYPE:
        raise ValueError("refusing to write executed_vehicle_command")
    return write_artifact_log_record(artifact_log_record, log_path=log_path)


def environment_limitations(readiness_report: dict[str, Any]) -> list[str]:
    """Return human-readable unavailable-stack limitations."""

    if readiness_report["overall_ready"]:
        return []
    return [
        f"{name}: {reason}"
        for name, reason in zip(
            readiness_report["failed_probe_names"],
            readiness_report["reasons"],
        )
    ]


def supported_integration_commands() -> list[str]:
    """Return exactly the Seed 4 commands supported by the dry-run bridge."""

    return supported_commands()


def _mission_item_from_waypoint(
    seq: int,
    waypoint: dict[str, Any],
    acceptance_radius_m: float,
) -> dict[str, Any]:
    action = waypoint.get("action", "preview_waypoint")
    return {
        "seq": seq,
        "mission_item_id": f"mission_item_{seq:02d}_{waypoint['id']}",
        "source_waypoint_id": waypoint["id"],
        "command": (
            "MAV_CMD_NAV_RETURN_TO_LAUNCH_DRY_RUN"
            if action == "rtl_preview_only"
            else "MAV_CMD_NAV_WAYPOINT_DRY_RUN"
        ),
        "frame": DRY_RUN_FRAME["mav_frame"],
        "local_frame": {
            "x_m": float(waypoint["x"]),
            "y_m": float(waypoint["y"]),
            "altitude_m": float(waypoint["altitude_m"]),
        },
        "altitude_m": float(waypoint["altitude_m"]),
        "acceptance_radius_m": acceptance_radius_m,
        "action_label": action,
        "target_entity_id": waypoint.get("target_entity_id"),
        "roi_id": waypoint.get("roi_id"),
        "dry_run": True,
        "no_send": True,
    }


def _latest_approved_preview_record(
    *,
    command_text: str,
    preview_id: str,
    approval_log_path: str | Path,
) -> dict[str, Any] | None:
    path = Path(approval_log_path)
    if not path.is_file():
        return None

    latest = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (
            record.get("record_type") == "approved_preview"
            and record.get("command_text") == command_text
            and record.get("preview_id") == preview_id
            and not record.get("vehicle_command_emitted", True)
        ):
            latest = record
    return deepcopy(latest)


def _subsystem_report(
    subsystem: str,
    simulation_report: dict[str, Any],
    probe_names: tuple[str, ...],
) -> dict[str, Any]:
    probes = [
        dict(probe)
        for probe in simulation_report.get("probes", [])
        if probe.get("name") in probe_names
    ]
    failed = [probe for probe in probes if not probe.get("passed")]
    return {
        "name": subsystem,
        "passed": bool(probes) and not failed,
        "failed_probe_names": [str(probe.get("name")) for probe in failed],
        "reasons": [str(probe.get("reason")) for probe in failed],
        "probes": probes,
    }


def _to_dict(report: Any) -> dict[str, Any]:
    if hasattr(report, "to_dict"):
        return dict(report.to_dict())
    return dict(report)


def _failed_simulation_report(host: str, exc: Exception) -> dict[str, Any]:
    reason = f"simulation stack readiness probe failed safely: {exc}"
    return {
        "host": host,
        "passed": False,
        "failed_probe_names": ["px4_sitl_executable", "gazebo_executable"],
        "probes": [
            {
                "name": "px4_sitl_executable",
                "category": "installation",
                "passed": False,
                "reason": reason,
            },
            {
                "name": "gazebo_executable",
                "category": "installation",
                "passed": False,
                "reason": reason,
            },
        ],
    }


def _failed_mavlink_report(endpoint: str, exc: Exception) -> dict[str, Any]:
    return {
        "endpoint": endpoint,
        "connected": False,
        "heartbeat_observed": False,
        "protocol_version": None,
        "passed": False,
        "reason": f"MAVLink readiness probe failed safely: {exc}",
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
