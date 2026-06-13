"""Standard-library web/backend skeleton for the SAR copilot console."""

from __future__ import annotations

from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import subprocess
import time
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from sar_copilot.codex_oauth_parser import parse_operator_command, parse_query_context
from sar_copilot.disaster_world import world_payload, world_summary
from sar_copilot.mavlink_integration import (
    build_integration_attempt_record,
    build_integration_gate,
    build_mavlink_mission_plan,
    check_integration_readiness,
    environment_limitations,
    integration_no_command_markers,
    load_or_rebuild_approved_preview_input,
)
from sar_copilot.mission_preview import (
    approve_preview,
    build_approval_gate,
    build_artifact_log_record,
    build_mission_preview,
    evaluate_preview_safety,
)
from sar_copilot.observation_parser import parse_command
from sar_copilot.seed5_3_flow import (
    ARTIFACT_DIR as SEED5_3_ARTIFACT_DIR,
    approve_for_execution,
    build_seed5_3_preview,
    execution_status_payload as seed5_3_execution_status_payload_data,
    launch_seed5_3_execution_job,
)
from sar_copilot.seed5_3_2_action_primitives import status_payload as seed5_3_2_status_payload_data
from sar_copilot.seed5_4_flow import (
    approve_and_launch as seed5_4_approve_and_launch,
    build_seed5_4_preview,
    execution_status_payload as seed5_4_execution_status_payload_data,
    write_seed5_4_parse_cache,
)
from evaluation.paper_evidence import build_evaluation_summary

MILESTONE_ID = "milestone_5_px4_gazebo_mavlink_bridge"
REMOTE_HOST = "AILAB-jimin"
REMOTE_PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
DEFAULT_SERVICE_STATUS = "seed5_4_mavros2_offboard_demo_ready"
SERVICE_STATUS = DEFAULT_SERVICE_STATUS

LIVE_ARTIFACT_DIR = REMOTE_PROJECT_ROOT / "artifacts/px4_execution"
LIVE_CAMERA_FRAME_PATH = LIVE_ARTIFACT_DIR / "seed5_1_live_camera_latest.png"
LIVE_CAMERA_JPEG_FRAME_PATH = LIVE_ARTIFACT_DIR / "seed5_1_live_camera_latest.jpg"
LIVE_CAMERA_STATUS_PATH = LIVE_ARTIFACT_DIR / "seed5_1_live_camera_status.json"
LIVE_TELEMETRY_PATH = LIVE_ARTIFACT_DIR / "seed5_1_live_position_latest.json"
LIVE_TRACE_SUMMARY_PATH = LIVE_ARTIFACT_DIR / "seed5_1_live_position_trace_summary.json"
LIVE_CAMERA_MAX_AGE_SECONDS = 2.0
LIVE_TELEMETRY_MAX_AGE_SECONDS = 1.0
LIVE_BRIDGE_PROCESS_PATTERN = "[p]ython3 scripts/seed5_1_live_bridge.py"
LIVE_TELEMETRY_BRIDGE_PROCESS_PATTERN = "[p]ython3 scripts/seed5_4_mavros_pose_live_bridge.py"

DEFERRED_CAPABILITIES: tuple[str, ...] = ()

AVAILABLE_CAPABILITY_DETAILS = (
    {
        "id": "gazebo_disaster_world",
        "label": "Gazebo disaster world",
        "available": True,
        "status": "live_world_loaded",
        "reason": "urban_collapse_v1 is served to the UI and loaded by the PX4/Gazebo demo stack.",
    },
    {
        "id": "live_gazebo_camera",
        "label": "Live Gazebo camera stream",
        "available": True,
        "status": "live_stream_available",
        "reason": "The UI camera panel reads the MJPEG camera stream endpoint backed by a persistent Gazebo transport subscriber.",
    },
    {
        "id": "live_mavlink_position",
        "label": "Live MAVLink position stream",
        "available": True,
        "status": "live_stream_available",
        "reason": "The UI map marker reads MAVLink LOCAL_POSITION_NED converted into world coordinates.",
    },
    {
        "id": "parser",
        "label": "Codex OAuth natural-language parser",
        "available": True,
        "status": "available",
        "reason": "Supported commands parse into structured commands and Observation Contracts.",
    },
    {
        "id": "mission_preview",
        "label": "Mission preview generation",
        "available": True,
        "status": "approval_gated_preview",
        "reason": "ActionPlan preview and safety outputs are generated before any MAVROS2 OFFBOARD call.",
    },
    {
        "id": "approval_gate",
        "label": "Operator approval gate",
        "available": True,
        "status": "launches_execution_job",
        "reason": "Approval creates a run_id-correlated MAVROS2 OFFBOARD execution job; arm/OFFBOARD remain blocked before approval.",
    },
    {
        "id": "px4_gazebo_mavlink_execution",
        "label": "PX4/Gazebo/MAVLink execution job",
        "available": True,
        "status": "available_execution_job",
        "reason": "Approved Seed 5.4 commands can launch run_id-correlated MAVROS2 OFFBOARD selected-building local movement.",
    },
    {
        "id": "run_id_artifact_logging",
        "label": "Run-id artifact logging",
        "available": True,
        "status": "available",
        "reason": "Parser, preview, approval, job, execution, camera, and position evidence are linked by run_id.",
    },
    {
        "id": "ui_evidence_flow",
        "label": "Browser-verified UI evidence flow",
        "available": True,
        "status": "available",
        "reason": "The demo can be verified by browser automation from building selection through execution status.",
    },
)

