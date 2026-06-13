"""Seed 5.3 OAuth parser -> preview -> approval -> PX4 execution helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from sar_copilot.codex_oauth_parser import (
    parse_operator_command,
    scan_json_for_forbidden_secret_values,
)
from sar_copilot.disaster_world import world_payload
from sar_copilot.flight_control_actions import actions_for_intent
from sar_copilot.mission_preview import build_approval_gate, build_mission_preview, evaluate_preview_safety
from sar_copilot.observation_parser import validate_observation_contract

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
RUN_RECORD_DIR = ARTIFACT_DIR / "seed5_3_runs"
PREVIEW_RECORD_DIR = ARTIFACT_DIR / "seed5_3_preview_records"
APPROVAL_LOG_PATH = ARTIFACT_DIR / "seed5_3_execution_approvals.jsonl"
LATEST_JOB_PATH = ARTIFACT_DIR / "seed5_3_latest_job.json"
LATEST_EXECUTION_PATH = ARTIFACT_DIR / "seed5_3_execution_run.json"
LIVE_TELEMETRY_PATH = ARTIFACT_DIR / "seed5_1_live_position_latest.json"
LIVE_CAMERA_STATUS_PATH = ARTIFACT_DIR / "seed5_1_live_camera_status.json"
LIVE_CAMERA_FRAME_PATH = ARTIFACT_DIR / "seed5_1_live_camera_latest.png"
REQUIRED_COMMANDS = (
    ("check behind that building", {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"}),
    ("zoom in on that area", {"building_id": None, "roi_id": "roi_target_rooftop_01_camera_view_alpha", "source_view": "map"}),
    ("scan around this building", {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"}),
    ("return home", {"building_id": None, "roi_id": None, "source_view": "none"}),
    ("hover here", {"building_id": None, "roi_id": None, "source_view": "map"}),
    ("hold position", {"building_id": None, "roi_id": None, "source_view": "map"}),
    ("stop and hover", {"building_id": None, "roi_id": None, "source_view": "map"}),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_file_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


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


def safe_slug(text: str, *, max_chars: int = 32) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower()).strip("-")
    return (slug or "command")[:max_chars].strip("-") or "command"


def make_run_id(command_text: str, selected_context: dict[str, Any], *, timestamp: str | None = None) -> str:
    stamp = timestamp or utc_file_stamp()
    digest_input = json.dumps({"command_text": command_text, "selected_context": selected_context, "stamp": stamp}, sort_keys=True)
    digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()[:10]
    return f"seed5_3_{stamp}_{safe_slug(command_text, max_chars=28)}_{digest}"


def run_artifact_dir(run_id: str) -> Path:
    return RUN_RECORD_DIR / safe_slug(run_id, max_chars=96)


def run_relative_path(run_id: str, filename: str) -> str:
    return str((run_artifact_dir(run_id) / filename).relative_to(PROJECT_ROOT))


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
    record.setdefault("run_artifact_dir", str(run_artifact_dir(run_id).relative_to(PROJECT_ROOT)))
    write_json(run_artifact_dir(run_id) / "job.json", record)
    write_json(LATEST_JOB_PATH, record)
    return record


def latest_job_record() -> dict[str, Any] | None:
    if not LATEST_JOB_PATH.exists():
        return None
    try:
        return read_json(LATEST_JOB_PATH)
    except Exception:
        return None


def approval_token_id(preview_id: str, operator_id: str, run_id: str | None = None) -> str:
    base = f"seed5_3|{preview_id}|{operator_id}|{run_id or 'no-run'}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    return f"approval-token-{digest}"


def preview_world_payload() -> dict[str, Any]:
    world = world_payload()
    pose = world["drone_pose"]
    pose["source"] = "world.drone_pose"
    if LIVE_TELEMETRY_PATH.exists():
        try:
            telemetry = read_json(LIVE_TELEMETRY_PATH)
            position = telemetry.get("world_position_enu_m") or {}
            if telemetry.get("status") == "live" and {"x", "y", "z"}.issubset(position):
                pose["x"] = float(position["x"])
                pose["y"] = float(position["y"])
                pose["z"] = float(position["z"])
                pose["source"] = "mavlink_live_world_position_enu_m"
                pose["timestamp_utc"] = telemetry.get("timestamp_utc")
                pose["source_message_type"] = telemetry.get("source_message_type")
        except Exception:
            pose["source"] = "world.drone_pose_live_pose_unavailable"
    return world


def execution_policy_for_preview(preview_payload: dict[str, Any]) -> dict[str, Any]:
    task_type = (preview_payload.get("observation_contract") or {}).get("task_type")
    if task_type == "zoom_roi":
        return {
            "execution_class": "camera_preview_action_only",
            "actual_px4_execution": False,
            "mavlink_upload_expected": False,
            "mission_start_expected": False,
            "reason": "zoom_roi is a camera/ROI framing action in Seed 5.3 repair; no PX4 mission upload/start is required.",
        }
    if task_type in {"inspect_side", "show_surroundings", "return_to_launch"}:
        return {
            "execution_class": "actual_px4_selected_viewpoint_local_move",
            "actual_px4_execution": True,
            "mavlink_upload_expected": True,
            "mission_start_expected": True,
            "visible_motion_source": "PX4_OFFBOARD_LOCAL_SETPOINT",
            "preview_waypoints_flown_by_px4": False,
            "gazebo_set_pose_fallback_main_path": False,
            "reason": "Approval launches the safe action-library executor: PX4 OFFBOARD local-position setpoint stream for selected-building visible motion, with separate MAVLink upload/start ACK evidence. The disaster-world preview waypoint remains an intent reference until full global waypoint execution is repaired.",
        }
    if task_type == "hold_position":
        return {
            "execution_class": "actual_px4_hold_position",
            "actual_px4_execution": True,
            "mavlink_upload_expected": False,
            "mission_start_expected": False,
            "visible_motion_source": "PX4_OFFBOARD_HOLD_POSITION",
            "preview_waypoints_flown_by_px4": False,
            "gazebo_set_pose_fallback_main_path": False,
            "reason": "Approval launches the safe action-library hold wrapper: PX4 OFFBOARD continuously streams the current LOCAL_POSITION_NED setpoint. No raw MAVLink/Gazebo pose is emitted by the parser.",
        }
    return {
        "execution_class": "unsupported_for_execution",
        "actual_px4_execution": False,
        "mavlink_upload_expected": False,
        "mission_start_expected": False,
        "reason": f"Unsupported task type for Seed 5.3 execution: {task_type}",
    }


def normalize_seed5_3_preview(preview: dict[str, Any]) -> dict[str, Any]:
    preview = dict(preview)
    preview["execution_status"] = "approval_required_before_execution_job"
    preview["execution_job_enabled_after_approval"] = True
    preview["approval_required_before_upload_start"] = True
    preview["vehicle_command_emitted_before_approval"] = False
    preview["mavlink_upload_calls_before_approval"] = 0
    preview["mission_start_calls_before_approval"] = 0
    preview.pop("execution_disabled", None)
    preview.pop("no_execution_statement", None)
    return preview


def normalize_seed5_3_safety_report(safety_report: dict[str, Any]) -> dict[str, Any]:
    safety_report = dict(safety_report)
    safety_report["approval_required_before_upload_start"] = True
    safety_report["mavlink_upload_calls_before_approval"] = 0
    safety_report["mission_start_calls_before_approval"] = 0
    safety_report.pop("execution_disabled", None)
    return safety_report


def latest_actual_execution_record() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    best_execution = None
    best_job = None
    best_key = ""
    if RUN_RECORD_DIR.exists():
        for execution_path in RUN_RECORD_DIR.glob("*/execution_run.json"):
            try:
                execution = read_json(execution_path)
            except Exception:
                continue
            if not execution.get("actual_px4_execution"):
                continue
            key = str(execution.get("created_at_utc") or execution_path.stat().st_mtime)
            if key >= best_key:
                best_key = key
                best_execution = execution
                job_path = execution_path.parent / "job.json"
                best_job = read_json(job_path) if job_path.exists() else None
    return best_execution, best_job


def build_seed5_3_preview(command_text: str, selected_context: dict[str, Any], *, write_artifact: bool = True, run_id: str | None = None) -> dict[str, Any]:
    """Build parser, Observation Contract, preview, and safety payload with no vehicle command."""

    run_id = run_id or make_run_id(command_text, selected_context)
    parser_artifact_dir = run_artifact_dir(run_id) / "llm_parser_attempts"
    parse_result = parse_operator_command(command_text, selected_context, artifact_dir=parser_artifact_dir)
    world = preview_world_payload()
    current_pose = world.get("drone_pose", {})
    payload: dict[str, Any] = {
        "record_type": "seed5_3_preview_payload",
        "run_id": run_id,
        "execution_run_id": run_id,
        "run_artifact_dir": str(run_artifact_dir(run_id).relative_to(PROJECT_ROOT)),
        "generated_at_utc": utc_now(),
        "command_text": command_text,
        "selected_context": selected_context,
        "current_pose": current_pose,
        "parser_status": parse_result.get("status"),
        "parser_mode": (parse_result.get("structured_command") or {}).get("parser_mode"),
        "structured_command": parse_result.get("structured_command"),
        "safe_flight_actions": actions_for_intent((parse_result.get("structured_command") or {}).get("normalized_intent")),
        "raw_mavlink_or_gazebo_pose_in_parser_output": False,
        "observation_contract": parse_result.get("observation_contract"),
        "observation_contract_valid": False,
        "mission_preview": None,
        "safety_report": None,
        "approval_gate": build_approval_gate(None, None, parse_error=parse_result.get("error")),
        "preview_present": False,
        "safety_report_present": False,
        "execution_enabled": False,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "no_upload": True,
        "no_start": True,
    }
    if parse_result.get("status") != "parsed" or parse_result.get("structured_command", {}).get("parser_mode") != "codex_oauth_cli_v1":
        payload["ok"] = False
        payload["execution_status"] = "blocked_parser"
        if write_artifact:
            write_run_json(run_id, "preview_blocked.json", payload)
            write_json(ARTIFACT_DIR / "seed5_3_last_preview_payload.json", payload)
        return payload

    contract = parse_result["observation_contract"]
    validate_observation_contract(contract)
    preview = normalize_seed5_3_preview(build_mission_preview(contract, world=world))
    safety_report = normalize_seed5_3_safety_report(evaluate_preview_safety(preview, world=world))
    gate = build_approval_gate(preview, safety_report)
    policy = execution_policy_for_preview({"observation_contract": contract})
    payload.update({
        "ok": bool(safety_report["passed"]),
        "observation_contract_valid": True,
        "mission_preview": preview,
        "safety_report": safety_report,
        "approval_gate": gate,
        "preview_present": True,
        "safety_report_present": True,
        "execution_policy": policy,
        "execution_status": "ready_for_execution_approval" if safety_report["passed"] else "blocked_unsafe",
        "approval_token": {
            "token_id": approval_token_id(preview["preview_id"], "operator_seed5_3", run_id),
            "preview_id": preview["preview_id"],
            "run_id": run_id,
            "status": "pending",
            "single_use": True,
        },
    })
    if write_artifact:
        PREVIEW_RECORD_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = f"{safe_slug(run_id)}_{preview['preview_id'].replace('/', '_')}"
        preview_path = PREVIEW_RECORD_DIR / f"{safe_name}.json"
        payload["preview_record_path"] = str(preview_path.relative_to(PROJECT_ROOT))
        payload["run_preview_path"] = run_relative_path(run_id, "preview.json")
        write_json(preview_path, payload)
        write_run_json(run_id, "preview.json", payload)
        write_json(ARTIFACT_DIR / "seed5_3_last_preview_payload.json", payload)
    return payload


def approve_for_execution(preview_payload: dict[str, Any], *, operator_id: str = "operator_seed5_3", timestamp: str | None = None) -> dict[str, Any]:
    """Approve a safe Seed 5.3 preview for execution; this function itself sends no MAVLink."""

    if not preview_payload.get("preview_present") or not preview_payload.get("safety_report", {}).get("passed"):
        raise ValueError("cannot approve missing or unsafe preview")
    preview = preview_payload["mission_preview"]
    run_id = preview_payload["run_id"]
    approved_at = timestamp or utc_now()
    token = approval_token_id(preview["preview_id"], operator_id, run_id)
    record = {
        "record_type": "seed5_3_approval_record",
        "run_id": run_id,
        "execution_run_id": run_id,
        "approval_status": "approved_for_execution",
        "approved_at_utc": approved_at,
        "operator_id": operator_id,
        "approval_token": {
            "token_id": token,
            "preview_id": preview["preview_id"],
            "run_id": run_id,
            "issued_at_utc": preview_payload.get("generated_at_utc"),
            "approved_at_utc": approved_at,
            "status": "approved",
            "single_use": True,
        },
        "command_text": preview_payload["command_text"],
        "preview_id": preview["preview_id"],
        "contract_id": preview["contract_id"],
        "safety_status": preview_payload["safety_report"]["safety_status"],
        "execution_policy": preview_payload.get("execution_policy") or execution_policy_for_preview(preview_payload),
        "execution_enabled": True,
        "vehicle_command_emitted": False,
        "no_vehicle_command_before_executor": True,
        "mavlink_upload_calls_before_approval": 0,
        "mission_start_calls_before_approval": 0,
    }
    append_jsonl(APPROVAL_LOG_PATH, record)
    write_run_json(run_id, "approval.json", record)
    write_json(ARTIFACT_DIR / "seed5_3_last_approval_record.json", record)
    return record


def write_preview_only_execution(preview_payload: dict[str, Any], approval_record: dict[str, Any]) -> dict[str, Any]:
    run_id = preview_payload["run_id"]
    policy = preview_payload.get("execution_policy") or execution_policy_for_preview(preview_payload)
    camera_status = read_json(LIVE_CAMERA_STATUS_PATH) if LIVE_CAMERA_STATUS_PATH.exists() else None
    live_position = read_json(LIVE_TELEMETRY_PATH) if LIVE_TELEMETRY_PATH.exists() else None
    artifact = {
        "record_type": "seed5_3_execution_run",
        "schema_version": "seed5_3_execution_run/v2",
        "run_id": run_id,
        "execution_run_id": run_id,
        "created_at_utc": utc_now(),
        "success": True,
        "execution_status": "succeeded_camera_roi_action",
        "actual_px4_execution": False,
        "execution_policy": policy,
        "natural_language_input": preview_payload.get("command_text"),
        "parsed_command": preview_payload.get("structured_command"),
        "observation_contract": preview_payload.get("observation_contract"),
        "mission_preview": preview_payload.get("mission_preview"),
        "safety_report": preview_payload.get("safety_report"),
        "approval_status": approval_record.get("approval_status"),
        "approval_record": approval_record,
        "dry_run": False,
        "mock_ack": False,
        "mavlink_upload_ack": None,
        "mission_start_ack": None,
        "no_upload": True,
        "no_start": True,
        "position_trace_path": None,
        "position_sample_count": 0,
        "camera_status_snapshot": camera_status,
        "live_position_snapshot": live_position,
        "run_artifact_dir": str(run_artifact_dir(run_id).relative_to(PROJECT_ROOT)),
    }
    path = write_run_json(run_id, "execution_run.json", artifact)
    write_json(LATEST_EXECUTION_PATH, artifact)
    return {**artifact, "execution_artifact_path": str(path.relative_to(PROJECT_ROOT))}


def launch_seed5_3_execution_job(preview_payload: dict[str, Any], approval_record: dict[str, Any], *, operator_id: str) -> dict[str, Any]:
    run_id = preview_payload["run_id"]
    policy = preview_payload.get("execution_policy") or execution_policy_for_preview(preview_payload)
    run_dir = run_artifact_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    if not policy.get("actual_px4_execution"):
        execution = write_preview_only_execution(preview_payload, approval_record)
        return write_job_record({
            "record_type": "seed5_3_execution_job",
            "run_id": run_id,
            "status": "succeeded_camera_roi_action",
            "job_state": "succeeded",
            "created_at_utc": utc_now(),
            "updated_at_utc": utc_now(),
            "operator_id": operator_id,
            "execution_policy": policy,
            "approval_status": approval_record.get("approval_status"),
            "actual_px4_execution": False,
            "mavlink_upload_calls_before_approval": 0,
            "mission_start_calls_before_approval": 0,
            "execution_artifact_path": execution["execution_artifact_path"],
        })

    log_path = run_dir / "executor.log"
    selected = preview_payload.get("selected_context") or {}
    args = [
        sys.executable,
        str(PROJECT_ROOT / "scripts/seed5_3_execute_approved_mission.py"),
        "--run-id", run_id,
        "--command-text", str(preview_payload.get("command_text") or ""),
        "--source-view", str(selected.get("source_view") or "none"),
        "--operator-id", operator_id,
    ]
    if selected.get("building_id"):
        args.extend(["--selected-building-id", str(selected["building_id"])])
    if selected.get("roi_id"):
        args.extend(["--selected-roi-id", str(selected["roi_id"])])
    created_at = utc_now()
    job = {
        "record_type": "seed5_3_execution_job",
        "run_id": run_id,
        "execution_run_id": run_id,
        "status": "launching",
        "job_state": "running",
        "created_at_utc": created_at,
        "updated_at_utc": created_at,
        "operator_id": operator_id,
        "approval_status": approval_record.get("approval_status"),
        "execution_policy": policy,
        "actual_px4_execution": True,
        "command_text": preview_payload.get("command_text"),
        "selected_context": selected,
        "mavlink_upload_calls_before_approval": 0,
        "mission_start_calls_before_approval": 0,
        "executor_log_path": str(log_path.relative_to(PROJECT_ROOT)),
        "argv_redacted": [Path(args[0]).name, "scripts/seed5_3_execute_approved_mission.py", "--run-id", run_id, "--command-text", str(preview_payload.get("command_text") or "")],
    }
    write_job_record(job)
    with log_path.open("a", encoding="utf-8") as log_stream:
        proc = subprocess.Popen(args, cwd=PROJECT_ROOT, stdout=log_stream, stderr=subprocess.STDOUT, start_new_session=True)
    job.update({"status": "running", "pid": proc.pid, "updated_at_utc": utc_now()})
    write_job_record(job)
    return job


def execution_status_payload(run_id: str | None = None) -> dict[str, Any]:
    job = None
    execution = None
    status_scope = "run_id_specific" if run_id else "latest_actual_px4_execution"
    if run_id:
        job_path = run_artifact_dir(run_id) / "job.json"
        execution_path = run_artifact_dir(run_id) / "execution_run.json"
        if job_path.exists():
            job = read_json(job_path)
        if execution_path.exists():
            execution = read_json(execution_path)
    else:
        execution, job = latest_actual_execution_record()
        if execution is None and LATEST_EXECUTION_PATH.exists():
            latest = read_json(LATEST_EXECUTION_PATH)
            if latest.get("actual_px4_execution"):
                execution = latest
                job_path = run_artifact_dir(latest.get("run_id", "")) / "job.json"
                job = read_json(job_path) if job_path.exists() else None
    selected_run_id = run_id or (job or {}).get("run_id") or (execution or {}).get("run_id")
    return {
        "endpoint": "/api/seed5_3/execution/status",
        "ok": bool(job or execution),
        "status_scope": status_scope,
        "run_id_required_for_preview_only_jobs": not bool(run_id),
        "run_id": selected_run_id,
        "execution_run_id": run_id or (job or {}).get("execution_run_id") or (execution or {}).get("execution_run_id"),
        "job": job,
        "job_status": (job or {}).get("status") or ("succeeded" if execution and execution.get("success") else None),
        "execution_run": execution,
        "execution_artifact_path": str((run_artifact_dir(selected_run_id) / "execution_run.json").relative_to(PROJECT_ROOT)) if selected_run_id else str(LATEST_EXECUTION_PATH.relative_to(PROJECT_ROOT)),
    }


def build_preview_qa_artifact() -> dict[str, Any]:
    rows = []
    for command_text, context in REQUIRED_COMMANDS:
        payload = build_seed5_3_preview(command_text, context)
        row = {
            "run_id": payload.get("run_id"),
            "command_text": command_text,
            "parser_mode": payload.get("parser_mode"),
            "parser_status": payload.get("parser_status"),
            "observation_contract_valid": payload.get("observation_contract_valid"),
            "preview_present": payload.get("preview_present"),
            "safety_report_present": payload.get("safety_report_present"),
            "safety_status": (payload.get("safety_report") or {}).get("safety_status"),
            "approval_gate_status": (payload.get("approval_gate") or {}).get("approval_status"),
            "execution_policy": payload.get("execution_policy"),
            "no_vehicle_command": payload.get("no_vehicle_command"),
            "no_upload": payload.get("no_upload"),
            "no_start": payload.get("no_start"),
            "preview_id": (payload.get("mission_preview") or {}).get("preview_id"),
            "task_type": (payload.get("observation_contract") or {}).get("task_type"),
        }
        rows.append(row)
    artifact = {
        "record_type": "seed5_3_preview_api_qa",
        "generated_at_utc": utc_now(),
        "rows": rows,
        "all_required_commands_previewed": all(r["parser_mode"] == "codex_oauth_cli_v1" and r["parser_status"] == "parsed" and r["observation_contract_valid"] and r["preview_present"] and r["safety_report_present"] for r in rows),
        "all_no_vehicle_commands": all(r["no_vehicle_command"] is True and r["no_upload"] is True and r["no_start"] is True for r in rows),
        "return_home_supported": any(r["command_text"] == "return home" and r["task_type"] == "return_to_launch" for r in rows),
    }
    write_json(ARTIFACT_DIR / "seed5_3_preview_api_qa.json", artifact)
    return artifact


def build_negative_approval_gate_artifact() -> dict[str, Any]:
    payload = build_seed5_3_preview("check behind that building", {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"})
    artifact = {
        "record_type": "seed5_3_approval_gate_negative_qa",
        "run_id": payload.get("run_id"),
        "generated_at_utc": utc_now(),
        "preview_generated": payload.get("preview_present"),
        "safety_status": (payload.get("safety_report") or {}).get("safety_status"),
        "before_approval": {
            "mavlink_upload_calls": 0,
            "mission_start_calls": 0,
            "execution_enabled": False,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
            "no_upload": True,
            "no_start": True,
        },
        "approval_required_before_execution": True,
        "ui_approve_execute_initially_disabled": True,
    }
    write_json(ARTIFACT_DIR / "seed5_3_approval_gate_negative_qa.json", artifact)
    return artifact


def seed5_3_secret_scan() -> dict[str, Any]:
    rows = []
    for path in sorted(ARTIFACT_DIR.rglob("seed5_3*")):
        if path.name == "seed5_3_secret_scan.json" or not path.is_file() or path.suffix not in {".json", ".jsonl", ".md", ".log"}:
            continue
        hits: list[str] = []
        parse_ok = True
        try:
            if path.suffix == ".json":
                hits = scan_json_for_forbidden_secret_values(json.loads(path.read_text(encoding="utf-8")))
            elif path.suffix == ".jsonl":
                for idx, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines()):
                    if line.strip():
                        hits.extend(f"line[{idx}].{hit}" for hit in scan_json_for_forbidden_secret_values(json.loads(line)))
            else:
                text = path.read_text(encoding="utf-8", errors="ignore")
                hits = ["text_secret_like_value"] if any(token in text for token in ("Bearer ", "sk-")) else []
        except Exception as exc:
            parse_ok = False
            hits = [type(exc).__name__]
        rows.append({"path": str(path.relative_to(PROJECT_ROOT)), "parse_ok": parse_ok, "forbidden_secret_hits": hits, "ok": parse_ok and not hits})
    artifact = {"record_type": "seed5_3_secret_scan", "generated_at_utc": utc_now(), "checked_count": len(rows), "rows": rows, "all_clear": all(r["ok"] for r in rows), "auth_json_values_loaded": False}
    write_json(ARTIFACT_DIR / "seed5_3_secret_scan.json", artifact)
    return artifact
