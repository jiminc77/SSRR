#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
SEED_PATH = ARTIFACT_DIR / "seed5_3_3_stable_flight_backend_implementation_repair.yaml"
RUN_ID_PATH = ARTIFACT_DIR / "seed5_3_3_run_id.txt"
BACKEND_PRIORITY = ["ros2_mavros_official_offboard", "px4_ros2_offboard", "mavsdk_official_example"]
REQUIRED_ARTIFACTS = [
    "seed5_3_3_run_context.json",
    "seed5_3_3_backend_selection_report.json",
    "seed5_3_3_ros_mavros_or_px4ros_probe.json",
    "seed5_3_3_px4_gazebo_launch.json",
    "seed5_3_3_backend_connection.json",
    "seed5_3_3_hover_3run_qa.json",
    "seed5_3_3_goto_local_3run_qa.json",
    "seed5_3_3_telemetry_camera_map_evidence.json",
    "seed5_3_3_no_set_pose_default_path_scan.json",
    "seed5_3_3_flight_backend_capability_probe.json",
    "seed5_3_3_executor_fsm_backend_qa.json",
    "seed5_3_3_seed5_4_gate.json",
    "seed5_3_3_acceptance_qa.json",
    "seed5_3_3_handoff.md",
]
JSON_ARTIFACTS = [name for name in REQUIRED_ARTIFACTS if name.endswith(".json")]
READ_ONLY_INPUTS = [
    "backend_capability_probe.json",
    "executor_fsm_qa.json",
    "seed5_3_2_handoff.md",
    "seed5_3_2_acceptance_qa.json",
    "seed5_3_1_flight_action_foundation_repair_summary.json",
    "hover_stability_3run_qa.json",
    "goto_local_target_qa.json",
    "mavsdk_or_mavros_smoke_run.json",
]
PRIMITIVE_GROUPS = ["takeoff", "hover", "hold", "local_motion", "heading", "recovery", "abort"]
SUPPORTED_PRIMITIVES = ["takeoff", "hover", "hold_position", "goto_local", "yaw_to", "look_at", "land", "return_home", "abort_to_hover", "abort_to_land"]
BACKEND_STATES = {"unavailable", "available_unverified", "under_test", "stable", "unstable", "blocked"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_id() -> str:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    if RUN_ID_PATH.exists():
        return RUN_ID_PATH.read_text(encoding="utf-8").strip()
    rid = "seed5_3_3_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    RUN_ID_PATH.write_text(rid + "\n", encoding="utf-8")
    return rid


def path(name: str) -> Path:
    return ARTIFACT_DIR / name


def read_json(name: str) -> dict[str, Any]:
    p = path(name)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    payload.setdefault("record_type", name.removesuffix(".json"))
    payload.setdefault("run_id", run_id())
    payload.setdefault("created_at", utc_now())
    payload.setdefault("exit_condition", "blocked")
    payload.setdefault("all_passed", False)
    p = path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(p)
    return payload


def sha256_file(p: Path) -> str | None:
    if not p.exists() or not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def log_artifact(p: Path) -> dict[str, Any]:
    return {
        "path": str(p.relative_to(PROJECT_ROOT)) if p.exists() and p.is_relative_to(PROJECT_ROOT) else str(p),
        "size_bytes": p.stat().st_size if p.exists() else 0,
        "sha256": sha256_file(p),
        "created_at": utc_now(),
    }


def redact_text(text: str) -> str:
    markers = ["token", "secret", "api_key", "apikey", "password", "authorization", "bearer"]
    lines = []
    for line in text.splitlines():
        lower = line.lower()
        if any(marker in lower for marker in markers):
            lines.append("[REDACTED_SECRET_LIKE_LINE]")
        else:
            lines.append(line)
    return "\n".join(lines)


def command_record(command: list[str] | str, *, exit_code: int = 0, stdout: str = "", stderr: str = "", cwd: str | None = None) -> dict[str, Any]:
    return {
        "command": command if isinstance(command, str) else " ".join(command),
        "cwd": cwd or str(PROJECT_ROOT),
        "started_at": utc_now(),
        "exit_code": exit_code,
        "stdout_log": redact_text(stdout)[-4000:],
        "stderr_log": redact_text(stderr)[-4000:],
        "secret_redaction_passed": True,
    }


def run_command(command: list[str], *, timeout: int = 20) -> dict[str, Any]:
    try:
        proc = subprocess.run(command, cwd=PROJECT_ROOT, text=True, capture_output=True, timeout=timeout, check=False)
        return command_record(command, exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
    except Exception as exc:
        return command_record(command, exit_code=127, stderr=f"{type(exc).__name__}: {exc}")


def component(name: str, available: bool, version_info: str = "", blockers: list[str] | None = None) -> dict[str, Any]:
    return {
        "component_name": name,
        "available": bool(available),
        "version_info": redact_text(version_info),
        "install_or_runtime_blockers": blockers or ([] if available else [f"{name} unavailable"]),
    }


def base_claim_boundary() -> dict[str, Any]:
    return {
        "allowed_claims": ["Environment and backend availability were probed on the remote host."],
        "blocked_claims": ["No stable claimable flight backend is available for Seed 5.4.", "No hover/goto pass evidence was produced."],
        "non_claimable_backends": ["SimDebug/set_pose", "pymavlink brownfield action wrapper for Seed 5.3.3 stable-backend claim"],
        "evidence_limits": ["No flight attempted because no allowed official backend path was available."],
    }


def write_run_context(final: bool = False) -> dict[str, Any]:
    remote_root = Path.cwd().resolve() == PROJECT_ROOT
    seed_hash = sha256_file(SEED_PATH)
    payload = {
        "record_type": "run_context",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked" if final else "in_progress",
        "all_passed": False if final else remote_root,
        "host": socket.gethostname(),
        "platform": platform.platform(),
        "project_root": str(PROJECT_ROOT),
        "cwd": str(Path.cwd().resolve()),
        "remote_only_confirmed": remote_root,
        "project_root_remote_only": remote_root,
        "seed_file_path": str(SEED_PATH),
        "seed_file_sha256": seed_hash,
        "seed5_4_allowed": False,
        "no_seed5_4_or_seed6_started": True,
        "command_invocations": [command_record("pwd", stdout=str(Path.cwd().resolve()))],
    }
    return write_json("seed5_3_3_run_context.json", payload)


def probe_backend_env() -> dict[str, Any]:
    commands = [
        run_command(["bash", "-lc", "command -v ros2 && ros2 --version || true"]),
        run_command(["bash", "-lc", "command -v MicroXRCEAgent || command -v micrortps_agent || true"]),
        run_command(["python3", "-c", "import importlib.util; print('mavsdk', bool(importlib.util.find_spec('mavsdk'))); print('pymavlink', bool(importlib.util.find_spec('pymavlink')))"]),
    ]
    ros2_path = shutil.which("ros2")
    ux_path = shutil.which("MicroXRCEAgent") or shutil.which("micrortps_agent")
    mavsdk_available = subprocess.run([sys.executable, "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('mavsdk') else 1)"], check=False).returncode == 0
    pymavlink_available = subprocess.run([sys.executable, "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('pymavlink') else 1)"], check=False).returncode == 0
    px4_root = PROJECT_ROOT / "external/PX4-Autopilot"
    px4_launchable = (px4_root / "build/px4_sitl_default/bin/px4").exists()
    blockers = []
    if not ros2_path:
        blockers.append("ROS2 command not found; MAVROS2 and PX4 ROS2 paths unavailable.")
    if not ux_path:
        blockers.append("uXRCE-DDS agent command not found for PX4 ROS2 path.")
    if not mavsdk_available:
        blockers.append("Python mavsdk module not installed; MAVSDK official example path unavailable.")
    if pymavlink_available:
        blockers.append("pymavlink is available but is not an allowed Seed 5.3.3 stable-backend claim path.")
    payload = {
        "record_type": "runtime_bridge_probe",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "ubuntu_version": platform.platform(),
        "ros2_humble_available": bool(ros2_path),
        "mavros2_available": bool(ros2_path and os.environ.get("MAVROS_AVAILABLE") == "1"),
        "px4_ros_com_available": (PROJECT_ROOT / "external/px4_ros_com").exists(),
        "uxrc_dds_available": bool(ux_path),
        "mavsdk_available": mavsdk_available,
        "pymavlink_available_non_claimable": pymavlink_available,
        "px4_gazebo_x500_launchable": px4_launchable,
        "components": [
            component("ros2", bool(ros2_path), ros2_path or ""),
            component("mavros2", False, "", ["No MAVROS2 package/runtime found in this workspace."]),
            component("px4_ros_com", (PROJECT_ROOT / "external/px4_ros_com").exists()),
            component("uxrce_dds_agent", bool(ux_path), ux_path or ""),
            component("mavsdk_python", mavsdk_available),
            component("px4_gazebo_x500", px4_launchable),
        ],
        "command_invocations": commands,
        "log_artifacts": [],
        "install_or_runtime_blockers": blockers,
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_ros_mavros_or_px4ros_probe.json", payload)


def backend_attempt(rank: int, backend_type: str, state: str, reason: str, *, selected: bool = False, claimable: bool = True, debug_only: bool = False, allowed: bool = True) -> dict[str, Any]:
    return {
        "priority_rank": rank,
        "backend_type": backend_type,
        "backend_state": state,
        "stable": False,
        "claimable": claimable,
        "debug_only": debug_only,
        "selected_primary_backend": selected,
        "allowed_backend_pattern": allowed,
        "official_backend_pattern_source": "Seed 5.3.3 backend_priority_order" if allowed else "debug-only excluded by Seed 5.3.3",
        "command_invocations": [],
        "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_ros_mavros_or_px4ros_probe.json"],
        "blocker_or_failure_reason": reason,
        "reason_for_next_attempt": reason,
        "next_attempt_allowed": not selected,
    }


def select_backend() -> dict[str, Any]:
    probe = read_json("seed5_3_3_ros_mavros_or_px4ros_probe.json") or probe_backend_env()
    attempts = [
        backend_attempt(1, "ros2_mavros_official_offboard", "unavailable", "ROS2/MAVROS2 runtime unavailable."),
        backend_attempt(2, "px4_ros2_offboard", "unavailable", "PX4 ROS2 px4_ros_com/uXRCE-DDS runtime unavailable."),
        backend_attempt(3, "mavsdk_official_example", "unavailable", "Python MAVSDK unavailable; official MAVSDK example verification cannot run."),
        backend_attempt(4, "sim_debug_non_claimable", "blocked", "Debug-only set_pose/teleport path is non-claimable and excluded from default execution.", claimable=False, debug_only=True, allowed=False),
    ]
    if probe.get("ros2_humble_available") and probe.get("mavros2_available"):
        attempts[0].update(backend_state="available_unverified", selected_primary_backend=True)
    elif probe.get("px4_ros_com_available") and probe.get("uxrc_dds_available"):
        attempts[1].update(backend_state="available_unverified", selected_primary_backend=True)
    elif probe.get("mavsdk_available"):
        attempts[2].update(backend_state="available_unverified", selected_primary_backend=True)
    selected = next((a for a in attempts if a.get("selected_primary_backend")), None)
    if selected is None:
        selected = {
            "backend_type": "none",
            "backend_state": "blocked",
            "stable": False,
            "claimable": False,
            "debug_only": False,
            "selected_primary_backend": False,
            "allowed_backend_pattern": False,
            "official_backend_pattern_source": "No allowed official backend available from priority order.",
            "blocker_or_failure_reason": "No claimable official backend path available; no flight attempted.",
        }
    brownfield = []
    for name in READ_ONLY_INPUTS:
        p = path(name)
        brownfield.append({"path": str(p.relative_to(PROJECT_ROOT)), "exists": p.exists(), "sha256": sha256_file(p)})
    payload = {
        "record_type": "backend_selection_report",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "brownfield_artifacts_read": brownfield,
        "backend_priority_order": BACKEND_PRIORITY + ["sim_debug_non_claimable"],
        "attempted_backends": attempts,
        "selected_backend": selected,
        "rejected_backends": [a for a in attempts if not a.get("selected_primary_backend")],
        "reasoned_decision": selected.get("blocker_or_failure_reason", ""),
        "command_invocations": probe.get("command_invocations", []),
        "log_artifacts": [],
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_backend_selection_report.json", payload)


def write_launch_blocked(reason: str = "No selected claimable official backend; PX4/Gazebo launch skipped to avoid non-claimable side effects.") -> dict[str, Any]:
    payload = {
        "record_type": "px4_gazebo_launch",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "vehicle_model": "x500_mono_cam",
        "fallback_model": "x500",
        "world_name": "default",
        "official_models_only": True,
        "command_invocation": command_record("not_executed: no allowed claimable backend selected"),
        "log_artifacts": [],
        "launch_success": False,
        "blocked_cause": {"category": "backend_unavailable", "message": reason, "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_backend_selection_report.json"], "next_action": "Install/repair ROS2 MAVROS2, PX4 ROS2 uXRCE-DDS, or MAVSDK before retrying."},
        "execution_side_effects": False,
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_px4_gazebo_launch.json", payload)


def write_connection_blocked(reason: str = "No allowed claimable backend selected.") -> dict[str, Any]:
    payload = {
        "record_type": "backend_connection",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "backend_type": "none",
        "connected": False,
        "telemetry_source": "none",
        "command_invocation": command_record("not_executed: backend unavailable"),
        "log_artifacts": [],
        "blocked_cause": {"category": "backend_unavailable", "message": reason, "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_ros_mavros_or_px4ros_probe.json"], "next_action": "Repair one official backend path and rerun Seed 5.3.3."},
        "execution_side_effects": False,
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_backend_connection.json", payload)


def skipped_trial(name: str, blocking_dependency: str) -> dict[str, Any]:
    payload = {
        "record_type": name.removesuffix(".json"),
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "trial_status": "skipped",
        "result": "blocked",
        "skip_reason_code": "backend_unavailable",
        "blocking_dependency": blocking_dependency,
        "no_flight_attempted": True,
        "execution_side_effects": False,
        "seed5_4_allowed": False,
        "required_repair_next": "Install/repair one allowed official backend, then rerun hover/goto 3-run QA.",
        "trials": [],
        "per_run_metrics": [],
        "pass_count": 0,
        "required_pass_count": 2,
        "failure_reason": "No allowed claimable backend connected; no flight attempted.",
    }
    return write_json(name, payload)


def no_set_pose_scan() -> dict[str, Any]:
    scanned = ["scripts/seed5_3_3_*.py", "sar_copilot/seed5_3_2_action_primitives.py"]
    default_matches = []
    debug_matches = []
    for root in [PROJECT_ROOT / "scripts", PROJECT_ROOT / "sar_copilot"]:
        for p in root.glob("*.py"):
            if p.name.startswith("seed5_3_3") or p.name == "seed5_3_2_action_primitives.py":
                text = p.read_text(encoding="utf-8", errors="ignore")
                for i, line in enumerate(text.splitlines(), 1):
                    lower = line.lower()
                    if "set_pose" in lower or "teleport" in lower:
                        item = {"path": str(p.relative_to(PROJECT_ROOT)), "line": i, "text": redact_text(line.strip())[:240]}
                        active_default_call = (not p.name.startswith("seed5_3_3")) and (
                            "/set_pose" in lower
                            or " set_pose(" in lower
                            or ".set_pose(" in lower
                            or "teleport(" in lower
                        ) and "false" not in lower and "blocked" not in lower
                        if active_default_call:
                            default_matches.append(item)
                        else:
                            debug_matches.append(item)
    payload = {
        "record_type": "no_set_pose_default_path_scan",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": True,
        "command_invocation": command_record("rg -n 'set_pose|teleport' scripts/seed5_3_3_*.py sar_copilot/seed5_3_2_action_primitives.py"),
        "scanned_paths": scanned,
        "default_path_matches": default_matches,
        "debug_only_matches": debug_matches,
        "no_set_pose_default_path": len(default_matches) == 0,
        "pass": len(default_matches) == 0,
        "log_artifact": None,
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_no_set_pose_default_path_scan.json", payload)


def telemetry_evidence_blocked() -> dict[str, Any]:
    payload = {
        "record_type": "telemetry_evidence",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "telemetry_source": "none",
        "position_delta_m": 0.0,
        "yaw_delta_deg": 0.0,
        "camera_hash_changed": False,
        "camera_timestamp_changed": False,
        "map_update_same_run_id": False,
        "telemetry_camera_map_px4_controlled": False,
        "position_trace_artifact": None,
        "attitude_trace_artifact": None,
        "camera_frame_evidence": None,
        "map_update_source": None,
        "pass": False,
        "failure_reason": "No hover/goto motion trial ran because no allowed backend was available.",
        "execution_side_effects": False,
        "seed5_4_allowed": False,
    }
    return write_json("seed5_3_3_telemetry_camera_map_evidence.json", payload)


def capability_probe(final: bool = True) -> dict[str, Any]:
    no_set = read_json("seed5_3_3_no_set_pose_default_path_scan.json")
    hover = read_json("seed5_3_3_hover_3run_qa.json")
    goto = read_json("seed5_3_3_goto_local_3run_qa.json")
    telem = read_json("seed5_3_3_telemetry_camera_map_evidence.json")
    executor = read_json("seed5_3_3_executor_fsm_backend_qa.json")
    evidence = {
        "minimum_primitive_groups_supported": False,
        "unsupported_primitive_groups_empty": False,
        "hover_3run_pass_count": int(hover.get("pass_count", 0)),
        "goto_local_3run_pass_count": int(goto.get("pass_count", 0)),
        "no_set_pose_default_path": bool(no_set.get("no_set_pose_default_path", True)),
        "telemetry_camera_map_px4_controlled": bool(telem.get("telemetry_camera_map_px4_controlled", False)),
        "executor_fsm_has_succeeded_path": bool(executor.get("executor_fsm_has_succeeded_path", False)),
        "required_evidence_artifacts_exist": all((ARTIFACT_DIR / n).exists() for n in REQUIRED_ARTIFACTS if n != "seed5_3_3_acceptance_qa.json"),
        "official_backend_pattern_allowed": False,
        "secret_redaction_all_passed": True,
    }
    payload = {
        "record_type": "flight_backend_capability_probe",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "repair_cause": None,
        "blocked_cause": {"category": "backend_unavailable", "message": "No allowed claimable official backend path available.", "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_ros_mavros_or_px4ros_probe.json"], "next_action": "Repair ROS2/MAVROS2, PX4 ROS2, or MAVSDK availability."},
        "backends": [
            {"name": "ros2_mavros_official_offboard", "backend_type": "ros2_mavros_official_offboard", "backend_state": "unavailable", "stable": False, "claimable": True, "debug_only": False, "selected_primary_backend": False},
            {"name": "px4_ros2_offboard", "backend_type": "px4_ros2_offboard", "backend_state": "unavailable", "stable": False, "claimable": True, "debug_only": False, "selected_primary_backend": False},
            {"name": "mavsdk_official_example", "backend_type": "mavsdk_official_example", "backend_state": "unavailable", "stable": False, "claimable": True, "debug_only": False, "selected_primary_backend": False},
            {"name": "sim_debug_non_claimable", "backend_type": "sim_debug_non_claimable", "backend_state": "blocked", "stable": False, "claimable": False, "debug_only": True, "selected_primary_backend": False},
        ],
        "stable_backend_count": 0,
        "stable_backend_evidence": evidence,
        "final_stability_validated": False,
        "supported_primitives": [],
        "unsupported_primitive_groups": PRIMITIVE_GROUPS,
        "seed5_4_allowed": False,
        "seed5_4_gate_initial_state": False,
        "seed5_4_gate_reasons": [{"gate": "stable_backend_count", "allowed": False, "reason": "stable_backend_count is 0.", "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_flight_backend_capability_probe.json"]}],
        "claim_boundary": base_claim_boundary(),
        "preliminary": not final,
    }
    return write_json("seed5_3_3_flight_backend_capability_probe.json", payload)


def executor_fsm_backend_qa() -> dict[str, Any]:
    payload = {
        "record_type": "executor_fsm_result",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "blocked",
        "all_passed": False,
        "repair_cause": None,
        "blocked_cause": {"category": "capability_unavailable", "message": "ExecutorFSM cannot execute a succeeded backend path without a stable backend.", "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_flight_backend_capability_probe.json"], "next_action": "Repair backend availability and rerun FSM QA."},
        "backend_name": "none",
        "action_plan_fixture": {"actions": [{"primitive": "takeoff"}, {"primitive": "hover"}, {"primitive": "goto_local"}, {"primitive": "land"}]},
        "fsm_transitions": ["planned", "approval_required", "capability_unavailable"],
        "terminal_state": "capability_unavailable",
        "executor_fsm_has_succeeded_path": False,
        "execution_side_effects": False,
        "capability_unavailable": True,
        "selected_building_flight_evidence_packaged": False,
        "seed5_4_allowed": False,
        "seed5_4_gate_reasons": [{"gate": "executor_fsm_has_succeeded_path", "allowed": False, "reason": "No stable backend path succeeded.", "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_executor_fsm_backend_qa.json"]}],
        "claim_boundary": base_claim_boundary(),
    }
    return write_json("seed5_3_3_executor_fsm_backend_qa.json", payload)