DEFERRED_CAPABILITY_DETAILS: tuple[dict[str, object], ...] = ()

IMPLEMENTED_CAPABILITIES = (
    "standard-library JSON health/state/capabilities responses",
    "static operator-console file response handling",
    "Gazebo urban_collapse_v1 world metadata and map entity payload",
    "live Gazebo camera frame endpoint for the UI camera panel",
    "live MAVLink position endpoint for the UI map marker",
    "Codex OAuth natural-language parser for supported commands",
    "Observation Contract and mission preview generation before approval",
    "operator approval gate with zero arm/OFFBOARD before approval",
    "run_id-correlated MAVROS2 OFFBOARD execution jobs after approval",
    "run_id-correlated camera, position, approval, and execution artifact logging",
)

DEFAULT_UI_PANELS = (
    {
        "id": "command_input",
        "label": "Natural-language command input",
        "status": "available",
        "enabled": True,
        "note": "Accepts supported commands for parser, preview, approval, and run_id execution jobs.",
    },
    {
        "id": "observation_contract",
        "label": "Observation Contract parser output",
        "status": "available",
        "enabled": True,
        "note": "Displays structured command and Observation Contract output for the selected UI context.",
    },
    {
        "id": "camera_3d",
        "label": "Live drone camera view",
        "status": "live_gazebo_camera",
        "enabled": True,
        "note": "Displays the Gazebo drone camera frame delivered by the live bridge.",
    },
    {
        "id": "map_2d",
        "label": "2D incident map",
        "status": "live_mavlink_position",
        "enabled": True,
        "note": "Renders roads, buildings, hazards, targets, and the live MAVLink-derived drone marker.",
    },
    {
        "id": "selection_context",
        "label": "Selected building / ROI context",
        "status": "available",
        "enabled": True,
        "note": "Selected map entities ground that building / that area references before parsing.",
    },
    {
        "id": "mission_preview",
        "label": "Mission preview and safety",
        "status": "approval_gated",
        "enabled": True,
        "note": "Shows computed waypoint/viewpoint and safety output before approval.",
    },
    {
        "id": "approval_control",
        "label": "Approval and execution job control",
        "status": "launches_execution_job",
        "enabled": True,
        "note": "Approve starts a run_id-correlated execution job and exposes running/succeeded/failed status.",
    },
    {
        "id": "execution_evidence",
        "label": "PX4 execution evidence",
        "status": "available",
        "enabled": True,
        "note": "Displays arm state, OFFBOARD state, target distance, land/RTL, camera, and position artifact paths.",
    },
)


@dataclass(frozen=True)
class JsonResponse:
    """Machine-readable JSON response without a web framework dependency."""

    status_code: int
    payload: dict[str, Any]

    @property
    def headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json; charset=utf-8"}

    @property
    def body(self) -> bytes:
        return json.dumps(self.payload, sort_keys=True).encode("utf-8")


@dataclass(frozen=True)
class StaticFileResponse:
    """Static file response metadata and bytes for the browser shell."""

    status_code: int
    path: Path | None
    content_type: str
    body: bytes

    @property
    def headers(self) -> dict[str, str]:
        return {"Content-Type": self.content_type}


def project_root() -> Path:
    """Return the brownfield project root containing the sar_copilot package."""

    return Path(__file__).resolve().parents[1]



def _utc_file_age_seconds(path: Path) -> float | None:
    if not path.exists():
        return None
    try:
        from time import time
        return max(0.0, round(time() - path.stat().st_mtime, 3))
    except OSError:
        return None


def _process_status(pattern: str) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            ["pgrep", "-f", pattern],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except Exception as exc:
        return {
            "running": False,
            "pid_count": 0,
            "pids": [],
            "pattern": pattern,
            "error": str(exc),
        }
    pids = [int(line) for line in completed.stdout.splitlines() if line.strip().isdigit()]
    return {
        "running": bool(pids),
        "pid_count": len(pids),
        "pids": pids,
        "pattern": pattern,
    }


def _live_bridge_process_status() -> dict[str, Any]:
    camera_bridge = _process_status(LIVE_BRIDGE_PROCESS_PATTERN)
    telemetry_bridge = _process_status(LIVE_TELEMETRY_BRIDGE_PROCESS_PATTERN)
    return {
        "running": bool(camera_bridge.get("running") and telemetry_bridge.get("running")),
        "camera_bridge_process": camera_bridge,
        "telemetry_bridge_process": telemetry_bridge,
        "pattern": f"{LIVE_BRIDGE_PROCESS_PATTERN}; {LIVE_TELEMETRY_BRIDGE_PROCESS_PATTERN}",
    }


def _read_live_json(path: Path, *, stream_kind: str) -> dict[str, Any]:
    if not path.exists():
        return {
            "status": "unavailable",
            "stream_kind": stream_kind,
            "fake_data_used": False,
            "path": str(path.relative_to(REMOTE_PROJECT_ROOT)),
            "last_update_age_seconds": None,
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "status": "unavailable",
            "stream_kind": stream_kind,
            "fake_data_used": False,
            "path": str(path.relative_to(REMOTE_PROJECT_ROOT)),
            "last_update_age_seconds": _utc_file_age_seconds(path),
            "error": str(exc),
        }
    payload.setdefault("status", "live")
    payload.setdefault("stream_kind", stream_kind)
    payload.setdefault("fake_data_used", False)
    payload["last_update_age_seconds"] = _utc_file_age_seconds(path)
    return payload


