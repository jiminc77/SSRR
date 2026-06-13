import json
from pathlib import Path
import tempfile
import unittest

from sar_copilot.mavlink_integration import (
    PROHIBITED_RECORD_TYPE,
    build_integration_attempt_record,
    build_integration_gate,
    build_mavlink_mission_plan,
    check_integration_readiness,
    load_or_rebuild_approved_preview_input,
    supported_integration_commands,
    write_integration_attempt_record,
)
from sar_copilot.mission_preview import approve_preview
from sar_copilot.observation_parser import supported_commands


class MavlinkIntegrationTest(unittest.TestCase):
    def test_supported_commands_match_seed4_parser_command_set(self):
        self.assertEqual(
            supported_integration_commands(),
            [
                "Check behind that building",
                "Show surroundings from above that building",
                "Return to launch",
                "Zoom in on that area",
            ],
        )
        self.assertEqual(supported_integration_commands(), supported_commands())

    def test_mavlink_mission_plan_drafts_are_deterministic_for_all_commands(self):
        for command_text in supported_integration_commands():
            with self.subTest(command_text=command_text):
                approved = load_or_rebuild_approved_preview_input(
                    command_text,
                    operator_id="operator_seed5",
                    approval_log_path=Path("/tmp/no-such-seed5-approval-log.jsonl"),
                    timestamp="2026-06-07T00:00:00Z",
                )
                plan = build_mavlink_mission_plan(approved)
                repeated = build_mavlink_mission_plan(approved)

                self.assertEqual(plan, repeated)
                self.assertEqual(plan["source_preview_id"], approved["mission_preview"]["preview_id"])
                self.assertEqual(plan["contract_id"], approved["mission_preview"]["contract_id"])
                self.assertEqual(plan["command_text"], command_text)
                self.assertTrue(plan["dry_run"])
                self.assertTrue(plan["no_send"])
                self.assertTrue(plan["no_upload"])
                self.assertFalse(plan["vehicle_command_emitted"])
                self.assertFalse(plan["execution_enabled"])
                self.assertEqual(plan["mission_item_count"], len(plan["mission_items"]))
                self.assertGreater(plan["mission_item_count"], 0)
                for seq, item in enumerate(plan["mission_items"]):
                    self.assertEqual(item["seq"], seq)
                    self.assertIn("MAV_CMD_NAV_", item["command"])
                    self.assertIn("local_frame", item)
                    self.assertIn("x_m", item["local_frame"])
                    self.assertIn("y_m", item["local_frame"])
                    self.assertIn("altitude_m", item["local_frame"])
                    self.assertEqual(item["acceptance_radius_m"], 3.0)
                    self.assertTrue(item["dry_run"])
                    self.assertTrue(item["no_send"])

    def test_approved_preview_input_loads_existing_preview_record_when_present(self):
        with tempfile.TemporaryDirectory() as dirname:
            log_path = Path(dirname) / "approvals.jsonl"
            approved = load_or_rebuild_approved_preview_input(
                "Check behind that building",
                operator_id="operator_seed5",
                approval_log_path=log_path,
                timestamp="2026-06-07T00:00:00Z",
            )
            approve_preview(
                approved["mission_preview"],
                approved["safety_report"],
                operator_id="operator_seed4",
                log_path=log_path,
                timestamp="2026-06-07T00:00:00Z",
            )

            loaded = load_or_rebuild_approved_preview_input(
                "Check behind that building",
                operator_id="operator_seed5",
                approval_log_path=log_path,
                timestamp="2026-06-07T00:00:00Z",
            )

        self.assertTrue(loaded["ok"])
        self.assertEqual(
            loaded["approval_record_context"]["approval_context_source"],
            "approved_preview_jsonl",
        )
        self.assertEqual(
            loaded["approval_record_context"]["approval_record"]["record_type"],
            "approved_preview",
        )
        self.assertFalse(loaded["approval_record_context"]["approval_record"]["vehicle_command_emitted"])

    def test_parse_error_blocks_without_preview_or_plan(self):
        approved = load_or_rebuild_approved_preview_input(
            "Inspect the bridge",
            operator_id="operator_seed5",
            timestamp="2026-06-07T00:00:00Z",
        )
        readiness = ready_report()
        gate = build_integration_gate(
            approved_preview_input=approved,
            readiness_report=readiness,
        )
        record = build_integration_attempt_record(
            record_type="blocked_parse_error",
            command_text="Inspect the bridge",
            operator_id="operator_seed5",
            readiness_report=readiness,
            integration_gate=gate,
            timestamp="2026-06-07T00:00:00Z",
        )

        self.assertFalse(approved["ok"])
        self.assertEqual(approved["integration_status"], "blocked_parse_error")
        self.assertIsNone(approved["mission_preview"])
        self.assertEqual(gate["integration_status"], "blocked_parse_error")
        self.assertEqual(record["record_type"], "blocked_parse_error")
        self.assertFalse(record["vehicle_command_emitted"])

    def test_readiness_report_combines_ready_px4_gazebo_and_mavlink(self):
        readiness = check_integration_readiness(
            simulation_report=simulation_report(),
            mavlink_report=mavlink_report(),
        )

        self.assertTrue(readiness["overall_ready"])
        self.assertEqual(readiness["integration_status"], "ready_for_dry_run_bridge")
        self.assertEqual(readiness["failed_probe_names"], [])
        self.assertTrue(readiness["px4"]["passed"])
        self.assertTrue(readiness["gazebo"]["passed"])
        self.assertTrue(readiness["mavlink"]["passed"])
        self.assertFalse(readiness["execution_enabled"])
        self.assertFalse(readiness["vehicle_command_emitted"])

    def test_readiness_report_blocks_missing_px4_gazebo_and_mavlink_heartbeat(self):
        cases = (
            ("missing_px4", ("px4_sitl_executable",), ()),
            ("missing_gazebo", ("gazebo_executable",), ()),
            ("missing_mavlink", (), ("mavlink_heartbeat",)),
        )
        for name, failed_sim, expected_extra in cases:
            with self.subTest(name=name):
                readiness = check_integration_readiness(
                    simulation_report=simulation_report(failed_probe_names=failed_sim),
                    mavlink_report=mavlink_report(passed=not expected_extra),
                )

                self.assertFalse(readiness["overall_ready"])
                self.assertEqual(readiness["integration_status"], "blocked_integration_unavailable")
                for expected in failed_sim + expected_extra:
                    self.assertIn(expected, readiness["failed_probe_names"])
                self.assertFalse(readiness["execution_enabled"])
                self.assertFalse(readiness["vehicle_command_emitted"])
                self.assertTrue(readiness["no_vehicle_command"])

    def test_gate_and_record_allow_dry_run_plan_only_when_ready(self):
        approved = load_or_rebuild_approved_preview_input(
            "Return to launch",
            operator_id="operator_seed5",
            timestamp="2026-06-07T00:00:00Z",
        )
        readiness = ready_report()
        gate = build_integration_gate(
            approved_preview_input=approved,
            readiness_report=readiness,
        )
        plan = build_mavlink_mission_plan(approved)
        record = build_integration_attempt_record(
            record_type="integration_plan",
            command_text="Return to launch",
            operator_id="operator_seed5",
            readiness_report=readiness,
            integration_gate=gate,
            mission_preview=approved["mission_preview"],
            safety_report=approved["safety_report"],
            mavlink_mission_plan=plan,
            timestamp="2026-06-07T00:00:00Z",
        )

        self.assertEqual(gate["integration_status"], "dry_run_plan_ready")
        self.assertTrue(gate["dry_run_plan_export_allowed"])
        self.assertEqual(record["record_type"], "integration_plan")
        self.assertEqual(record["mavlink_mission_plan"], plan)
        self.assertTrue(record["dry_run"])
        self.assertTrue(record["no_send"])
        self.assertFalse(record["execution_enabled"])
        self.assertFalse(record["vehicle_command_emitted"])

    def test_integration_log_rejects_executed_vehicle_command_records(self):
        with self.assertRaises(ValueError):
            build_integration_attempt_record(
                record_type=PROHIBITED_RECORD_TYPE,
                command_text="Return to launch",
                operator_id="operator_seed5",
                readiness_report=ready_report(),
                integration_gate={"integration_status": PROHIBITED_RECORD_TYPE},
            )

        with tempfile.TemporaryDirectory() as dirname:
            log_path = Path(dirname) / "integration.jsonl"
            record = build_integration_attempt_record(
                record_type="blocked_integration_unavailable",
                command_text="Return to launch",
                operator_id="operator_seed5",
                readiness_report=blocked_report("px4_sitl_executable"),
                integration_gate={
                    "integration_status": "blocked_integration_unavailable",
                    "reasons": ["fixture"],
                },
                timestamp="2026-06-07T00:00:00Z",
            )
            write_integration_attempt_record(record, log_path=log_path)
            records = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["record_type"], "blocked_integration_unavailable")
        self.assertNotEqual(records[0]["record_type"], PROHIBITED_RECORD_TYPE)