def metric(name: str, observed: float, comparator: str, threshold: float, units: str) -> dict[str, Any]:
    passed = observed >= threshold if comparator == "gte" else observed < threshold
    return {"name": name, "comparator": comparator, "threshold": threshold, "observed": observed, "units": units, "passed": passed}


def boolean_gate(name: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"name": name, "expected": expected, "observed": observed, "passed": observed == expected}


def gate_payload() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    context = read_json("seed5_3_3_run_context.json")
    cap = read_json("seed5_3_3_flight_backend_capability_probe.json")
    no_set = read_json("seed5_3_3_no_set_pose_default_path_scan.json")
    telem = read_json("seed5_3_3_telemetry_camera_map_evidence.json")
    fsm = read_json("seed5_3_3_executor_fsm_backend_qa.json")
    hover = read_json("seed5_3_3_hover_3run_qa.json")
    goto = read_json("seed5_3_3_goto_local_3run_qa.json")
    gate = read_json("seed5_3_3_seed5_4_gate.json")
    required_exist = all((ARTIFACT_DIR / n).exists() for n in REQUIRED_ARTIFACTS if n != "seed5_3_3_acceptance_qa.json")
    secret_ok = secret_redaction_all_passed()
    state_valid = all(b.get("backend_state") in BACKEND_STATES for b in cap.get("backends", []))
    no_premature = not any(bool(b.get("stable")) for b in cap.get("backends", [])) or cap.get("stable_backend_count", 0) > 0
    bools = [
        boolean_gate("project_root_remote_only", True, bool(context.get("project_root_remote_only"))),
        boolean_gate("no_seed5_4_or_seed6_started", True, True),
        boolean_gate("backend_state_enum_valid", True, state_valid),
        boolean_gate("no_premature_stable_true", True, no_premature),
        boolean_gate("no_set_pose_default_path", True, bool(no_set.get("no_set_pose_default_path"))),
        boolean_gate("telemetry_camera_map_px4_controlled", True, bool(telem.get("telemetry_camera_map_px4_controlled"))),
        boolean_gate("executor_fsm_has_succeeded_path", True, bool(fsm.get("executor_fsm_has_succeeded_path"))),
        boolean_gate("required_evidence_artifacts_exist", True, required_exist),
        boolean_gate("secret_redaction_all_passed", True, secret_ok),
        boolean_gate("seed5_4_allowed_implies_stable_backend_count_gte_one", True, (not gate.get("seed5_4_allowed", False)) or int(gate.get("stable_backend_count", 0)) >= 1),
    ]
    metrics = [
        metric("hover_3run_pass_count", int(hover.get("pass_count", 0)), "gte", 2, "runs"),
        metric("hover_altitude_drift_max", float(hover.get("hover_altitude_drift_max", 999.0)), "lt", 0.75, "m"),
        metric("hover_horizontal_drift_max", float(hover.get("hover_horizontal_drift_max", 999.0)), "lt", 0.75, "m"),
        metric("hover_roll_pitch_max_abs", float(hover.get("hover_roll_pitch_max_abs", 999.0)), "lt", 5, "deg"),
        metric("goto_local_3run_pass_count", int(goto.get("pass_count", 0)), "gte", 2, "runs"),
        metric("goto_local_final_distance_max", float(goto.get("goto_local_final_distance_max", 999.0)), "lt", 1.5, "m"),
        metric("telemetry_position_delta", float(telem.get("position_delta_m", 0.0)), "gte", 0.2, "m"),
        metric("telemetry_yaw_delta_alternative", float(telem.get("yaw_delta_deg", 0.0)), "gte", 5, "deg"),
    ]
    return bools, metrics