def _freshness_status(
    payload: dict[str, Any],
    *,
    max_age_seconds: float,
    bridge_process: dict[str, Any],
) -> dict[str, Any]:
    result = dict(payload)
    age = result.get("last_update_age_seconds")
    original_status = result.get("status")
    fresh = bool(original_status == "live" and isinstance(age, (int, float)) and age <= max_age_seconds and bridge_process.get("running"))
    reason = None
    if not bridge_process.get("running"):
        result["status"] = "unavailable"
        reason = "live_bridge_process_not_running"
    elif original_status != "live":
        result["status"] = original_status or "unavailable"
        reason = "source_reported_not_live"
    elif not isinstance(age, (int, float)):
        result["status"] = "unavailable"
        reason = "missing_update_age"
    elif age > max_age_seconds:
        result["status"] = "stale"
        reason = "age_exceeds_threshold"
    else:
        result["status"] = "live"
    result["freshness"] = {
        "fresh": fresh,
        "age_seconds": age,
        "max_age_seconds": max_age_seconds,
        "bridge_process_running": bool(bridge_process.get("running")),
        "reason": reason,
    }
    result["live"] = fresh
    return result


def _live_status_components() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    bridge = _live_bridge_process_status()
    camera_bridge = bridge.get("camera_bridge_process", bridge)
    telemetry_bridge = bridge.get("telemetry_bridge_process", bridge)
    camera = _freshness_status(
        _read_live_json(LIVE_CAMERA_STATUS_PATH, stream_kind="gazebo_camera"),
        max_age_seconds=LIVE_CAMERA_MAX_AGE_SECONDS,
        bridge_process=camera_bridge,
    )
    telemetry = _freshness_status(
        _read_live_json(LIVE_TELEMETRY_PATH, stream_kind="mavlink_local_position_ned"),
        max_age_seconds=LIVE_TELEMETRY_MAX_AGE_SECONDS,
        bridge_process=telemetry_bridge,
    )
    return bridge, camera, telemetry


def live_camera_status_payload() -> dict[str, Any]:
    payload = base_payload()
    bridge, camera, _telemetry = _live_status_components()
    payload.update({
        "endpoint": "/api/live/camera/status",
        "ok": camera.get("status") == "live",
        "camera": camera,
        "live_bridge_process": bridge,
        "freshness_threshold_seconds": LIVE_CAMERA_MAX_AGE_SECONDS,
        "frame_endpoint": "/api/live/camera/frame",
        "stream_endpoint": "/api/live/camera/stream.mjpg",
        "synthetic_image_bytes_present": False,
    })
    return payload


def live_telemetry_payload() -> dict[str, Any]:
    payload = base_payload()
    bridge, _camera, telemetry = _live_status_components()
    trace_summary = _read_live_json(LIVE_TRACE_SUMMARY_PATH, stream_kind="mavlink_trace_summary")
    payload.update({
        "endpoint": "/api/live/telemetry",
        "ok": telemetry.get("status") == "live",
        "telemetry": telemetry,
        "trace_summary": trace_summary,
        "live_bridge_process": bridge,
        "freshness_threshold_seconds": LIVE_TELEMETRY_MAX_AGE_SECONDS,
        "static_world_pose_used_as_live": False,
    })
    return payload


def live_status_payload() -> dict[str, Any]:
    payload = base_payload()
    bridge, camera, telemetry = _live_status_components()
    ok = camera.get("status") == "live" and telemetry.get("status") == "live"
    payload.update({
        "endpoint": "/api/live/status",
        "ok": ok,
        "camera": camera,
        "telemetry": telemetry,
        "live_bridge_process": bridge,
        "freshness_thresholds_seconds": {
            "camera": LIVE_CAMERA_MAX_AGE_SECONDS,
            "telemetry": LIVE_TELEMETRY_MAX_AGE_SECONDS,
        },
        "live_stream_scope": "camera_and_telemetry_only",
        "approval_execution_policy": {
            "preview_required": True,
            "operator_approval_required_before_offboard_execution": True,
            "execution_status_endpoint": "/api/seed5_4/execution/status?run_id=<run_id>",
            "live_status_endpoint_controls_vehicle": False,
        },
    })
    return payload


def live_camera_frame_response() -> StaticFileResponse:
    bridge, camera, _telemetry = _live_status_components()
    if camera.get("status") == "live":
        frame_path = LIVE_CAMERA_JPEG_FRAME_PATH if LIVE_CAMERA_JPEG_FRAME_PATH.exists() else LIVE_CAMERA_FRAME_PATH
        if frame_path.exists() and frame_path.stat().st_size > 0:
            body = frame_path.read_bytes()
            if body:
                content_type = "image/jpeg" if frame_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
                return StaticFileResponse(
                    status_code=200,
                    path=frame_path,
                    content_type=content_type,
                    body=body,
                )
    body = json.dumps({
        "status": camera.get("status", "unavailable"),
        "stream_kind": "gazebo_camera",
        "fake_data_used": False,
        "synthetic_image_bytes_present": False,
        "live_bridge_process": bridge,
        "freshness": camera.get("freshness"),
        "error": "No fresh Gazebo camera frame is available.",
    }, sort_keys=True).encode("utf-8")
    return StaticFileResponse(status_code=503, path=None, content_type="application/json; charset=utf-8", body=body)


