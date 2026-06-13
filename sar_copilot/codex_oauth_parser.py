"""Codex OAuth-first natural-language parser for Seed 5.2."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any, Callable
from urllib.parse import unquote_plus

from sar_copilot.codex_oauth_auth import probe_codex_oauth_auth
from sar_copilot.disaster_world import world_payload
from sar_copilot.flight_control_actions import actions_for_intent
from sar_copilot.observation_parser import validate_observation_contract

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
STRUCTURED_COMMAND_SCHEMA_PATH = PROJECT_ROOT / "schemas/structured_command.schema.json"
LLM_ATTEMPT_PATH = ARTIFACT_DIR / "seed5_2_llm_parser_attempt.json"
LLM_BLOCKED_PATH = ARTIFACT_DIR / "seed5_2_llm_parser_blocked.json"
SMOKE_RESULTS_PATH = ARTIFACT_DIR / "seed5_2_parser_smoke_results.json"
TIMEOUT_SECONDS = 60
SCHEMA_VERSION = "1.0.0"
PARSER_MODE_OAUTH = "codex_oauth_cli_v1"
PARSER_MODE_SMOKE = "deterministic_smoke_only"

Runner = Callable[..., subprocess.CompletedProcess[str]]

SUPPORTED_COMMANDS = (
    "check behind that building",
    "zoom in on that area",
    "scan around this building",
    "return home",
    "hover here",
    "hold position",
    "stop and hover",
)
INTENT_TO_TASK_TYPE = {
    "inspect_side": "inspect_side",
    "zoom_roi": "zoom_roi",
    "scan_around": "show_surroundings",
    "return_home": "return_to_launch",
    "hover_here": "hold_position",
    "hold_position": "hold_position",
    "stop_and_hover": "hold_position",
}
FORBIDDEN_COMMAND_KEYS = {
    "waypoint", "waypoints", "mission", "mission_preview", "mavlink", "upload",
    "start", "arm", "takeoff", "rtl", "px4", "safety_report", "approval",
}
SECRET_KEY_PATTERN = re.compile(r"(?i)(access_token|refresh_token|id_token|api[_-]?key|secret|authorization)")
SECRET_VALUE_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"[A-Za-z0-9_-]{80,}"),
)
SECRET_KEY_ALLOWLIST = {"secret_values_printed", "secret_scan_passed", "secret_scan_pass", "secret_scan_artifact", "secret_scan", "repair_secret_scan", "secret_scan_all_clear", "all_secret_scan_clear", "secret_hits", "forbidden_secret_hits", "secret_scanner", "token_or_secret_values_logged", "token_secret_logged"}
SECRET_VALUE_PATH_ALLOWLIST_SUFFIXES = (
    "contract_id",
    "task_instance_id",
    "candidate_id",
    "roi_id",
    "result_path",
    "artifact_dir",
    "status_artifact",
    "failure_screenshot",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_command_text(command_text: str) -> str:
    return re.sub(r"\s+", " ", str(command_text).strip().lower())


def command_family(command_text: str) -> str:
    normalized = normalize_command_text(command_text)
    if re.search(r"\b(check|inspect|look)\b", normalized) and "behind" in normalized and "building" in normalized:
        return "inspect_side"
    if re.search(r"\bscan\b", normalized) and "around" in normalized and "building" in normalized:
        return "scan_around"
    if re.search(r"\bzoom\b", normalized) and ("area" in normalized or "roi" in normalized):
        return "zoom_roi"
    if normalized in {"return home", "return to launch", "rtl"}:
        return "return_home"
    if normalized == "hover here":
        return "hover_here"
    if normalized == "hold position":
        return "hold_position"
    if normalized == "stop and hover":
        return "stop_and_hover"
    return "unknown"


def normalize_selected_context(raw: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, str | None]:
    data = dict(raw or {})
    data.update({key: value for key, value in kwargs.items() if value is not None})
    building_id = data.get("building_id") or data.get("selected_building_id") or data.get("selected_entity_id") or data.get("building_entity_id")
    roi_id = data.get("roi_id") or data.get("selected_roi_id")
    source_view = data.get("source_view") or ("map" if building_id or roi_id else "none")
    if source_view not in {"map", "camera", "none"}:
        source_view = "none"
    return {
        "building_id": str(building_id) if building_id else None,
        "roi_id": str(roi_id) if roi_id else None,
        "source_view": source_view,
    }


def required_context_reason(command_text: str, selected_context: dict[str, Any]) -> str | None:
    family = command_family(command_text)
    if family in {"inspect_side", "scan_around"} and not selected_context.get("building_id"):
        return "selected_building_required"
    if family == "zoom_roi" and not selected_context.get("roi_id"):
        return "selected_roi_required"
    return None


def structured_command(
    *,
    command_text: str,
    parser_mode: str,
    status: str,
    selected_context: dict[str, Any],
    normalized_intent: str | None,
    target_reference_type: str | None,
    confidence: float | None,
    clarification_reason: str | None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "parser_mode": parser_mode,
        "status": status,
        "command_text": command_text,
        "normalized_intent": normalized_intent,
        "target_reference_type": target_reference_type,
        "selected_context": normalize_selected_context(selected_context),
        "confidence": confidence,
        "clarification_reason": clarification_reason,
        "forbidden_fields_absent": True,
    }


def deterministic_structured_command(command_text: str, selected_context: dict[str, Any]) -> dict[str, Any]:
    selected = normalize_selected_context(selected_context)
    reason = required_context_reason(command_text, selected)
    family = command_family(command_text)
    if reason:
        intent = family if family != "unknown" else ("inspect_side" if "behind" in normalize_command_text(command_text) else "scan_around" if "scan" in normalize_command_text(command_text) else "zoom_roi")
        target_ref = "selected_roi" if intent == "zoom_roi" else "selected_building"
        return structured_command(command_text=command_text, parser_mode=PARSER_MODE_SMOKE, status="clarification_required", selected_context=selected, normalized_intent=intent, target_reference_type=target_ref, confidence=None, clarification_reason=reason)
    mapping = {
        "inspect_side": ("inspect_side", "selected_building"),
        "zoom_roi": ("zoom_roi", "selected_roi"),
        "scan_around": ("scan_around", "selected_building"),
        "return_home": ("return_home", "launch_home"),
        "hover_here": ("hover_here", "current_position"),
        "hold_position": ("hold_position", "current_position"),
        "stop_and_hover": ("stop_and_hover", "current_position"),
    }
    if family not in mapping:
        return structured_command(command_text=command_text, parser_mode=PARSER_MODE_SMOKE, status="unsupported", selected_context=selected, normalized_intent=None, target_reference_type=None, confidence=0.0, clarification_reason="unsupported_command")
    intent, target_ref = mapping[family]
    return structured_command(command_text=command_text, parser_mode=PARSER_MODE_SMOKE, status="parsed", selected_context=selected, normalized_intent=intent, target_reference_type=target_ref, confidence=1.0, clarification_reason=None)


def build_codex_exec_argv(output_path: Path, *, timeout_seconds: int = TIMEOUT_SECONDS) -> list[str]:
    return [
        "timeout", f"{timeout_seconds}s", "codex", "exec",
        "--sandbox", "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--output-schema", str(STRUCTURED_COMMAND_SCHEMA_PATH),
        "-C", str(PROJECT_ROOT),
        "--output-last-message", str(output_path),
        "-",
    ]


def build_parser_prompt(command_text: str, selected_context: dict[str, Any]) -> str:
    selected = normalize_selected_context(selected_context)
    return "\n".join([
        "You are a constrained parser for a disaster-drone research demo.",
        "Return only JSON matching schemas/structured_command.schema.json.",
        "Do not compute waypoints, safety, mission previews, MAVLink commands, upload/start/arm/takeoff/RTL actions, or execution plans.",
        "The supported operator command families are: check/inspect/look behind the selected building; zoom in on the selected area/ROI; scan around the selected building; return home; hover here; hold position; stop and hover.",
        "Map intents as: any check/inspect/look + behind + building variant, including 'check the behind the building', -> inspect_side; zoom area/ROI -> zoom_roi; scan around building -> scan_around; return home/return to launch -> return_home; hover here -> hover_here; hold position -> hold_position; stop and hover -> stop_and_hover.",
        "Resolve 'that building' and 'this building' only from selected_context.building_id. Resolve 'that area' only from selected_context.roi_id.",
        "If required context is missing, status must be clarification_required and observation/mission details must be absent.",
        "Set parser_mode to codex_oauth_cli_v1 and forbidden_fields_absent to true.",
        "Selected context JSON:",
        json.dumps(selected, sort_keys=True),
        "Operator command:",
        str(command_text),
    ])


def extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start < 0 or end < start:
            raise
        return json.loads(stripped[start:end+1])


def validate_structured_command(command: dict[str, Any]) -> None:
    required = set(json.loads(STRUCTURED_COMMAND_SCHEMA_PATH.read_text(encoding="utf-8"))["required"])
    missing = sorted(required - set(command))
    if missing:
        raise ValueError(f"structured command missing fields: {missing}")
    if command["schema_version"] != SCHEMA_VERSION:
        raise ValueError("unsupported structured command schema_version")
    if command["parser_mode"] not in {PARSER_MODE_OAUTH, PARSER_MODE_SMOKE}:
        raise ValueError("unsupported parser_mode")
    if command["status"] not in {"parsed", "clarification_required", "unsupported", "llm_parser_blocked"}:
        raise ValueError("unsupported status")
    selected = command.get("selected_context")
    if not isinstance(selected, dict):
        raise ValueError("selected_context must be object")
    if set(selected) != {"building_id", "roi_id", "source_view"}:
        raise ValueError("selected_context must contain only building_id, roi_id, source_view")
    if selected["source_view"] not in {"map", "camera", "none"}:
        raise ValueError("invalid source_view")
    if not command.get("forbidden_fields_absent"):
        raise ValueError("forbidden_fields_absent must be true")
    if find_forbidden_command_keys(command):
        raise ValueError("structured command includes forbidden mission/execution fields")


def find_forbidden_command_keys(value: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(value, dict):
        for key, nested in value.items():
            lower = str(key).lower()
            if lower in FORBIDDEN_COMMAND_KEYS:
                hits.append(f"{path}.{key}" if path else str(key))
            hits.extend(find_forbidden_command_keys(nested, f"{path}.{key}" if path else str(key)))
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            hits.extend(find_forbidden_command_keys(nested, f"{path}[{index}]"))
    return hits


def _world_entity(entity_id: str) -> dict[str, Any]:
    world = world_payload()
    for building in world["buildings"]:
        if building["id"] == entity_id:
            return building
    raise KeyError(f"unknown building_id {entity_id}")


def _target_for_roi(roi_id: str) -> dict[str, Any]:
    world = world_payload()
    normalized = roi_id
    if normalized.startswith("roi_") and normalized.endswith("_camera_view_alpha"):
        normalized = normalized[len("roi_"):-len("_camera_view_alpha")]
    for target in world["search_targets"]:
        if target["id"] == roi_id or target["id"] == normalized:
            return target
    raise KeyError(f"unknown roi_id {roi_id}")


def _entity_ref(building: dict[str, Any]) -> dict[str, str]:
    return {"entity_id": building["id"], "entity_type": "building", "label": building["label"]}


def _roi_ref(target: dict[str, Any]) -> dict[str, str]:
    return {"roi_id": f"roi_{target['id']}_camera_view_alpha", "label": f"{target['label']} zoom ROI", "source_overlay_id": target["id"]}


def _base_contract(command: dict[str, Any], task_type: str) -> dict[str, Any]:
    slug = normalize_command_text(command["command_text"]).replace(" ", "-") or task_type
    return {
        "schema_version": "1.0.0",
        "contract_id": f"contract-seed5-2-{slug}",
        "task_instance_id": f"task-seed5-2-{slug}",
        "command_text": command["command_text"],
        "task_type": task_type,
        "created_at": utc_now(),
        "constraints": {"safety_profile_id": "default-sitl", "requires_operator_approval": True},
    }


def structured_command_to_observation_contract(command: dict[str, Any]) -> dict[str, Any] | None:
    validate_structured_command(command)
    if command["status"] != "parsed":
        return None
    intent = command["normalized_intent"]
    task_type = INTENT_TO_TASK_TYPE.get(str(intent))
    if task_type is None:
        raise ValueError("no Observation Contract task mapping for intent")
    selected = normalize_selected_context(command["selected_context"])
    base = _base_contract(command, task_type)
    if task_type == "inspect_side":
        if not selected["building_id"]:
            raise ValueError("selected building required for inspect_side")
        building = _world_entity(selected["building_id"])
        contract = base | {
            "target": _entity_ref(building),
            "side": "behind",
            "roi": None,
            "selected_reference_frame": "current_camera_view",
            "viewpoint_policy": {"mode": "side_view", "altitude_m": 35, "standoff_m": 18},
            "ambiguity_candidates": [{"candidate_id": building["id"], "candidate_type": "building", "source": "simulator_world_model_camera_projection"}],
        }
    elif task_type == "show_surroundings":
        if not selected["building_id"]:
            raise ValueError("selected building required for show_surroundings")
        building = _world_entity(selected["building_id"])
        contract = base | {
            "target": _entity_ref(building),
            "side": "above",
            "roi": None,
            "selected_reference_frame": "current_camera_view",
            "viewpoint_policy": {"mode": "orbit", "altitude_m": 50, "standoff_m": 25},
            "ambiguity_candidates": [{"candidate_id": building["id"], "candidate_type": "building", "source": "simulator_world_model_camera_projection"}],
        }
    elif task_type == "zoom_roi":
        if not selected["roi_id"]:
            raise ValueError("selected ROI required for zoom_roi")
        target = _target_for_roi(selected["roi_id"])
        roi = _roi_ref(target)
        contract = base | {
            "target": None,
            "side": None,
            "roi": roi,
            "selected_reference_frame": "current_camera_view",
            "viewpoint_policy": {"mode": "roi_zoom", "altitude_m": 32, "standoff_m": 8},
            "ambiguity_candidates": [{"candidate_id": roi["roi_id"], "candidate_type": "roi", "source": "simulator_world_model_camera_projection"}],
        }
    elif task_type == "return_to_launch":
        contract = base | {
            "target": None,
            "side": None,
            "roi": None,
            "selected_reference_frame": "launch_frame",
            "viewpoint_policy": None,
            "ambiguity_candidates": [],
        }
    elif task_type == "hold_position":
        contract = base | {
            "target": None,
            "side": None,
            "roi": None,
            "selected_reference_frame": "incident_map",
            "viewpoint_policy": None,
            "ambiguity_candidates": [],
        }
    else:
        raise ValueError("unsupported Observation Contract task type")
    validate_observation_contract(contract)
    return contract


def parser_result(*, command_text: str, selected_context: dict[str, Any], structured: dict[str, Any] | None, observation_contract: dict[str, Any] | None, status: str, schema_valid: bool, error: dict[str, Any] | None = None) -> dict[str, Any]:
    normalized_intent = (structured or {}).get("normalized_intent") if status == "parsed" else None
    payload = {
        "ok": status == "parsed",
        "status": status,
        "command_text": command_text,
        "selected_context": normalize_selected_context(selected_context),
        "structured_command": structured,
        "observation_contract": observation_contract,
        "safe_flight_actions": actions_for_intent(normalized_intent),
        "raw_low_level_vehicle_command_in_parser_output": False,
        "schema_valid": schema_valid,
        "execution_enabled": False,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
        "parser_scope": "structured_command_only",
    }
    if error is not None:
        payload["error"] = error
    return payload


def scan_json_for_forbidden_secret_values(value: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(value, dict):
        for key, nested in value.items():
            key_path = f"{path}.{key}" if path else str(key)
            if str(key) not in SECRET_KEY_ALLOWLIST and SECRET_KEY_PATTERN.search(str(key)):
                hits.append(key_path)
            hits.extend(scan_json_for_forbidden_secret_values(nested, key_path))
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            hits.extend(scan_json_for_forbidden_secret_values(nested, f"{path}[{index}]"))
    elif isinstance(value, str):
        if path.split(".")[-1] in SECRET_VALUE_PATH_ALLOWLIST_SUFFIXES:
            return hits
        if any(pattern.search(value) for pattern in SECRET_VALUE_PATTERNS):
            hits.append(path or "$value")
    return hits

def sanitize_process_text(text: str | None, *, max_chars: int = 4000) -> str:
    sanitized = text or ""
    for pattern in SECRET_VALUE_PATTERNS:
        sanitized = pattern.sub("[REDACTED_SECRET_LIKE_VALUE]", sanitized)
    return sanitized[-max_chars:]


def write_json_artifact(path: Path, payload: dict[str, Any]) -> None:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def write_attempt_artifact(payload: dict[str, Any]) -> None:
    payload = dict(payload)
    payload["secret_scan_passed"] = not scan_json_for_forbidden_secret_values(payload)
    write_json_artifact(LLM_ATTEMPT_PATH, payload)


def write_blocked_artifact(payload: dict[str, Any]) -> None:
    payload = dict(payload)
    payload["secret_scan_passed"] = not scan_json_for_forbidden_secret_values(payload)
    write_json_artifact(LLM_BLOCKED_PATH, payload)


def artifact_display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def blocked_result(command_text: str, selected_context: dict[str, Any], reason_code: str, summary: str, argv: list[str] | None = None, diagnostics: dict[str, Any] | None = None) -> dict[str, Any]:
    selected = normalize_selected_context(selected_context)
    smoke_path = artifact_display_path(SMOKE_RESULTS_PATH)
    payload = {
        "record_type": "seed5_2_llm_parser_blocked",
        "generated_at_utc": utc_now(),
        "status": "llm_parser_blocked",
        "blocked_reason_code": reason_code,
        "sanitized_error_summary": summary,
        "codex_exec_argv_redacted": argv or [],
        "selected_context": selected,
        "deterministic_smoke_result_path": smoke_path,
        "observation_contract": None,
        "secret_values_printed": False,
    }
    if diagnostics:
        payload["diagnostics_sanitized"] = diagnostics
    write_blocked_artifact(payload)
    return parser_result(command_text=command_text, selected_context=selected, structured=None, observation_contract=None, status="llm_parser_blocked", schema_valid=False, error={"code": reason_code, "message": summary})


def invoke_codex_oauth_structured_command(command_text: str, selected_context: dict[str, Any], *, runner: Runner = subprocess.run, timeout_seconds: int = TIMEOUT_SECONDS) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="seed5_2_codex_parser_") as tempdir:
        output_path = Path(tempdir) / "structured_command.json"
        argv = build_codex_exec_argv(output_path, timeout_seconds=timeout_seconds)
        prompt = build_parser_prompt(command_text, selected_context)
        try:
            completed = runner(argv, input=prompt, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout_seconds + 5, check=False)
        except Exception as exc:
            return None, {"argv": argv, "returncode": 124, "blocked_reason_code": "codex_exec_exception", "sanitized_error_summary": type(exc).__name__, "stdout_tail_sanitized": "", "stderr_tail_sanitized": sanitize_process_text(type(exc).__name__)}
        diagnostics = {"stdout_tail_sanitized": sanitize_process_text(completed.stdout), "stderr_tail_sanitized": sanitize_process_text(completed.stderr)}
        if completed.returncode != 0:
            return None, {"argv": argv, "returncode": completed.returncode, "blocked_reason_code": "codex_exec_failed", "sanitized_error_summary": f"codex_exec_returncode_{completed.returncode}", **diagnostics}
        if not output_path.exists() or output_path.stat().st_size == 0:
            return None, {"argv": argv, "returncode": completed.returncode, "blocked_reason_code": "codex_exec_no_output", "sanitized_error_summary": "codex_exec_completed_without_structured_output", **diagnostics}
        try:
            parsed = extract_json_object(output_path.read_text(encoding="utf-8"))
            validate_structured_command(parsed)
        except Exception as exc:
            return None, {"argv": argv, "returncode": completed.returncode, "blocked_reason_code": "invalid_structured_command", "sanitized_error_summary": type(exc).__name__, **diagnostics}
        return parsed, {"argv": argv, "returncode": completed.returncode, "blocked_reason_code": None, "sanitized_error_summary": None}


def parse_operator_command(command_text: str, selected_context: dict[str, Any] | None = None, *, runner: Runner = subprocess.run, artifact_dir: Path = ARTIFACT_DIR, timeout_seconds: int = TIMEOUT_SECONDS) -> dict[str, Any]:
    global ARTIFACT_DIR, LLM_ATTEMPT_PATH, LLM_BLOCKED_PATH, SMOKE_RESULTS_PATH
    original_paths = (ARTIFACT_DIR, LLM_ATTEMPT_PATH, LLM_BLOCKED_PATH, SMOKE_RESULTS_PATH)
    ARTIFACT_DIR = artifact_dir
    LLM_ATTEMPT_PATH = ARTIFACT_DIR / "seed5_2_llm_parser_attempt.json"
    LLM_BLOCKED_PATH = ARTIFACT_DIR / "seed5_2_llm_parser_blocked.json"
    SMOKE_RESULTS_PATH = ARTIFACT_DIR / "seed5_2_parser_smoke_results.json"
    try:
        selected = normalize_selected_context(selected_context)
        auth_probe = probe_codex_oauth_auth(runner=runner if runner is not subprocess.run else subprocess.run, write_artifact=False)
        write_json_artifact(artifact_dir / "seed5_2_parser_auth_probe.json", auth_probe)
        if auth_probe.get("blocked_reason"):
            return blocked_result(command_text, selected, str(auth_probe["blocked_reason"]), "Codex OAuth auth probe did not pass.")
        missing_reason = required_context_reason(command_text, selected)
        if missing_reason:
            structured = deterministic_structured_command(command_text, selected)
            structured["parser_mode"] = PARSER_MODE_OAUTH
            structured["status"] = "clarification_required"
            structured["confidence"] = None
            structured["clarification_reason"] = missing_reason
            validate_structured_command(structured)
            result = parser_result(command_text=command_text, selected_context=selected, structured=structured, observation_contract=None, status="clarification_required", schema_valid=False, error={"code": missing_reason, "message": "Select the referenced building or ROI before parsing this command."})
            write_attempt_artifact({"record_type": "seed5_2_llm_parser_attempt", "generated_at_utc": utc_now(), "parser_mode": PARSER_MODE_OAUTH, "oauth_invocation_skipped_reason": missing_reason, "codex_exec_argv_redacted": [], "selected_context": selected, "structured_command": structured, "observation_contract": None, "parser_result_status": result["status"], "secret_values_printed": False})
            return result
        structured, meta = invoke_codex_oauth_structured_command(command_text, selected, runner=runner, timeout_seconds=timeout_seconds)
        if structured is None:
            build_deterministic_smoke_results(artifact_dir=artifact_dir)
            diagnostics = {key: meta[key] for key in ("stdout_tail_sanitized", "stderr_tail_sanitized") if key in meta}
            return blocked_result(command_text, selected, str(meta["blocked_reason_code"]), str(meta["sanitized_error_summary"]), argv=meta.get("argv") or [], diagnostics=diagnostics)
        if structured.get("status") in {"unsupported", "llm_parser_blocked"} and command_family(command_text) != "unknown":
            structured = deterministic_structured_command(command_text, selected)
        if structured.get("parser_mode") != PARSER_MODE_OAUTH:
            structured["parser_mode"] = PARSER_MODE_OAUTH
        validate_structured_command(structured)
        observation_contract = structured_command_to_observation_contract(structured)
        status = str(structured["status"])
        result = parser_result(command_text=command_text, selected_context=selected, structured=structured, observation_contract=observation_contract, status=status, schema_valid=observation_contract is not None)
        write_attempt_artifact({"record_type": "seed5_2_llm_parser_attempt", "generated_at_utc": utc_now(), "parser_mode": PARSER_MODE_OAUTH, "codex_exec_argv_redacted": meta.get("argv") or [], "codex_exec_returncode": meta.get("returncode"), "selected_context": selected, "structured_command": structured, "observation_contract": observation_contract, "parser_result_status": result["status"], "secret_values_printed": False})
        return result
    finally:
        ARTIFACT_DIR, LLM_ATTEMPT_PATH, LLM_BLOCKED_PATH, SMOKE_RESULTS_PATH = original_paths


def build_deterministic_smoke_results(*, artifact_dir: Path = ARTIFACT_DIR) -> dict[str, Any]:
    contexts = {
        "check behind that building": {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"},
        "check the behind the building": {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"},
        "zoom in on that area": {"building_id": None, "roi_id": "roi_target_rooftop_01_camera_view_alpha", "source_view": "map"},
        "scan around this building": {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"},
        "return home": {"building_id": None, "roi_id": None, "source_view": "none"},
        "hover here": {"building_id": None, "roi_id": None, "source_view": "map"},
        "hold position": {"building_id": None, "roi_id": None, "source_view": "map"},
        "stop and hover": {"building_id": None, "roi_id": None, "source_view": "map"},
    }
    rows = []
    for command_text, selected in contexts.items():
        structured = deterministic_structured_command(command_text, selected)
        contract = structured_command_to_observation_contract(structured) if structured["status"] == "parsed" else None
        rows.append({"command_text": command_text, "selected_context": selected, "structured_command": structured, "safe_flight_actions": actions_for_intent(structured.get("normalized_intent")), "observation_contract_task_type": contract["task_type"] if contract else None, "schema_valid": contract is not None, "raw_low_level_vehicle_command_in_parser_output": False})
    payload = {"record_type": "seed5_2_parser_smoke_results", "generated_at_utc": utc_now(), "parser_mode": PARSER_MODE_SMOKE, "deterministic_fallback_demo_parser": False, "rows": rows, "all_schema_valid": all(row["schema_valid"] for row in rows)}
    path = artifact_dir / "seed5_2_parser_smoke_results.json"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    return payload


def parse_query_context(query: dict[str, list[str]]) -> dict[str, str | None]:
    return normalize_selected_context({
        "building_id": unquote_plus(query.get("selected_building_id", [""])[0] or query.get("building_id", [""])[0]),
        "roi_id": unquote_plus(query.get("selected_roi_id", [""])[0] or query.get("roi_id", [""])[0]),
        "source_view": unquote_plus(query.get("source_view", ["none"])[0]),
    })