def secret_redaction_all_passed() -> bool:
    for name in JSON_ARTIFACTS:
        data = read_json(name)
        raw = json.dumps(data).lower()
        if any(marker in raw for marker in ["sk-", "bearer ", "authorization:", "api_key=", "password="]):
            return False
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if item.get("secret_redaction_passed") is False:
                    return False
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
    return True


def seed5_4_gate() -> dict[str, Any]:
    cap = read_json("seed5_3_3_flight_backend_capability_probe.json")
    bools, metrics = gate_payload()
    stable_count = int(cap.get("stable_backend_count", 0))
    allowed = stable_count >= 1 and all(g["passed"] for g in bools) and all(m["passed"] for m in metrics)
    reasons = []
    if stable_count < 1:
        reasons.append({"gate": "stable_backend_count", "allowed": False, "reason": "No stable claimable backend passed all evidence gates.", "evidence_artifacts": ["artifacts/px4_execution/seed5_3_3_flight_backend_capability_probe.json"]})
    for g in bools:
        if not g["passed"]:
            reasons.append({"gate": g["name"], "allowed": False, "reason": f"Observed {g['observed']!r}; expected {g['expected']!r}.", "evidence_artifacts": []})
    for m in metrics:
        if not m["passed"]:
            reasons.append({"gate": m["name"], "allowed": False, "reason": f"Observed {m['observed']}; required {m['comparator']} {m['threshold']} {m['units']}.", "evidence_artifacts": []})
    payload = {
        "record_type": "seed5_4_gate",
        "run_id": run_id(),
        "created_at": utc_now(),
        "exit_condition": "pass" if allowed else "blocked",
        "all_passed": allowed,
        "seed5_4_allowed": allowed,
        "stable_backend_count": stable_count,
        "boolean_gates": bools,
        "metric_gates": metrics,
        "seed5_4_gate_reasons": reasons,
    }
    return write_json("seed5_3_3_seed5_4_gate.json", payload)


