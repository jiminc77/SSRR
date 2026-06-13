import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from sar_copilot import codex_oauth_auth, codex_oauth_parser
from sar_copilot.observation_parser import validate_observation_contract


class FakeOAuthRunner:
    def __init__(self, fail_exec=False, fail_login=False):
        self.fail_exec = fail_exec
        self.fail_login = fail_login
        self.argv_seen = []
        self.codex_exec_calls = 0

    def __call__(self, argv, **kwargs):
        self.argv_seen.append(list(argv))
        if argv[:2] == ["bash", "-lc"]:
            script = argv[2]
            rc = 1 if self.fail_login and "login status" in script else 0
            return subprocess.CompletedProcess(argv, rc, "", "")
        if argv and argv[0] == "timeout" and "codex" in argv:
            self.codex_exec_calls += 1
            if self.fail_exec:
                return subprocess.CompletedProcess(argv, 17, "", "")
            output_flag = "--output-last-message" if "--output-last-message" in argv else "-o"
            output_path = Path(argv[argv.index(output_flag) + 1])
            prompt = kwargs.get("input", "")
            command_text = prompt.rsplit("Operator command:", 1)[-1].strip()
            selected_json = prompt.split("Selected context JSON:\n", 1)[1].split("\nOperator command:", 1)[0]
            selected = json.loads(selected_json)
            mapping = {
                "check behind that building": ("inspect_side", "selected_building"),
                "zoom in on that area": ("zoom_roi", "selected_roi"),
                "scan around this building": ("scan_around", "selected_building"),
                "return home": ("return_home", "launch_home"),
            }
            intent, target_ref = mapping[command_text.lower()]
            output = {
                "schema_version": "1.0.0",
                "parser_mode": "codex_oauth_cli_v1",
                "status": "parsed",
                "command_text": command_text,
                "normalized_intent": intent,
                "target_reference_type": target_ref,
                "selected_context": selected,
                "confidence": 0.97,
                "clarification_reason": None,
                "forbidden_fields_absent": True,
            }
            output_path.write_text(json.dumps(output), encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")


class CodexOAuthParserTests(unittest.TestCase):
    def test_auth_probe_records_safe_metadata_without_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth_path = Path(tmp) / "auth.json"
            auth_path.write_text('{"a": "redacted", "b": 2}', encoding="utf-8")
            payload = codex_oauth_auth.probe_codex_oauth_auth(auth_json_path=auth_path, runner=FakeOAuthRunner(), write_artifact=False)
        self.assertTrue(payload["auth_json_exists"])
        self.assertTrue(payload["auth_json_parse_ok"])
        self.assertEqual(payload["auth_json_top_level_key_count"], 2)
        self.assertTrue(payload["codex_cli_available"])
        self.assertFalse(payload["secret_values_printed"])
        self.assertTrue(payload["secret_scan_passed"])
        self.assertNotIn("redacted", json.dumps(payload))

    def test_codex_exec_argv_has_required_seed5_2_flags(self):
        argv = codex_oauth_parser.build_codex_exec_argv(Path("/tmp/out.json"), timeout_seconds=30)
        self.assertEqual(argv[:3], ["timeout", "30s", "codex"])
        self.assertIn("exec", argv)
        for fragment in ["--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--output-schema", "--output-last-message"]:
            self.assertIn(fragment, argv)
        self.assertNotIn("--ask-for-approval", argv)
        self.assertNotIn("never", argv)
        self.assertLessEqual(codex_oauth_parser.TIMEOUT_SECONDS, 60)

    def test_parser_code_does_not_use_api_key_fallback(self):
        source = Path(codex_oauth_parser.__file__).read_text(encoding="utf-8")
        self.assertNotIn("OPENAI_API_KEY", source)
        self.assertNotIn("OpenAI(", source)
        self.assertNotIn("api_key=", source)

    def test_mocked_oauth_success_for_required_commands_builds_contracts(self):
        contexts = {
            "check behind that building": {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"},
            "zoom in on that area": {"building_id": None, "roi_id": "roi_target_rooftop_01_camera_view_alpha", "source_view": "map"},
            "scan around this building": {"building_id": "bldg_school_wing", "roi_id": None, "source_view": "map"},
            "return home": {"building_id": None, "roi_id": None, "source_view": "none"},
        }
        expected_tasks = {
            "check behind that building": "inspect_side",
            "zoom in on that area": "zoom_roi",
            "scan around this building": "show_surroundings",
            "return home": "return_to_launch",
        }
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp)
            runner = FakeOAuthRunner()
            for command, context in contexts.items():
                result = codex_oauth_parser.parse_operator_command(command, context, runner=runner, artifact_dir=artifact_dir)
                self.assertEqual(result["status"], "parsed")
                self.assertTrue(result["ok"])
                self.assertFalse(result["execution_enabled"])
                self.assertTrue(result["no_vehicle_command"])
                contract = result["observation_contract"]
                self.assertEqual(contract["task_type"], expected_tasks[command])
                validate_observation_contract(contract)
            self.assertGreaterEqual(runner.codex_exec_calls, 4)

    def test_missing_context_blocks_without_codex_exec_or_mission_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeOAuthRunner()
            result = codex_oauth_parser.parse_operator_command("check behind that building", {"source_view": "none"}, runner=runner, artifact_dir=Path(tmp))
        self.assertEqual(result["status"], "clarification_required")
        self.assertIsNone(result["observation_contract"])
        self.assertEqual(runner.codex_exec_calls, 0)
        encoded = json.dumps(result)
        self.assertNotIn("mission_preview", encoded)
        self.assertNotIn("mavlink", encoded.lower())

    def test_forced_oauth_failure_is_llm_parser_blocked_and_smoke_is_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp)
            result = codex_oauth_parser.parse_operator_command(
                "return home",
                {"source_view": "none"},
                runner=FakeOAuthRunner(fail_exec=True),
                artifact_dir=artifact_dir,
            )
            blocked = json.loads((artifact_dir / "seed5_2_llm_parser_blocked.json").read_text())
            smoke = json.loads((artifact_dir / "seed5_2_parser_smoke_results.json").read_text())
        self.assertEqual(result["status"], "llm_parser_blocked")
        self.assertIsNone(result["observation_contract"])
        self.assertEqual(blocked["status"], "llm_parser_blocked")
        self.assertEqual(smoke["parser_mode"], "deterministic_smoke_only")
        self.assertFalse(smoke["deterministic_fallback_demo_parser"])

    def test_seed5_2_artifacts_redact_secret_values(self):
        safe = {"secret_values_printed": False, "secret_scan_passed": True, "value": "ordinary"}
        unsafe_key = {"access_token": "redacted"}
        unsafe_value = {"value": "Bearer abcdefghijklmnopqrstuvwxyz123456"}
        self.assertEqual(codex_oauth_parser.scan_json_for_forbidden_secret_values(safe), [])
        self.assertTrue(codex_oauth_parser.scan_json_for_forbidden_secret_values(unsafe_key))
        self.assertTrue(codex_oauth_parser.scan_json_for_forbidden_secret_values(unsafe_value))


if __name__ == "__main__":
    unittest.main()