def build_health_payload() -> dict[str, str]:
    """Build the compact health payload expected by brownfield probes."""

    return {
        "milestone_id": MILESTONE_ID,
        "remote_root": str(REMOTE_PROJECT_ROOT),
        "service_status": SERVICE_STATUS,
    }


def base_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> dict[str, Any]:
    """Build fields shared by all Milestone 1 JSON API payloads."""

    root = Path(remote_root) if remote_root is not None else project_root()
    return {
        "milestone_id": MILESTONE_ID,
        "remote_root": str(root),
        "service_status": service_status,
        "ui_panels": ui_panels_payload(),
        "implemented_capabilities": list(IMPLEMENTED_CAPABILITIES),
        "deferred_capabilities": list(DEFERRED_CAPABILITIES),
    }


def ui_panels_payload() -> list[dict[str, object]]:
    """Return static operator-console panel skeleton metadata."""

    return [dict(panel) for panel in DEFAULT_UI_PANELS]


def health_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> dict[str, Any]:
    """Return the /api/health JSON payload."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    bridge, camera, telemetry = _live_status_components()
    live_ok = camera.get("status") == "live" and telemetry.get("status") == "live"
    payload["endpoint"] = "/api/health"
    payload["healthy"] = service_status == DEFAULT_SERVICE_STATUS and live_ok
    payload["live_bridge_process"] = bridge
    payload["live_status_summary"] = {
        "ok": live_ok,
        "camera_status": camera.get("status"),
        "camera_age_seconds": camera.get("last_update_age_seconds"),
        "telemetry_status": telemetry.get("status"),
        "telemetry_age_seconds": telemetry.get("last_update_age_seconds"),
        "freshness_thresholds_seconds": {
            "camera": LIVE_CAMERA_MAX_AGE_SECONDS,
            "telemetry": LIVE_TELEMETRY_MAX_AGE_SECONDS,
        },
    }
    return payload


def state_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> dict[str, Any]:
    """Return the /api/state JSON payload."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/state"
    payload["operator_console"] = {
        "mode": "seed5_4_mavros2_offboard_disaster_actionplan_demo",
        "parser_enabled": True,
        "safety_checker_enabled": True,
        "mission_preview_enabled": True,
        "approval_enabled": True,
        "approval_scope": "approval_launches_run_id_mavros2_offboard_execution_job",
        "px4_gazebo_mavlink_bridge_enabled": True,
        "execution_job_enabled": True,
        "execution_status_endpoint": "/api/seed5_4/execution/status?run_id=<run_id>",
        "execution_enabled_after_approval": True,
        "mission_upload_enabled_after_approval": False,
        "mission_start_enabled_after_approval": False,
        "mavros2_offboard_enabled_after_approval": True,
        "vehicle_command_emitted_before_approval": False,
        "mavlink_upload_calls_before_approval": 0,
        "mission_start_calls_before_approval": 0,
        "offboard_setpoint_calls_before_approval": 0,
        "run_id_artifacts_enabled": True,
        "real_drone_validation_enabled": False,
        "participant_user_study_enabled": False,
        "simulation_environment": "PX4 SITL + Gazebo",
    }
    payload["world_summary"] = world_summary()
    return payload


def capabilities_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> dict[str, Any]:
    """Return the /api/capabilities JSON payload."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/capabilities"
    payload["capabilities"] = {
        capability["id"]: dict(capability)
        for capability in AVAILABLE_CAPABILITY_DETAILS
    }
    payload["capabilities"].update({
        capability["id"]: dict(capability)
        for capability in DEFERRED_CAPABILITY_DETAILS
    })
    return payload


def world_api_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> dict[str, Any]:
    """Return the /api/world deterministic disaster-world payload."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/world"
    payload["world"] = world_payload()
    return payload


def parse_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return the /api/parse response for a query-string command."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    result = parse_command(command_text)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/parse"
    payload.update(result.to_payload())
    payload["ok"] = result.ok
    return result.status_code, payload


def llm_parse_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return the Seed 5.2 OAuth-first parser response without vehicle commands."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    selected_context = parse_query_context(query)
    result = parse_operator_command(command_text, selected_context)
    cache_record = write_seed5_4_parse_cache(command_text, selected_context, result)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/llm/parse"
    payload.update(result)
    payload["seed5_4_parse_cache"] = {
        "cache_key": cache_record.get("cache_key"),
        "cache_hit_for_preview_expected": result.get("status") == "parsed",
        "llm_call_count": cache_record.get("llm_call_count"),
    }
    payload["execution_enabled"] = False
    payload["vehicle_command_emitted"] = False
    payload["no_vehicle_command"] = True
    status_code = 200 if result["status"] == "parsed" else 409 if result["status"] == "llm_parser_blocked" else 400
    return status_code, payload


def mission_preview_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return the /api/mission/preview response for a command query."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    parse_result = parse_command(command_text)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(
        {
            "endpoint": "/api/mission/preview",
            "ok": parse_result.ok,
            "parse_result": parse_result.to_payload(),
            "observation_contract": None,
            "mission_preview": None,
            "safety_report": None,
            "approval_gate": build_approval_gate(None, None, parse_error=parse_result.error),
            "execution_disabled": True,
            "execution_enabled": False,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
        }
    )
    if not parse_result.ok:
        payload["execution_status"] = "blocked_parse_error"
        payload["error"] = parse_result.error
        return 400, payload

    preview = build_mission_preview(parse_result.observation_contract)
    safety_report = evaluate_preview_safety(preview)
    approval_gate = build_approval_gate(preview, safety_report)
    payload.update(
        {
            "observation_contract": parse_result.observation_contract,
            "mission_preview": preview,
            "safety_report": safety_report,
            "approval_gate": approval_gate,
            "execution_status": "preview_only" if safety_report["passed"] else "blocked_unsafe",
        }
    )
    return 200 if safety_report["passed"] else 409, payload