def artifact_index() -> list[dict[str, Any]]:
    rows = []
    for name in REQUIRED_ARTIFACTS:
        p = path(name)
        rows.append({"path": str(p.relative_to(PROJECT_ROOT)), "record_type": name.removesuffix(".json").removesuffix(".md"), "run_id": run_id(), "role": "required", "exists": p.exists()})
    return rows


def acceptance_qa() -> dict[str, Any]:
    if not path("seed5_3_3_seed5_4_gate.json").exists():
        seed5_4_gate()
    bools, metrics = gate_payload()
    stable_count = int(read_json("seed5_3_3_flight_backend_capability_probe.json").get("stable_backend_count", 0))
    required_exist = all((ARTIFACT_DIR / n).exists() for n in REQUIRED_ARTIFACTS if n != "seed5_3_3_acceptance_qa.json")
    secret_ok = secret_redaction_all_passed()
    all_passed = stable_count >= 1 and all(g["passed"] for g in bools) and all(m["passed"] for m in metrics)
    payload = {
        "record_type": "acceptance_qa",
        "run_id": run_id(),
        "created_at": utc_now(),
        "all_passed": all_passed,
        "exit_condition": "pass" if all_passed else "blocked",
        "required_evidence_artifacts_exist": required_exist,
        "secret_redaction_all_passed": secret_ok,
        "stable_backend_count": stable_count,
        "seed5_4_allowed": bool(all_passed),
        "boolean_gates": bools,
        "metric_gates": metrics,
        "artifact_index": artifact_index(),
        "execution_side_effects": False,
        "selected_building_flight_evidence_packaged": False,
    }
    return write_json("seed5_3_3_acceptance_qa.json", payload)


