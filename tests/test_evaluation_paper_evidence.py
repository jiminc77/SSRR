import json
from pathlib import Path
import unittest

from evaluation.paper_evidence import (
    MILESTONE_ID,
    build_evaluation_summary,
    load_evaluation_inputs,
    summarize_px4_evidence,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class EvaluationPaperEvidenceTests(unittest.TestCase):
    def test_loads_brownfield_inputs_without_live_simulator_dependencies(self) -> None:
        inputs = load_evaluation_inputs(PROJECT_ROOT)

        self.assertEqual(len(inputs.prior_milestone_artifacts), 5)
        self.assertEqual(inputs.baseline_protocol["schema_version"], "baseline-protocol/v1")
        self.assertTrue(inputs.px4_evidence_manifest["mission_upload_ack"]["accepted"])
        self.assertEqual(inputs.mission_upload_ack["ack_name"], "MAV_MISSION_ACCEPTED")

    def test_summarizes_captured_px4_ack_evidence(self) -> None:
        inputs = load_evaluation_inputs(PROJECT_ROOT)
        evidence = summarize_px4_evidence(
            inputs.px4_evidence_manifest,
            inputs.mission_upload_ack,
        )

        environment = evidence["environment"]
        ack = evidence["mission_upload_ack"]
        self.assertEqual(environment["px4_version"], "v1.17.0")
        self.assertEqual(
            environment["px4_git_commit"],
            "d6f12ad1c4f70ad3230afd7d86e971421e02fef4",
        )
        self.assertEqual(environment["gazebo_version"], "8.12.0")
        self.assertEqual(ack["endpoint"], "udpin:0.0.0.0:14540")
        self.assertEqual(ack["requested_sequences"], [0, 1])
        self.assertEqual(ack["ack_type"], 0)
        self.assertEqual(ack["ack_name"], "MAV_MISSION_ACCEPTED")
        self.assertTrue(ack["accepted"])
        self.assertEqual(ack["coordinate_source"], "GLOBAL_POSITION_INT")
        self.assertFalse(evidence["real_drone_validation"])
        self.assertTrue(evidence["simulation_only"])

    def test_builds_scripted_command_results_for_exact_supported_commands(self) -> None:
        payload = build_evaluation_summary(
            project_root=PROJECT_ROOT,
            remote_hostname="AILAB-Jimin",
            cwd=PROJECT_ROOT,
        )
        results = payload["scripted_command_results"]

        self.assertEqual(payload["milestone_id"], MILESTONE_ID)
        self.assertEqual(
            [result["command_text"] for result in results],
            [
                "Check behind that building",
                "Show surroundings from above that building",
                "Return to launch",
                "Zoom in on that area",
            ],
        )
        self.assertEqual(len(results), 4)
        for result in results:
            with self.subTest(command=result["command_text"]):
                self.assertTrue(result["parser_success"])
                self.assertTrue(result["observation_contract_available"])
                self.assertTrue(result["safety_pass"])
                self.assertTrue(result["mission_preview_available"])
                self.assertEqual(result["integration_dry_run_status"], "dry_run_plan_ready")
                self.assertTrue(result["integration_plan_available"])
                self.assertEqual(
                    result["px4_mission_upload_ack_interpretation"]["ack_name"],
                    "MAV_MISSION_ACCEPTED",
                )
                self.assertTrue(result["no_vehicle_command"])

    def test_aggregate_metrics_and_limitations_are_machine_readable(self) -> None:
        payload = build_evaluation_summary(
            project_root=PROJECT_ROOT,
            remote_hostname="AILAB-Jimin",
            cwd=PROJECT_ROOT,
        )
        metrics = payload["aggregate_metrics"]

        self.assertEqual(metrics["command_count"], 4)
        self.assertEqual(metrics["parser_success_rate"], 1.0)
        self.assertEqual(metrics["safety_pass_rate"], 1.0)
        self.assertEqual(metrics["preview_success_rate"], 1.0)
        self.assertEqual(metrics["integration_plan_rate"], 1.0)
        self.assertEqual(metrics["integration_block_reasons_by_command"], {})
        self.assertTrue(metrics["mission_upload_ack_accepted"])
        self.assertGreaterEqual(metrics["evidence_artifact_count"], 2)
        self.assertTrue(metrics["simulation_only"])
        self.assertFalse(metrics["real_drone_validation"])
        self.assertFalse(metrics["participant_user_study"])
        self.assertTrue(payload["no_vehicle_command"])
        self.assertFalse(payload["real_drone_validation"])
        self.assertFalse(payload["participant_user_study"])
        self.assertTrue(payload["simulation_only"])
        self.assertGreaterEqual(len(payload["paper_evidence_claims"]), 3)
        self.assertGreaterEqual(len(payload["limitations"]), 4)

    def test_remote_context_and_brownfield_inputs_are_recorded(self) -> None:
        payload = build_evaluation_summary(
            project_root=PROJECT_ROOT,
            remote_hostname="AILAB-Jimin",
            cwd=PROJECT_ROOT,
        )
        context = payload["remote_context"]
        input_paths = {item["path"] for item in payload["brownfield_inputs"]}

        self.assertEqual(context["remote_hostname"], "AILAB-Jimin")
        self.assertEqual(context["remote_project_root"], str(PROJECT_ROOT))
        self.assertEqual(context["implementation_scope"], "remote_only")
        self.assertFalse(context["local_file_operations_performed"])
        self.assertTrue(all(check["passed"] for check in context["cwd_checks"]))
        self.assertIn("evaluation/baseline_protocol.yaml", input_paths)
        self.assertIn("paper/manuscript.md", input_paths)
        self.assertIn(
            "artifacts/px4_sitl/px4_sitl_mission_evidence_manifest.json",
            input_paths,
        )
        self.assertIn("artifacts/px4_sitl/mission_upload_ack.json", input_paths)

    def test_written_artifact_is_valid_json_when_present(self) -> None:
        artifact_path = PROJECT_ROOT / "artifacts" / "milestone_6_evaluation_paper_evidence.json"
        if not artifact_path.exists():
            self.skipTest("Milestone 6 artifact is generated at the end of the run")

        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["milestone_id"], MILESTONE_ID)
        self.assertTrue(payload["simulation_only"])


if __name__ == "__main__":
    unittest.main()