def mission_approval_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
    approval_log_path: str | Path | None = None,
    timestamp: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Return the /api/mission/approve GET approval response."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    operator_id = query.get("operator_id", ["operator_unspecified"])[0] or "operator_unspecified"
    parse_result = parse_command(command_text)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(
        {
            "endpoint": "/api/mission/approve",
            "ok": parse_result.ok,
            "parse_result": parse_result.to_payload(),
            "operator_id": operator_id,
            "observation_contract": None,
            "mission_preview": None,
            "safety_report": None,
            "approval_gate": build_approval_gate(None, None, parse_error=parse_result.error),
            "approval_status": "blocked_parse_error" if not parse_result.ok else "pending",
            "approval_record": None,
            "artifact_log_record": None,
            "execution_disabled": True,
            "execution_enabled": False,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
        }
    )
    if not parse_result.ok:
        payload["execution_status"] = "blocked_parse_error"
        payload["error"] = parse_result.error
        payload["blocked_audit_record"] = build_artifact_log_record(
            record_type="blocked_parse_error",
            mission_preview=None,
            safety_report=None,
            approval_status="blocked_parse_error",
            operator_id=operator_id,
            timestamp=timestamp or "2026-06-07T00:00:00Z",
            command_text=command_text,
        )
        return 400, payload

    preview = build_mission_preview(parse_result.observation_contract)
    safety_report = evaluate_preview_safety(preview)
    gate = build_approval_gate(preview, safety_report)
    payload.update(
        {
            "observation_contract": parse_result.observation_contract,
            "mission_preview": preview,
            "safety_report": safety_report,
            "approval_gate": gate,
        }
    )
    if not gate["can_approve"]:
        payload.update(
            {
                "ok": False,
                "approval_status": "blocked_unsafe",
                "execution_status": "blocked_unsafe",
                "blocked_audit_record": build_artifact_log_record(
                    record_type="blocked_unsafe",
                    mission_preview=preview,
                    safety_report=safety_report,
                    approval_status="blocked_unsafe",
                    operator_id=operator_id,
                    timestamp=timestamp or "2026-06-07T00:00:00Z",
                ),
            }
        )
        return 409, payload

    result = approve_preview(
        preview,
        safety_report,
        operator_id=operator_id,
        log_path=approval_log_path or "artifacts/mission_preview_approvals.jsonl",
        timestamp=timestamp,
    )
    payload.update(
        {
            "ok": True,
            "approval_status": "approved_preview_only",
            "approval_record": result.approval_record,
            "artifact_log_record": result.artifact_log_record,
            "approval_log_path": result.log_path,
            "execution_status": "approved_preview_only",
        }
    )
    return 200, payload



def seed5_3_preview_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return the Seed 5.3 OAuth parser -> preview -> safety response."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    selected_context = parse_query_context(query)
    result = build_seed5_3_preview(command_text, selected_context)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/seed5_3/preview"
    payload.update(result)
    payload["execution_enabled"] = False
    payload["vehicle_command_emitted"] = False
    payload["no_vehicle_command"] = True
    status_code = 200 if result.get("preview_present") and result.get("safety_report", {}).get("passed") else 409 if result.get("preview_present") else 400
    return status_code, payload