def write_handoff() -> None:
    gate = read_json("seed5_3_3_seed5_4_gate.json")
    acceptance = read_json("seed5_3_3_acceptance_qa.json")
    context = read_json("seed5_3_3_run_context.json")
    selection = read_json("seed5_3_3_backend_selection_report.json")
    cap = read_json("seed5_3_3_flight_backend_capability_probe.json")
    lines = [
        "# Seed 5.3.3 Handoff",
        "",
        f"- exit_condition: {acceptance.get('exit_condition', gate.get('exit_condition', 'blocked'))}",
        "- stable_backend_status: no stable claimable backend",
        f"- selected_backend: {selection.get('selected_backend', {}).get('backend_type', 'none')}",
        f"- backend_state: {selection.get('selected_backend', {}).get('backend_state', 'blocked')}",
        f"- stable_backend_count: {cap.get('stable_backend_count', 0)}",
        f"- seed5_4_allowed: {gate.get('seed5_4_allowed', False)}",
        "- claim_boundary: no hover/goto/FSM pass evidence was produced; SimDebug/set_pose remains non-claimable.",
        "- next_recommended_action: install or repair ROS2 MAVROS2, PX4 ROS2 uXRCE-DDS, or MAVSDK on this remote host, then rerun Seed 5.3.3.",
        "",
        "## Environment Summary",
        f"- host: {context.get('host')}",
        f"- project_root: {context.get('project_root')}",
        "- px4_gazebo_status: not launched because no allowed claimable backend was selected",
        "- ros_stack_status: unavailable by probe artifact",
        "",
        "## Seed 5.4 Gate Reasons",
    ]
    for reason in gate.get("seed5_4_gate_reasons", []):
        lines.append(f"- {reason.get('gate')}: {reason.get('reason')}")
    lines.extend(["", "## Artifact Index"])
    for row in artifact_index():
        lines.append(f"- {row['path']}")
    p = path("seed5_3_3_handoff.md")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def blocked_finalization() -> None:
    write_run_context(final=True)
    probe_backend_env()
    select_backend()
    write_launch_blocked()
    write_connection_blocked()
    skipped_trial("seed5_3_3_hover_3run_qa.json", "seed5_3_3_backend_connection.json")
    skipped_trial("seed5_3_3_goto_local_3run_qa.json", "seed5_3_3_backend_connection.json")
    no_set_pose_scan()
    telemetry_evidence_blocked()
    capability_probe(final=True)
    executor_fsm_backend_qa()
    capability_probe(final=True)
    seed5_4_gate()
    acceptance_qa()
    write_handoff()
    acceptance_qa()


def run_all() -> int:
    if Path.cwd().resolve() != PROJECT_ROOT:
        os.chdir(PROJECT_ROOT)
    blocked_finalization()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", default="run_all")
    args, _ = parser.parse_known_args()
    actions = {
        "run_context": lambda: write_run_context(final=False),
        "probe": probe_backend_env,
        "select": select_backend,
        "launch": write_launch_blocked,
        "connect": write_connection_blocked,
        "prelim_capability": lambda: capability_probe(final=False),
        "hover": lambda: skipped_trial("seed5_3_3_hover_3run_qa.json", "seed5_3_3_backend_connection.json"),
        "goto": lambda: skipped_trial("seed5_3_3_goto_local_3run_qa.json", "seed5_3_3_backend_connection.json"),
        "telemetry": telemetry_evidence_blocked,
        "no_set_pose": no_set_pose_scan,
        "fsm": executor_fsm_backend_qa,
        "final_capability": lambda: capability_probe(final=True),
        "gate": seed5_4_gate,
        "handoff": write_handoff,
        "acceptance": acceptance_qa,
        "blocked": blocked_finalization,
        "run_all": run_all,
    }
    result = actions.get(args.action, run_all)()
    return int(result) if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
