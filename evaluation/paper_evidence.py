"""Milestone 6 deterministic evaluation and paper-evidence surfaces."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
import json
import socket

from evaluation.baseline_protocol import load_baseline_protocol
from sar_copilot.mavlink_integration import (
    build_integration_gate,
    build_mavlink_mission_plan,
    integration_no_command_markers,
    load_or_rebuild_approved_preview_input,
)
from sar_copilot.observation_parser import supported_commands


MILESTONE_ID = "milestone_6_evaluation_paper_evidence"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASELINE_PROTOCOL_PATH = PROJECT_ROOT / "evaluation" / "baseline_protocol.yaml"
PX4_EVIDENCE_MANIFEST_PATH = (
    PROJECT_ROOT / "artifacts" / "px4_sitl" / "px4_sitl_mission_evidence_manifest.json"
)
MISSION_UPLOAD_ACK_PATH = PROJECT_ROOT / "artifacts" / "px4_sitl" / "mission_upload_ack.json"
PRIOR_MILESTONE_ARTIFACTS = (
    "artifacts/milestone_1_web_backend_skeleton.json",
    "artifacts/milestone_2_simulated_disaster_world_ui_views.json",
    "artifacts/milestone_3_observation_contract_parser.json",
    "artifacts/milestone_4_safety_preview_approval_logs.json",
    "artifacts/milestone_5_px4_gazebo_mavlink_bridge.json",
)
PRIOR_HANDOFFS = (
    "docs/milestone_1_handoff.md",
    "docs/milestone_2_handoff.md",
    "docs/milestone_3_handoff.md",
    "docs/milestone_4_handoff.md",
    "docs/milestone_5_handoff.md",
)
FILES_TOUCHED = (
    "evaluation/paper_evidence.py",
    "sar_copilot/web_backend.py",
    "web/index.html",
    "web/app.js",
    "web/styles.css",
    "paper/manuscript.md",
    "tests/test_evaluation_paper_evidence.py",
    "tests/test_web_backend.py",
    "tests/test_manuscript_framing.py",
    "artifacts/milestone_6_evaluation_paper_evidence.json",
    "docs/milestone_6_handoff.md",
)
SCRIPTED_EVALUATION_TIMESTAMP = "2026-06-07T12:00:00Z"


@dataclass(frozen=True)
class EvaluationInputs:
    prior_milestone_artifacts: dict[str, dict[str, Any]]
    baseline_protocol: dict[str, Any]
    px4_evidence_manifest: dict[str, Any]
    mission_upload_ack: dict[str, Any]


def load_evaluation_inputs(project_root: str | Path = PROJECT_ROOT) -> EvaluationInputs:
    """Load brownfield evidence without starting PX4, Gazebo, MAVLink, or a network probe."""

    root = Path(project_root)
    artifacts = {
        path: _load_json(root / path)
        for path in PRIOR_MILESTONE_ARTIFACTS
    }
    baseline = asdict(load_baseline_protocol(root / "evaluation" / "baseline_protocol.yaml"))
    return EvaluationInputs(
        prior_milestone_artifacts=artifacts,
        baseline_protocol=baseline,
        px4_evidence_manifest=_load_json(
            root / "artifacts" / "px4_sitl" / "px4_sitl_mission_evidence_manifest.json"
        ),
        mission_upload_ack=_load_json(
            root / "artifacts" / "px4_sitl" / "mission_upload_ack.json"
        ),
    )


def build_evaluation_summary(
    *,
    project_root: str | Path = PROJECT_ROOT,
    remote_hostname: str | None = None,
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    """Build the API/artifact evaluation payload from deterministic brownfield inputs."""

    root = Path(project_root)
    inputs = load_evaluation_inputs(root)
    px4_evidence = summarize_px4_evidence(inputs.px4_evidence_manifest, inputs.mission_upload_ack)
    readiness_report = _captured_ack_readiness_report(px4_evidence)
    command_results = [
        _evaluate_command(command, readiness_report, px4_evidence)
        for command in supported_commands()
    ]
    aggregate_metrics = _aggregate_metrics(command_results, px4_evidence, inputs)
    claims = _paper_evidence_claims(aggregate_metrics, px4_evidence)
    limitations = _limitations()
    cwd_text = str(Path(cwd) if cwd is not None else root)
    hostname = remote_hostname or socket.gethostname()

    return {
        "milestone_id": MILESTONE_ID,
        "evaluation_summary": {
            "scripted_command_count": len(command_results),
            "scripted_command_results": command_results,
            "aggregate_metrics": aggregate_metrics,
            "evaluation_protocol": _evaluation_protocol(inputs),
            "summary_text": (
                "Seed 6 evaluates the four supported scripted commands with deterministic "
                "parser, preview, safety, and dry-run integration checks, and interprets one "
                "captured PX4 SITL/Gazebo MAVLink mission-upload ACK as simulation-only evidence."
            ),
            "scope": _scope_statement(),
        },
        "scripted_command_results": command_results,
        "aggregate_metrics": aggregate_metrics,
        "px4_sitl_gazebo_mavlink_evidence": px4_evidence,
        "paper_evidence_claims": claims,
        "limitations": limitations,
        "api_routes": {
            "/api/evaluation/summary": {
                "method": "GET",
                "status_code": 200,
                "content_type": "application/json",
                "read_only": True,
            }
        },
        "ui_panels": [
            {
                "id": "evaluation_evidence",
                "label": "Evaluation evidence",
                "status": "available_read_only",
                "enabled": True,
                "note": "Displays aggregate scripted metrics and captured MAV_MISSION_ACCEPTED evidence.",
            }
        ],
        "remote_context": {
            "remote_hostname": hostname,
            "remote_project_root": str(root),
            "cwd_checks": [
                {
                    "command": "pwd",
                    "observed": cwd_text,
                    "expected": str(root),
                    "passed": cwd_text == str(root),
                },
                {
                    "command": "hostname",
                    "observed": hostname,
                    "expected_contains": "AILAB",
                    "passed": "ailab" in hostname.lower(),
                },
            ],
            "implementation_scope": "remote_only",
            "local_file_operations_performed": False,
        },
        "brownfield_inputs": _brownfield_inputs(inputs),
        "files_touched": list(FILES_TOUCHED),
        "commands_run": [],
        "focused_test_result": None,
        "full_test_result": None,
        "json_validation_result": None,
        **integration_no_command_markers(),
        "real_drone_validation": False,
        "participant_user_study": False,
        "simulation_only": True,
    }


def summarize_px4_evidence(
    manifest: dict[str, Any],
    mission_upload_ack: dict[str, Any],
) -> dict[str, Any]:
    """Return a paper-safe summary of captured PX4 SITL/Gazebo/MAVLink ACK evidence."""

    environment = dict(manifest.get("environment", {}))
    manifest_ack = dict(manifest.get("mission_upload_ack", {}))
    ack = dict(mission_upload_ack)
    mission_ack = {
        "requested_sequences": list(ack.get("requested_sequences", manifest_ack.get("requested_sequences", []))),
        "ack_type": ack.get("ack_type", manifest_ack.get("ack_type")),
        "ack_name": ack.get("ack_name", manifest_ack.get("ack_name")),
        "accepted": bool(ack.get("accepted", manifest_ack.get("accepted"))),
        "endpoint": ack.get("endpoint", manifest_ack.get("endpoint")),
        "coordinate_source": ack.get("coordinate_source", manifest_ack.get("coordinate_source")),
        "mission_item_count": ack.get("mission_item_count", manifest_ack.get("mission_item_count")),
        "target_system": ack.get("target_system", manifest_ack.get("target_system")),
        "target_component": ack.get("target_component", manifest_ack.get("target_component")),
    }
    artifact_entries = [
        {"id": key, **dict(value)}
        for key, value in sorted(manifest.get("artifacts", {}).items())
        if isinstance(value, dict)
    ]
    return {
        "evidence_scope": "captured_simulation_fixture_only",
        "manifest_path": "artifacts/px4_sitl/px4_sitl_mission_evidence_manifest.json",
        "mission_upload_ack_path": "artifacts/px4_sitl/mission_upload_ack.json",
        "created_at_utc": manifest.get("created_at_utc"),
        "environment": {
            "host": environment.get("host"),
            "os_release": environment.get("os_release"),
            "python": environment.get("python"),
            "px4_version": environment.get("px4_git_describe"),
            "px4_git_commit": environment.get("px4_git_commit"),
            "gazebo_version": environment.get("gz_sim"),
        },
        "mission_upload_ack": mission_ack,
        "artifact_count": len(artifact_entries),
        "artifacts": artifact_entries,
        "paper_safe_interpretation": (
            "Captured PX4 SITL/Gazebo MAVLink evidence shows that PX4 accepted a two-item "
            "mission upload in simulation; it is not real-drone validation and is not reused "
            "as permission to upload or command a vehicle in Seed 6."
        ),
        "no_vehicle_command": True,
        "simulation_only": True,
        "real_drone_validation": False,
    }


def write_milestone_artifact(
    path: str | Path,
    payload: dict[str, Any],
    *,
    commands_run: list[str] | None = None,
    focused_test_result: dict[str, Any] | None = None,
    full_test_result: dict[str, Any] | None = None,
    json_validation_result: dict[str, Any] | None = None,
) -> Path:
    """Write the Milestone 6 JSON artifact with verification metadata."""

    artifact = deepcopy(payload)
    artifact["commands_run"] = list(commands_run or [])
    artifact["focused_test_result"] = focused_test_result
    artifact["full_test_result"] = full_test_result
    artifact["json_validation_result"] = json_validation_result
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return destination


def _evaluate_command(
    command_text: str,
    readiness_report: dict[str, Any],
    px4_evidence: dict[str, Any],
) -> dict[str, Any]:
    approved_input = load_or_rebuild_approved_preview_input(
        command_text,
        operator_id="operator_seed6_evaluation",
        timestamp=SCRIPTED_EVALUATION_TIMESTAMP,
    )
    gate = build_integration_gate(
        approved_preview_input=approved_input,
        readiness_report=readiness_report,
    )
    plan = None
    if approved_input["ok"] and gate["dry_run_plan_export_allowed"]:
        plan = build_mavlink_mission_plan(approved_input)

    parse_result = approved_input["parse_result"]
    safety_report = approved_input["safety_report"] or {}
    mission_preview = approved_input["mission_preview"]
    return {
        "command_text": command_text,
        "normalized_command": parse_result["normalized_command"],
        "parser_success": bool(parse_result.get("schema_valid")),
        "observation_contract_available": approved_input["observation_contract"] is not None,
        "task_type": (
            None
            if approved_input["observation_contract"] is None
            else approved_input["observation_contract"].get("task_type")
        ),
        "safety_pass": bool(safety_report.get("passed")),
        "safety_status": safety_report.get("safety_status", "not_run"),
        "mission_preview_available": mission_preview is not None,
        "mission_preview_id": None if mission_preview is None else mission_preview.get("preview_id"),
        "integration_dry_run_status": gate["integration_status"],
        "integration_plan_available": plan is not None,
        "integration_block_reasons": list(gate.get("reasons", [])) if plan is None else [],
        "mavlink_mission_plan_id": None if plan is None else plan.get("plan_id"),
        "px4_mission_upload_ack_interpretation": {
            "ack_name": px4_evidence["mission_upload_ack"]["ack_name"],
            "accepted": px4_evidence["mission_upload_ack"]["accepted"],
            "paper_safe_scope": "simulation_only_ack_fixture_not_vehicle_command",
        },
        **integration_no_command_markers(),
        "simulation_only": True,
    }


def _aggregate_metrics(
    command_results: list[dict[str, Any]],
    px4_evidence: dict[str, Any],
    inputs: EvaluationInputs,
) -> dict[str, Any]:
    count = len(command_results)
    return {
        "command_count": count,
        "parser_success_rate": _rate(command_results, "parser_success"),
        "safety_pass_rate": _rate(command_results, "safety_pass"),
        "preview_success_rate": _rate(command_results, "mission_preview_available"),
        "integration_plan_rate": _rate(command_results, "integration_plan_available"),
        "integration_block_reasons_by_command": {
            result["command_text"]: list(result["integration_block_reasons"])
            for result in command_results
            if result["integration_block_reasons"]
        },
        "mission_upload_ack_accepted": px4_evidence["mission_upload_ack"]["accepted"],
        "evidence_artifact_count": px4_evidence["artifact_count"],
        "prior_milestone_artifact_count": len(inputs.prior_milestone_artifacts),
        "simulation_only": True,
        "real_drone_validation": False,
        "participant_user_study": False,
        "no_vehicle_command": True,
    }


def _captured_ack_readiness_report(px4_evidence: dict[str, Any]) -> dict[str, Any]:
    ack = px4_evidence["mission_upload_ack"]
    environment = px4_evidence["environment"]
    ready = bool(
        ack["accepted"]
        and ack["ack_type"] == 0
        and ack["ack_name"] == "MAV_MISSION_ACCEPTED"
        and ack["requested_sequences"] == [0, 1]
    )
    return {
        "endpoint": ack["endpoint"],
        "host": environment.get("host"),
        "px4": {
            "name": "px4",
            "passed": ready,
            "failed_probe_names": [],
            "reasons": [],
            "probes": [],
            "version": environment.get("px4_version"),
            "git_commit": environment.get("px4_git_commit"),
        },
        "gazebo": {
            "name": "gazebo",
            "passed": ready,
            "failed_probe_names": [],
            "reasons": [],
            "probes": [],
            "version": environment.get("gazebo_version"),
        },
        "mavlink": {
            "name": "mavlink",
            "endpoint": ack["endpoint"],
            "connected": ready,
            "heartbeat_observed": ready,
            "protocol_version": "captured_mavlink_fixture",
            "passed": ready,
            "reason": "Captured mission-upload ACK fixture accepted by PX4 SITL.",
        },
        "overall_ready": ready,
        "failed_probe_names": [] if ready else ["captured_mission_upload_ack"],
        "reasons": [] if ready else ["Captured mission-upload ACK fixture was not accepted."],
        "integration_status": "ready_for_dry_run_bridge" if ready else "blocked_integration_unavailable",
        **integration_no_command_markers(),
    }


def _evaluation_protocol(inputs: EvaluationInputs) -> dict[str, Any]:
    return {
        "baseline_protocol_path": "evaluation/baseline_protocol.yaml",
        "baseline_protocol_schema_version": inputs.baseline_protocol["schema_version"],
        "scripted_commands": supported_commands(),
        "evidence_sources": [
            *PRIOR_MILESTONE_ARTIFACTS,
            "evaluation/baseline_protocol.yaml",
            "artifacts/px4_sitl/px4_sitl_mission_evidence_manifest.json",
            "artifacts/px4_sitl/mission_upload_ack.json",
        ],
        "reproducibility_notes": [
            "Uses Python standard library and unittest only.",
            "Does not start PX4, Gazebo, MAVLink endpoints, browser automation, or external network access.",
            "Does not arm, take off, land, change modes, stream setpoints, upload missions, or emit vehicle commands.",
        ],
    }


def _paper_evidence_claims(
    aggregate_metrics: dict[str, Any],
    px4_evidence: dict[str, Any],
) -> list[dict[str, Any]]:
    return [
        {
            "claim": "All four supported scripted commands parse into schema-valid Observation Contracts.",
            "backing": "scripted_command_results.parser_success",
            "value": aggregate_metrics["parser_success_rate"],
            "simulation_only": True,
        },
        {
            "claim": "All four generated previews pass deterministic safety checks in the Seed 2 simulated world.",
            "backing": "scripted_command_results.safety_pass",
            "value": aggregate_metrics["safety_pass_rate"],
            "simulation_only": True,
        },
        {
            "claim": "The captured PX4 SITL/Gazebo MAVLink fixture contains a MAV_MISSION_ACCEPTED ACK for requested sequences [0, 1].",
            "backing": "px4_sitl_gazebo_mavlink_evidence.mission_upload_ack",
            "value": px4_evidence["mission_upload_ack"]["accepted"],
            "simulation_only": True,
        },
    ]


def _limitations() -> list[dict[str, Any]]:
    return [
        {
            "id": "simulation_only",
            "statement": "Evidence is limited to a simulation-based prototype and scripted task evaluation.",
            "flag": True,
        },
        {
            "id": "no_real_drone_validation",
            "statement": "No real-drone validation, field deployment, or live aircraft demonstration is claimed.",
            "flag": True,
        },
        {
            "id": "no_participant_user_study",
            "statement": "No participant user study or human-subject performance claim is included.",
            "flag": True,
        },
        {
            "id": "single_px4_ack_fixture",
            "statement": "PX4 evidence is one captured SITL/Gazebo MAVLink mission-upload ACK item.",
            "flag": True,
        },
    ]


def _brownfield_inputs(inputs: EvaluationInputs) -> list[dict[str, Any]]:
    paths = [
        *PRIOR_MILESTONE_ARTIFACTS,
        *PRIOR_HANDOFFS,
        "evaluation/baseline_protocol.yaml",
        "paper/manuscript.md",
        "artifacts/px4_sitl/px4_sitl_mission_evidence_manifest.json",
        "artifacts/px4_sitl/mission_upload_ack.json",
    ]
    artifact_map = inputs.px4_evidence_manifest.get("artifacts", {})
    return [
        {
            "path": path,
            "consumed": True,
            "role": _input_role(path),
            "sha256": _sha_for_path(path, artifact_map),
        }
        for path in paths
    ]


def _input_role(path: str) -> str:
    if "px4_sitl" in path:
        return "captured_px4_sitl_gazebo_mavlink_evidence"
    if path.startswith("artifacts/milestone_"):
        return "prior_milestone_artifact"
    if path.startswith("docs/milestone_"):
        return "prior_handoff"
    if path.endswith("baseline_protocol.yaml"):
        return "baseline_protocol"
    return "paper_draft"


def _sha_for_path(path: str, artifact_map: dict[str, Any]) -> str | None:
    for value in artifact_map.values():
        if isinstance(value, dict) and value.get("path") == path:
            return value.get("sha256")
    return None


def _scope_statement() -> dict[str, Any]:
    return {
        "simulation_based_prototype": True,
        "scripted_task_evaluation": True,
        "deterministic_safety_checks": True,
        "single_px4_sitl_gazebo_mission_upload_ack": True,
        "real_drone_validation": False,
        "participant_user_study": False,
        "no_vehicle_command": True,
    }


def _rate(items: list[dict[str, Any]], key: str) -> float:
    if not items:
        return 0.0
    return sum(1 for item in items if item.get(key)) / len(items)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