def seed5_3_approval_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
    launch_job: bool = True,
) -> tuple[int, dict[str, Any]]:
    """Approve a Seed 5.3 preview and launch the post-approval execution job."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    operator_id = query.get("operator_id", ["operator_seed5_3"])[0] or "operator_seed5_3"
    selected_context = parse_query_context(query)
    run_id = query.get("run_id", [""])[0] or None
    preview_payload = build_seed5_3_preview(command_text, selected_context, run_id=run_id)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update({
        "endpoint": "/api/seed5_3/approve",
        "run_id": preview_payload.get("run_id"),
        "execution_run_id": preview_payload.get("execution_run_id"),
        "command_text": command_text,
        "selected_context": selected_context,
        "preview_payload": preview_payload,
        "approval_record": None,
        "approval_status": "pending",
        "execution_status": "approval_pending",
        "execution_job": None,
        "mavlink_upload_calls_before_approval": 0,
        "mission_start_calls_before_approval": 0,
        "offboard_setpoint_calls_before_approval": 0,
        "vehicle_command_emitted_before_approval": False,
        "no_vehicle_command_before_approval": True,
    })
    if not preview_payload.get("preview_present") or not preview_payload.get("safety_report", {}).get("passed"):
        payload.update({"ok": False, "approval_status": "blocked", "execution_status": "blocked_before_approval"})
        return 409, payload
    approval = approve_for_execution(preview_payload, operator_id=operator_id)
    payload.update({"ok": True, "approval_record": approval, "approval_status": approval["approval_status"]})
    if launch_job:
        job = launch_seed5_3_execution_job(preview_payload, approval, operator_id=operator_id)
    else:
        job = {
            "run_id": preview_payload.get("run_id"),
            "status": "not_launched_test_mode",
            "job_state": "not_started",
            "actual_px4_execution": False,
        }
    payload.update({
        "execution_job": job,
        "execution_status": job.get("status"),
        "job_status_endpoint": f"/api/seed5_3/execution/status?run_id={preview_payload.get('run_id')}",
        "mavlink_upload_calls_before_job_launch": 0,
        "mission_start_calls_before_job_launch": 0,
    })
    return 200, payload


def seed5_3_execution_status_api_payload(
    request_path: str = "/api/seed5_3/execution/status",
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return latest or run-specific Seed 5.3 execution job status."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    run_id = query.get("run_id", [""])[0] or None
    status_payload = seed5_3_execution_status_payload_data(run_id=run_id)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(status_payload)
    return 200 if payload.get("ok") else 404, payload



def seed5_4_preview_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return Seed 5.4 ActionPlan preview for MAVROS2 OFFBOARD execution."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    selected_context = parse_query_context(query)
    result = build_seed5_4_preview(command_text, selected_context)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload["endpoint"] = "/api/seed5_4/preview"
    payload.update(result)
    payload["execution_enabled"] = False
    payload["vehicle_command_emitted"] = False
    payload["no_vehicle_command"] = True
    payload["px4_mission_upload_calls_before_approval"] = 0
    payload["px4_mission_start_calls_before_approval"] = 0
    payload["offboard_setpoint_calls_before_approval"] = 0
    payload["no_px4_mission_upload_claim"] = True
    status_code = 200 if result.get("ok") else 409 if result.get("preview_present") else 400
    return status_code, payload


def seed5_4_approval_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Approve a Seed 5.4 preview and launch the MAVROS2 OFFBOARD executor."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    operator_id = query.get("operator_id", ["operator_seed5_4"])[0] or "operator_seed5_4"
    selected_context = parse_query_context(query)
    run_id = query.get("run_id", [""])[0] or None
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    try:
        result = seed5_4_approve_and_launch(command_text, selected_context, run_id=run_id, operator_id=operator_id)
    except Exception as exc:
        preview = build_seed5_4_preview(command_text, selected_context, run_id=run_id)
        payload.update({
            "endpoint": "/api/seed5_4/approve",
            "ok": False,
            "run_id": preview.get("run_id"),
            "execution_run_id": preview.get("execution_run_id"),
            "approval_status": "blocked",
            "execution_status": "blocked_before_offboard_execution",
            "preview_payload": preview,
            "error": {"code": "seed5_4_approval_blocked", "message": str(exc)},
            "px4_mission_upload_calls_before_approval": 0,
            "px4_mission_start_calls_before_approval": 0,
            "offboard_setpoint_calls_before_approval": 0,
            "no_px4_mission_upload_claim": True,
            "seed6_allowed": False,
            "seed6_started": False,
        })
        return 409, payload
    payload.update(result)
    payload.update({
        "endpoint": "/api/seed5_4/approve",
        "px4_mission_upload_calls_before_approval": 0,
        "px4_mission_start_calls_before_approval": 0,
        "offboard_setpoint_calls_before_approval": 0,
        "no_px4_mission_upload_claim": True,
        "seed6_allowed": False,
        "seed6_started": False,
    })
    return 200, payload


def seed5_4_execution_status_api_payload(
    request_path: str = "/api/seed5_4/execution/status",
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return latest or run-specific Seed 5.4 MAVROS2 OFFBOARD status."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    run_id = query.get("run_id", [""])[0] or None
    status_payload = seed5_4_execution_status_payload_data(run_id=run_id)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(status_payload)
    payload["no_px4_mission_upload_claim"] = True
    payload["seed6_allowed"] = False
    payload["seed6_started"] = False
    return 200 if payload.get("ok") else 404, payload


def _read_seed5_4_3_json(name: str) -> dict[str, Any] | None:
    path = LIVE_ARTIFACT_DIR / name
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "error": str(exc), "artifact_path": str(path.relative_to(REMOTE_PROJECT_ROOT))}


def seed5_4_3_claim_boundary_api_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return final Seed 5.4.3 claim-boundary evidence without vehicle side effects."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    claim = _read_seed5_4_3_json("seed5_4_3_claim_boundary_final.json")
    parser = _read_seed5_4_3_json("seed5_4_3_parser_source_matrix.json")
    return_home = _read_seed5_4_3_json("seed5_4_3_return_home_claim_audit.json")
    stop_hover = _read_seed5_4_3_json("seed5_4_3_stop_hover_claim_audit.json")
    scan = _read_seed5_4_3_json("seed5_4_3_scan_recon_claim_audit.json")
    path_audit = _read_seed5_4_3_json("seed5_4_3_artifact_path_audit.json")
    ready = all(isinstance(item, dict) and item.get("passed", item.get("pass", True)) is not False for item in [claim, parser, return_home, stop_hover, scan, path_audit]) and claim is not None
    payload.update({
        "endpoint": "/api/seed5_4_3/claim-boundary",
        "ok": bool(ready),
        "claim_boundary": claim,
        "parser_source_matrix": parser,
        "return_home_claim_audit": return_home,
        "stop_hover_claim_audit": stop_hover,
        "scan_recon_claim_audit": scan,
        "artifact_path_audit": path_audit,
        "current_evidence_summary": (claim or {}).get("current_evidence_summary") if isinstance(claim, dict) else None,
        "claim_boundary_summary": {
            "execution": "MAVROS2 OFFBOARD setpoint execution and camera/ROI action only; no PX4 AUTO.MISSION upload/start claim.",
            "return_home": "RTL requested but not observed; degraded land fallback unless a fresh RTL evidence path supersedes it.",
            "stop_and_hover": "No active job hold evidence only; active-job abort is not claimed.",
            "scan": "Compact 3-segment reconnaissance; broader coverage is not claimed.",
            "parser": "OAuth rows and deterministic smoke rows are separated; deterministic smoke is not counted as LLM evidence.",
        },
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "gazebo_set_pose_fallback_used": False,
        "px4_auto_mission_upload_start_claimed": False,
        "seed6_allowed": False,
        "seed6_started": False,
        "secret_values_redacted": True,
    })
    return 200 if ready else 503, payload

def integration_readiness_api_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
    readiness_report: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Return the /api/integration/readiness dry-run bridge readiness response."""

    report = readiness_report or check_integration_readiness(timeout_seconds=1.0)
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(
        {
            "endpoint": "/api/integration/readiness",
            "ok": True,
            "readiness_report": report,
            "observed_environment_limitations": environment_limitations(report),
            "integration_status": report["integration_status"],
            **integration_no_command_markers(),
        }
    )
    return 200, payload


