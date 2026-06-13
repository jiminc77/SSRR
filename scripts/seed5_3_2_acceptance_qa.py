"""Validate Seed 5.3.2 acceptance artifacts."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path("/home/jimin/Codex/Project-2")
ART = ROOT / "artifacts/px4_execution"

REQUIRED_PRIMITIVES = {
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
}
PRIMITIVE_FIELDS = {
    "name",
    "parameters",
    "preconditions",
    "safety_constraints",
    "expected_effects",
    "completion_checks",
    "timeout_s",
    "failure_handling",
    "telemetry_evidence_required",
    "backend_requirements",
    "affordance_status",
    "capability_status",
    "feasibility_score",
}


def load(name: str):
    return json.loads((ART / name).read_text(encoding="utf-8"))


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    lib = load("action_primitive_library.json")
    primitives = lib["primitives"]
    assert_true({p["name"] for p in primitives} == REQUIRED_PRIMITIVES, "AC1 primitive names mismatch")
    assert_true(all(PRIMITIVE_FIELDS.issubset(p) for p in primitives), "AC1 primitive field missing")

    schema = load("action_plan_schema.json")
    enum = set(schema["properties"]["actions"]["items"]["properties"]["primitive"]["enum"])
    assert_true(enum == REQUIRED_PRIMITIVES, "AC2 schema primitive enum mismatch")
    assert_true(schema["additionalProperties"] is False, "AC2 schema must reject extra top-level fields")

    nl = load("nl_to_action_plan_qa.json")
    assert_true(nl["commands_tested_count"] == 7, "AC3 command count")
    assert_true(nl["all_commands_convert_to_action_plan_or_clarification_required"], "AC3 conversion gate")
    assert_true(nl["missing_grounding_rows"][0]["result"]["validation_status"] == "clarification_required", "AC3 missing building clarification")
    assert_true(nl["missing_grounding_rows"][1]["result"]["validation_status"] == "clarification_required", "AC3 missing ROI clarification")
    assert_true(nl["hover_hold_stop_mapping_only"]["passed"], "AC5 hover aliases escaped allowed primitive set")

    validation = load("expert_rule_validation_qa.json")
    assert_true(validation["all_passed"], "AC4 expert validation cases failed")

    fsm = load("executor_fsm_qa.json")
    states = {"pending", "validating", "awaiting_approval", "executing", "capability_unavailable", "succeeded", "failed", "aborted"}
    assert_true(set(fsm["states"]) == states, "AC6 FSM states mismatch")
    unavailable = fsm["test_runs"][0]
    assert_true(unavailable["terminal_state"] == "capability_unavailable", "AC6 terminal state")
    assert_true(unavailable["execution_side_effects"] is False, "AC6 side effects")
    assert_true(unavailable["mavlink_upload_calls"] == 0 and unavailable["mission_start_calls"] == 0 and unavailable["gazebo_set_pose_calls"] == 0, "AC6 raw side effects")
    assert_true(unavailable["selected_building_flight_evidence_packaged"] is False, "AC13 selected-building evidence blocked")

    backend = load("backend_capability_probe.json")
    assert_true({b["name"] for b in backend["backends"]} == {"MAVSDK", "MAVROS", "PX4Mission", "SimDebug"}, "AC7 backends mismatch")
    assert_true(backend["reads_seed5_3_1_artifacts"] is True, "AC7 seed5.3.1 read")
    assert_true(backend["selected_building_flight_evidence_packaging_allowed"] is False, "AC7 selected-building evidence claim blocked")
    assert_true(backend["seed5_4_allowed"] is False and fsm["seed5_4_allowed"] is False, "AC12 seed5_4 gate")

    raw_scan = load("no_raw_mavlink_llm_output_scan.json")
    assert_true(raw_scan["acceptance_passed"], "AC8 raw scan failed")
    set_pose = load("no_set_pose_fallback_default_path_scan.json")
    assert_true(set_pose["acceptance_passed"], "AC9 set_pose scan failed")
    assert_true((ART / "seed5_3_2_ui_action_plan_desktop.png").exists(), "AC10 screenshot missing")

    handoff = (ART / "seed5_3_2_handoff.md").read_text(encoding="utf-8")
    for needle in [
        "does not claim stable PX4 selected-building flight",
        "seed_generation_qa_passed=true",
        "seed_generation_ooo_run_executed=false",
        "current_run_authorized_by_user=true",
        "this_execution_did_not_start_seed5_4_or_seed6=true",
    ]:
        assert_true(needle in handoff, f"AC11/AC14 handoff missing {needle}")

    result = {
        "record_type": "seed5_3_2_acceptance_qa",
        "acceptance_criteria": {f"AC{i}": "passed" for i in range(1, 15)},
        "all_passed": True,
    }
    (ART / "seed5_3_2_acceptance_qa.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