def ready_report():
    return check_integration_readiness(
        simulation_report=simulation_report(),
        mavlink_report=mavlink_report(),
    )


def blocked_report(*failed_probe_names):
    return check_integration_readiness(
        simulation_report=simulation_report(failed_probe_names=failed_probe_names),
        mavlink_report=mavlink_report(),
    )


def simulation_report(failed_probe_names=()):
    failed = set(failed_probe_names)
    probes = []
    for name, category in (
        ("px4_sitl_executable", "installation"),
        ("gazebo_executable", "installation"),
        ("px4_sitl_startup", "startup"),
        ("gazebo_startup", "startup"),
    ):
        probes.append(
            {
                "name": name,
                "category": category,
                "passed": name not in failed,
                "reason": (
                    f"{name} ready"
                    if name not in failed
                    else f"{name} unavailable in fixture"
                ),
            }
        )
    return {
        "host": "AILAB-jimin",
        "passed": not failed,
        "installation_ready": not any(name.endswith("executable") for name in failed),
        "startup_ready": not any(name.endswith("startup") for name in failed),
        "failed_probe_names": list(failed),
        "probes": probes,
    }


def mavlink_report(passed=True):
    return {
        "endpoint": "tcp://127.0.0.1:5760",
        "connected": passed,
        "heartbeat_observed": passed,
        "protocol_version": "MAVLink v2" if passed else None,
        "passed": passed,
        "reason": (
            "MAVLink mission interface ready at tcp://127.0.0.1:5760: MAVLink v2 heartbeat observed"
            if passed
            else "MAVLink mission interface connected at tcp://127.0.0.1:5760 without heartbeat"
        ),
    }


if __name__ == "__main__":
    unittest.main()