def integration_mission_plan_api_payload(
    request_path: str,
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
    readiness_report: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Return the /api/integration/mission_plan dry-run mission-plan response."""

    query = parse_qs(urlsplit(request_path).query, keep_blank_values=True)
    command_text = query.get("command_text", [""])[0]
    operator_id = query.get("operator_id", ["operator_unspecified"])[0] or "operator_unspecified"
    approved_input = load_or_rebuild_approved_preview_input(
        command_text,
        operator_id=operator_id,
        timestamp=timestamp,
    )
    report = readiness_report or check_integration_readiness(timeout_seconds=1.0)
    gate = build_integration_gate(
        approved_preview_input=approved_input,
        readiness_report=report,
    )
    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(
        {
            "endpoint": "/api/integration/mission_plan",
            "ok": False,
            "operator_id": operator_id,
            "parse_result": approved_input["parse_result"],
            "observation_contract": approved_input["observation_contract"],
            "mission_preview": approved_input["mission_preview"],
            "safety_report": approved_input["safety_report"],
            "approval_gate": approved_input["approval_gate"],
            "approval_record_context": approved_input["approval_record_context"],
            "readiness_report": report,
            "mavlink_mission_plan": None,
            "integration_gate": gate,
            "artifact_log_record": None,
            "integration_status": gate["integration_status"],
            **integration_no_command_markers(),
        }
    )

    if approved_input["integration_status"] == "blocked_parse_error":
        record = build_integration_attempt_record(
            record_type="blocked_parse_error",
            command_text=command_text,
            operator_id=operator_id,
            readiness_report=report,
            integration_gate=gate,
            timestamp=timestamp,
        )
        payload.update(
            {
                "error": approved_input["parse_result"].get("error"),
                "artifact_log_record": record,
                "integration_status": "blocked_parse_error",
            }
        )
        return 400, payload

    if approved_input["integration_status"] == "blocked_unsafe":
        record = build_integration_attempt_record(
            record_type="blocked_unsafe",
            command_text=command_text,
            operator_id=operator_id,
            readiness_report=report,
            integration_gate=gate,
            mission_preview=approved_input["mission_preview"],
            safety_report=approved_input["safety_report"],
            timestamp=timestamp,
        )
        payload.update({"artifact_log_record": record, "integration_status": "blocked_unsafe"})
        return 409, payload

    if not report["overall_ready"]:
        record = build_integration_attempt_record(
            record_type="blocked_integration_unavailable",
            command_text=command_text,
            operator_id=operator_id,
            readiness_report=report,
            integration_gate=gate,
            mission_preview=approved_input["mission_preview"],
            safety_report=approved_input["safety_report"],
            timestamp=timestamp,
        )
        payload.update(
            {
                "artifact_log_record": record,
                "integration_status": "blocked_integration_unavailable",
                "observed_environment_limitations": environment_limitations(report),
            }
        )
        return 409, payload

    plan = build_mavlink_mission_plan(approved_input)
    gate = build_integration_gate(approved_preview_input=approved_input, readiness_report=report)
    record = build_integration_attempt_record(
        record_type="integration_plan",
        command_text=command_text,
        operator_id=operator_id,
        readiness_report=report,
        integration_gate=gate,
        mission_preview=approved_input["mission_preview"],
        safety_report=approved_input["safety_report"],
        mavlink_mission_plan=plan,
        timestamp=timestamp,
    )
    payload.update(
        {
            "ok": True,
            "mavlink_mission_plan": plan,
            "integration_gate": gate,
            "artifact_log_record": record,
            "integration_status": "dry_run_plan_ready",
        }
    )
    return 200, payload


def evaluation_summary_api_payload(
    *,
    remote_root: Path | str | None = None,
    service_status: str = DEFAULT_SERVICE_STATUS,
) -> tuple[int, dict[str, Any]]:
    """Return the read-only /api/evaluation/summary payload."""

    payload = base_payload(remote_root=remote_root, service_status=service_status)
    payload.update(build_evaluation_summary(project_root=project_root(), cwd=project_root()))
    payload.update(
        {
            "endpoint": "/api/evaluation/summary",
            "ok": True,
            "no_vehicle_command": True,
            "real_drone_validation": False,
            "participant_user_study": False,
            "simulation_only": True,
        }
    )
    return 200, payload


def json_response_for_path(path: str) -> JsonResponse:
    """Map supported API paths to JSON responses."""

    route = _request_path_only(path)
    if route == "/api/parse":
        status_code, payload = parse_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/llm/parse":
        status_code, payload = llm_parse_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/mission/preview":
        status_code, payload = mission_preview_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/mission/approve":
        status_code, payload = mission_approval_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_3/preview":
        status_code, payload = seed5_3_preview_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_3/approve":
        status_code, payload = seed5_3_approval_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_3/execution/status":
        status_code, payload = seed5_3_execution_status_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_4/preview":
        status_code, payload = seed5_4_preview_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_4/approve":
        status_code, payload = seed5_4_approval_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_4/execution/status":
        status_code, payload = seed5_4_execution_status_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_4_3/claim-boundary":
        status_code, payload = seed5_4_3_claim_boundary_api_payload()
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/seed5_3_2/status":
        return JsonResponse(status_code=200, payload=seed5_3_2_status_payload_data())
    if route == "/api/integration/readiness":
        status_code, payload = integration_readiness_api_payload()
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/integration/mission_plan":
        status_code, payload = integration_mission_plan_api_payload(path)
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/evaluation/summary":
        status_code, payload = evaluation_summary_api_payload()
        return JsonResponse(status_code=status_code, payload=payload)
    if route == "/api/live/camera/status":
        return JsonResponse(status_code=200, payload=live_camera_status_payload())
    if route == "/api/live/telemetry":
        return JsonResponse(status_code=200, payload=live_telemetry_payload())
    if route == "/api/live/status":
        return JsonResponse(status_code=200, payload=live_status_payload())


    handlers = {
        "/api/health": health_payload,
        "/api/state": state_payload,
        "/api/capabilities": capabilities_payload,
        "/api/world": world_api_payload,
    }
    handler = handlers.get(route)
    if handler is None:
        return JsonResponse(
            status_code=404,
            payload={
                "milestone_id": MILESTONE_ID,
                "service_status": "not_found",
                "error": f"unsupported API path: {route}",
            },
        )
    return JsonResponse(status_code=200, payload=handler())


def route_path(path: str) -> tuple[int, str, bytes]:
    """Route an API or static path into primitive response values."""

    route = _request_path_only(path)
    if route == "/api/live/camera/frame":
        response = live_camera_frame_response()
        return response.status_code, response.content_type, response.body
    if route.startswith("/api/"):
        response = json_response_for_path(path)
        return response.status_code, "application/json", response.body

    response = static_file_response(route)
    return response.status_code, response.content_type, response.body




def _send_mjpeg_stream(handler: BaseHTTPRequestHandler) -> None:
    boundary = "seed5camera"
    handler.send_response(200)
    handler.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={boundary}")
    handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    handler.send_header("Pragma", "no-cache")
    handler.end_headers()
    last_mtime = 0.0
    while True:
        if not LIVE_CAMERA_JPEG_FRAME_PATH.exists():
            time.sleep(0.01)
            continue
        try:
            stat = LIVE_CAMERA_JPEG_FRAME_PATH.stat()
            age = max(0.0, time.time() - stat.st_mtime)
            if age > LIVE_CAMERA_MAX_AGE_SECONDS:
                time.sleep(0.05)
                continue
            if stat.st_mtime <= last_mtime:
                time.sleep(0.001)
                continue
            last_mtime = stat.st_mtime
            body = LIVE_CAMERA_JPEG_FRAME_PATH.read_bytes()
            if not body:
                continue
            handler.wfile.write(f"--{boundary}\r\n".encode("ascii"))
            handler.wfile.write(b"Content-Type: image/jpeg\r\n")
            handler.wfile.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
            handler.wfile.write(body)
            handler.wfile.write(b"\r\n")
            handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            break
        except Exception:
            time.sleep(0.01)

def create_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> ThreadingHTTPServer:
    """Create a standard-library HTTP server for the backend skeleton."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
            if _request_path_only(self.path) == "/api/live/camera/stream.mjpg":
                _send_mjpeg_stream(self)
                return
            status_code, content_type, body = route_path(self.path)
            self._send_response(status_code, content_type, body)

        def log_message(self, format: str, *args: object) -> None:
            return

        def _send_response(
            self,
            status_code: int,
            content_type: str,
            body: bytes,
        ) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer((host, port), Handler)


def static_file_response(
    request_path: str,
    *,
    web_root: Path | str | None = None,
) -> StaticFileResponse:
    """Return static browser-shell bytes while preventing path traversal."""

    root = Path(web_root) if web_root is not None else project_root() / "web"
    relative_path = _static_relative_path(request_path)
    if relative_path is None:
        return _static_error(403, "text/plain; charset=utf-8", b"forbidden")

    candidate = (root / relative_path).resolve()
    root_resolved = root.resolve()
    if not _is_relative_to(candidate, root_resolved) or not candidate.is_file():
        return _static_error(404, "text/plain; charset=utf-8", b"not found")

    content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
    return StaticFileResponse(
        status_code=200,
        path=candidate,
        content_type=content_type,
        body=candidate.read_bytes(),
    )


def _static_relative_path(request_path: str) -> Path | None:
    path = _request_path_only(request_path)
    if path in ("", "/"):
        return Path("index.html")
    if path.startswith("/"):
        path = path[1:]
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    return relative


def _request_path_only(request_path: str) -> str:
    """Return a decoded URL path without query string or fragment data."""

    return unquote(urlsplit(request_path).path)


def _static_error(
    status_code: int,
    content_type: str,
    body: bytes,
) -> StaticFileResponse:
    return StaticFileResponse(
        status_code=status_code,
        path=None,
        content_type=content_type,
        body=body,
    )


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True
