import unittest
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import Mock, patch

from sar_copilot.remote_env import (
    parse_os_release,
    verify_chatgpt_login_command_result,
    verify_chatgpt_login_status,
    verify_codex_cli_availability,
    verify_codex_cli_command_result,
    verify_executable_probe_result,
    verify_gazebo_executable,
    verify_gazebo_startup_readiness,
    verify_os_release,
    verify_px4_sitl_executable,
    verify_px4_sitl_startup_readiness,
    verify_python_backend_command_result,
    verify_python_backend_runtime,
    verify_project_test_command_availability,
    verify_project_test_command_result,
    verify_startup_readiness_probe_result,
    verify_web_ui_runtime,
    verify_web_ui_runtime_command_result,
)


UBUNTU_2204_OS_RELEASE = """
NAME="Ubuntu"
VERSION="22.04.4 LTS (Jammy Jellyfish)"
ID=ubuntu
VERSION_ID="22.04"
PRETTY_NAME="Ubuntu 22.04.4 LTS"
"""


class RemoteEnvironmentVerifierTest(unittest.TestCase):
    def test_parse_os_release_detects_ubuntu_2204(self) -> None:
        parsed = parse_os_release(UBUNTU_2204_OS_RELEASE)

        self.assertEqual(parsed.os_id, "ubuntu")
        self.assertEqual(parsed.version_id, "22.04")
        self.assertEqual(parsed.pretty_name, "Ubuntu 22.04.4 LTS")

    def test_verify_os_release_passes_for_ubuntu_2204(self) -> None:
        result = verify_os_release(UBUNTU_2204_OS_RELEASE, host="AILAB-jimin")

        self.assertTrue(result.passed)
        self.assertEqual(result.reason, "AILAB-jimin is ubuntu 22.04")

    def test_verify_os_release_rejects_other_versions(self) -> None:
        result = verify_os_release(
            UBUNTU_2204_OS_RELEASE.replace('VERSION_ID="22.04"', 'VERSION_ID="24.04"'),
            host="AILAB-jimin",
        )

        self.assertFalse(result.passed)
        self.assertIn("expected ubuntu 22.04", result.reason)

    def test_codex_cli_command_result_passes_with_version_output(self) -> None:
        result = verify_codex_cli_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "codex", "--version"),
            returncode=0,
            stdout="codex-cli 1.2.3\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.version_output, "codex-cli 1.2.3")
        self.assertIn("Codex CLI available", result.reason)

    def test_codex_cli_command_result_rejects_command_not_found(self) -> None:
        result = verify_codex_cli_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "codex", "--version"),
            returncode=127,
            stderr="codex: command not found\n",
        )

        self.assertFalse(result.passed)
        self.assertIn("exit 127", result.reason)
        self.assertIn("command not found", result.reason)

    def test_verify_codex_cli_availability_runs_remote_version_probe(self) -> None:
        completed = CompletedProcess(
            args=["ssh", "AILAB-jimin", "codex", "--version"],
            returncode=0,
            stdout="codex-cli 1.2.3\n",
            stderr="",
        )

        with patch("sar_copilot.remote_env.subprocess.run", return_value=completed) as run:
            result = verify_codex_cli_availability(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.command, ("ssh", "AILAB-jimin", "codex", "--version"))
        run.assert_called_once_with(
            ["ssh", "AILAB-jimin", "codex", "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_chatgpt_login_command_result_passes_when_logged_in_with_chatgpt(
        self,
    ) -> None:
        result = verify_chatgpt_login_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "codex", "login", "status"),
            returncode=0,
            stdout="Logged in using ChatGPT\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.status_output, "Logged in using ChatGPT")
        self.assertIn("ChatGPT login verified", result.reason)

    def test_chatgpt_login_command_result_rejects_api_key_login(self) -> None:
        result = verify_chatgpt_login_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "codex", "login", "status"),
            returncode=0,
            stdout="Logged in using API key\n",
        )

        self.assertFalse(result.passed)
        self.assertIn("not verified", result.reason)
        self.assertIn("API key", result.reason)

    def test_chatgpt_login_command_result_rejects_status_command_failure(self) -> None:
        result = verify_chatgpt_login_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "codex", "login", "status"),
            returncode=1,
            stderr="Not logged in\n",
        )

        self.assertFalse(result.passed)
        self.assertIn("exit 1", result.reason)
        self.assertIn("Not logged in", result.reason)

    def test_verify_chatgpt_login_status_runs_remote_login_status_probe(self) -> None:
        completed = CompletedProcess(
            args=["ssh", "AILAB-jimin", "codex", "login", "status"],
            returncode=0,
            stdout="Logged in using ChatGPT\n",
            stderr="",
        )

        with patch("sar_copilot.remote_env.subprocess.run", return_value=completed) as run:
            result = verify_chatgpt_login_status(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(
            result.command, ("ssh", "AILAB-jimin", "codex", "login", "status")
        )
        run.assert_called_once_with(
            ["ssh", "AILAB-jimin", "codex", "login", "status"],
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_python_backend_command_result_passes_with_supported_python_and_import(
        self,
    ) -> None:
        result = verify_python_backend_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 backend probe"),
            returncode=0,
            stdout="Python 3.10.12\nsar_copilot backend import ok\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.python_version, (3, 10, 12))
        self.assertTrue(result.import_verified)
        self.assertIn("Python backend runtime verified", result.reason)

    def test_python_backend_command_result_rejects_old_python(self) -> None:
        result = verify_python_backend_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 backend probe"),
            returncode=0,
            stdout="Python 3.9.18\nsar_copilot backend import ok\n",
        )

        self.assertFalse(result.passed)
        self.assertEqual(result.python_version, (3, 9, 18))
        self.assertIn("not verified", result.reason)
        self.assertIn("Python 3.9.18", result.reason)

    def test_python_backend_command_result_rejects_failed_import(self) -> None:
        result = verify_python_backend_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 backend probe"),
            returncode=1,
            stderr="ModuleNotFoundError: No module named 'sar_copilot'\n",
        )

        self.assertFalse(result.passed)
        self.assertIsNone(result.python_version)
        self.assertFalse(result.import_verified)
        self.assertIn("ModuleNotFoundError", result.reason)

    def test_verify_python_backend_runtime_runs_remote_import_probe(self) -> None:
        completed = CompletedProcess(
            args=["ssh", "AILAB-jimin", "cd ~/Codex/Project-2 && python3 -c ..."],
            returncode=0,
            stdout="Python 3.10.12\nsar_copilot backend import ok\n",
            stderr="",
        )

        with patch("sar_copilot.remote_env.subprocess.run", return_value=completed) as run:
            result = verify_python_backend_runtime(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.command[0:2], ("ssh", "AILAB-jimin"))
        self.assertIn("cd ~/Codex/Project-2 && python3 -c", result.command[2])
        self.assertIn("import sar_copilot", result.command[2])
        run.assert_called_once_with(
            list(result.command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_web_ui_runtime_command_result_passes_with_panel_markers(self) -> None:
        result = verify_web_ui_runtime_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "node web ui probe"),
            returncode=0,
            stdout=(
                "node 20.11.1\n"
                "Local: http://localhost:5173\n"
                "camera panel ready\n"
                "incident map panel ready\n"
            ),
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.node_version, (20, 11, 1))
        self.assertEqual(result.detected_url, "http://localhost:5173")
        self.assertTrue(result.panels_verified)
        self.assertIn("web UI runtime verified", result.reason)

    def test_web_ui_runtime_command_result_rejects_missing_panel_marker(self) -> None:
        result = verify_web_ui_runtime_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "node web ui probe"),
            returncode=0,
            stdout=(
                "node 20.11.1\n"
                "Local: http://localhost:5173\n"
                "camera panel ready\n"
            ),
        )

        self.assertFalse(result.passed)
        self.assertFalse(result.panels_verified)
        self.assertIn("web UI runtime not verified", result.reason)

    def test_web_ui_runtime_command_result_rejects_startup_failure(self) -> None:
        result = verify_web_ui_runtime_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "node web ui probe"),
            returncode=127,
            stderr="node: command not found\n",
        )

        self.assertFalse(result.passed)
        self.assertIsNone(result.node_version)
        self.assertIsNone(result.detected_url)
        self.assertIn("exit 127", result.reason)
        self.assertIn("command not found", result.reason)

    def test_verify_web_ui_runtime_runs_remote_node_probe(self) -> None:
        completed = CompletedProcess(
            args=["ssh", "AILAB-jimin", "cd ~/Codex/Project-2 && node -e ..."],
            returncode=0,
            stdout=(
                "node 20.11.1\n"
                "Local: http://localhost:5173\n"
                "camera panel ready\n"
                "incident map panel ready\n"
            ),
            stderr="",
        )

        with patch("sar_copilot.remote_env.subprocess.run", return_value=completed) as run:
            result = verify_web_ui_runtime(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.command[0:2], ("ssh", "AILAB-jimin"))
        self.assertIn("cd ~/Codex/Project-2 && node -e", result.command[2])
        self.assertIn("camera panel ready", result.command[2])
        self.assertIn("incident map panel ready", result.command[2])
        run.assert_called_once_with(
            list(result.command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_project_test_command_result_passes_with_collected_tests(self) -> None:
        result = verify_project_test_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 -m unittest discover -s tests"),
            returncode=0,
            stderr=".\n----------------------------------------------------------------------\nRan 1 test in 0.001s\n\nOK\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.collected_test_count, 1)
        self.assertIn("project test command runnable", result.reason)

    def test_project_test_command_result_accepts_pytest_collected_items_format(
        self,
    ) -> None:
        result = verify_project_test_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 -m pytest --collect-only -q"),
            returncode=0,
            stdout="collected 22 items\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.collected_test_count, 22)

    def test_project_test_command_result_rejects_missing_pytest(self) -> None:
        result = verify_project_test_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 -m unittest discover -s tests"),
            returncode=1,
            stderr="ModuleNotFoundError: No module named 'tests'\n",
        )

        self.assertFalse(result.passed)
        self.assertIsNone(result.collected_test_count)
        self.assertIn("exit 1", result.reason)
        self.assertIn("ModuleNotFoundError", result.reason)

    def test_project_test_command_result_rejects_zero_collected_tests(self) -> None:
        result = verify_project_test_command_result(
            host="AILAB-jimin",
            command=("ssh", "AILAB-jimin", "python3 -m unittest discover -s tests"),
            returncode=0,
            stderr="----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nOK\n",
        )

        self.assertFalse(result.passed)
        self.assertEqual(result.collected_test_count, 0)
        self.assertIn("project test command not runnable", result.reason)

    def test_verify_project_test_command_availability_runs_remote_pytest_probe(
        self,
    ) -> None:
        completed = CompletedProcess(
            args=[
                "ssh",
                "AILAB-jimin",
                "cd ~/Codex/Project-2 && python3 -m unittest discover -s tests",
            ],
            returncode=0,
            stdout="",
            stderr=".....................\n----------------------------------------------------------------------\nRan 21 tests in 0.030s\n\nOK\n",
        )

        with patch("sar_copilot.remote_env.subprocess.run", return_value=completed) as run:
            result = verify_project_test_command_availability(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.command[0:2], ("ssh", "AILAB-jimin"))
        self.assertEqual(
            result.command[2],
            "cd ~/Codex/Project-2 && python3 -m unittest discover -s tests",
        )
        run.assert_called_once_with(
            list(result.command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_executable_probe_result_passes_with_lookup_and_version_output(self) -> None:
        result = verify_executable_probe_result(
            host="AILAB-jimin",
            executable_label="PX4 SITL",
            lookup_command=("ssh", "AILAB-jimin", "command -v px4"),
            lookup_returncode=0,
            lookup_stdout="/usr/local/bin/px4\n",
            version_command=("ssh", "AILAB-jimin", "px4 --version"),
            version_returncode=0,
            version_stdout="PX4 v1.14.0\n",
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.lookup_output, "/usr/local/bin/px4")
        self.assertEqual(result.version_output, "PX4 v1.14.0")
        self.assertIn("PX4 SITL executable verified", result.reason)

    def test_executable_probe_result_rejects_missing_lookup(self) -> None:
        result = verify_executable_probe_result(
            host="AILAB-jimin",
            executable_label="Gazebo",
            lookup_command=("ssh", "AILAB-jimin", "command -v gz"),
            lookup_returncode=127,
            lookup_stderr="gz: not found\n",
            version_command=("ssh", "AILAB-jimin", "gz --version"),
            version_returncode=127,
            version_stderr="gz: not found\n",
        )

        self.assertFalse(result.passed)
        self.assertIn("Gazebo executable not found", result.reason)
        self.assertIn("exit 127", result.reason)

    def test_executable_probe_result_rejects_failed_version_probe(self) -> None:
        result = verify_executable_probe_result(
            host="AILAB-jimin",
            executable_label="PX4 SITL",
            lookup_command=("ssh", "AILAB-jimin", "command -v px4"),
            lookup_returncode=0,
            lookup_stdout="/usr/local/bin/px4\n",
            version_command=("ssh", "AILAB-jimin", "px4 --version"),
            version_returncode=2,
            version_stderr="unknown option --version\n",
        )

        self.assertFalse(result.passed)
        self.assertIn("PX4 SITL version probe failed", result.reason)
        self.assertIn("unknown option", result.reason)

    def test_verify_px4_sitl_executable_runs_lookup_and_version_probes(self) -> None:
        completed_lookup = CompletedProcess(
            args=["ssh", "AILAB-jimin", "command -v px4"],
            returncode=0,
            stdout="/usr/local/bin/px4\n",
            stderr="",
        )
        completed_version = CompletedProcess(
            args=["ssh", "AILAB-jimin", "px4 --version"],
            returncode=0,
            stdout="PX4 v1.14.0\n",
            stderr="",
        )

        with patch(
            "sar_copilot.remote_env.subprocess.run",
            side_effect=[completed_lookup, completed_version],
        ) as run:
            result = verify_px4_sitl_executable(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.lookup_command, ("ssh", "AILAB-jimin", "command -v px4"))
        self.assertEqual(result.version_command, ("ssh", "AILAB-jimin", "px4 --version"))
        self.assertEqual(run.call_count, 2)
        run.assert_any_call(
            list(result.lookup_command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )
        run.assert_any_call(
            list(result.version_command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_verify_gazebo_executable_runs_lookup_and_version_probes(self) -> None:
        completed_lookup = CompletedProcess(
            args=["ssh", "AILAB-jimin", "command -v gz"],
            returncode=0,
            stdout="/usr/bin/gz\n",
            stderr="",
        )
        completed_version = CompletedProcess(
            args=["ssh", "AILAB-jimin", "gz --version"],
            returncode=0,
            stdout="Gazebo Sim, version 8.6.0\n",
            stderr="",
        )

        with patch(
            "sar_copilot.remote_env.subprocess.run",
            side_effect=[completed_lookup, completed_version],
        ) as run:
            result = verify_gazebo_executable(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.lookup_command, ("ssh", "AILAB-jimin", "command -v gz"))
        self.assertEqual(result.version_command, ("ssh", "AILAB-jimin", "gz --version"))
        self.assertEqual(run.call_count, 2)
        run.assert_any_call(
            list(result.lookup_command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )
        run.assert_any_call(
            list(result.version_command),
            check=False,
            capture_output=True,
            text=True,
            timeout=7,
        )

    def test_startup_readiness_probe_result_passes_with_ready_stdout(self) -> None:
        result = verify_startup_readiness_probe_result(
            host="AILAB-jimin",
            process_label="PX4 SITL",
            command=("ssh", "AILAB-jimin", "make px4_sitl gz_x500"),
            returncode=0,
            stdout="PX4 starting\nCommander initialized\n",
            ready_markers=("commander initialized",),
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.matched_ready_markers, ("commander initialized",))
        self.assertIn("PX4 SITL startup ready", result.reason)

    def test_startup_readiness_probe_result_uses_stderr_ready_output(self) -> None:
        result = verify_startup_readiness_probe_result(
            host="AILAB-jimin",
            process_label="Gazebo",
            command=("ssh", "AILAB-jimin", "gz sim -s -r empty.sdf"),
            returncode=0,
            stderr="Gazebo Sim Server\nServing world [empty]\n",
            ready_markers=("serving world",),
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.matched_ready_markers, ("serving world",))

    def test_startup_readiness_probe_result_rejects_failed_exit_code(self) -> None:
        result = verify_startup_readiness_probe_result(
            host="AILAB-jimin",
            process_label="PX4 SITL",
            command=("ssh", "AILAB-jimin", "make px4_sitl gz_x500"),
            returncode=2,
            stdout="PX4 starting\n",
            stderr="make: *** [px4_sitl] Error 2\n",
            ready_markers=("px4 starting",),
        )

        self.assertFalse(result.passed)
        self.assertIn("exit 2", result.reason)
        self.assertIn("Error 2", result.reason)

    def test_startup_readiness_probe_result_rejects_missing_ready_marker(self) -> None:
        result = verify_startup_readiness_probe_result(
            host="AILAB-jimin",
            process_label="Gazebo",
            command=("ssh", "AILAB-jimin", "gz sim -s -r empty.sdf"),
            returncode=0,
            stdout="loading plugins\n",
            ready_markers=("serving world",),
        )

        self.assertFalse(result.passed)
        self.assertEqual(result.matched_ready_markers, ())
        self.assertIn("startup not ready", result.reason)

    def test_verify_px4_sitl_startup_readiness_starts_bounded_remote_process(
        self,
    ) -> None:
        process = Mock()
        process.communicate.return_value = (
            "PX4 starting\nStartup script returned successfully\n",
            "",
        )
        process.returncode = 0

        with patch(
            "sar_copilot.remote_env.subprocess.Popen",
            return_value=process,
        ) as popen:
            result = verify_px4_sitl_startup_readiness(timeout_seconds=7)

        self.assertTrue(result.passed)
        self.assertEqual(result.command[0:2], ("ssh", "AILAB-jimin"))
        self.assertEqual(
            result.command[2],
            "cd ~/PX4-Autopilot && timeout 7s make px4_sitl gz_x500",
        )
        popen.assert_called_once_with(
            list(result.command),
            stdout=-1,
            stderr=-1,
            text=True,
        )
        process.communicate.assert_called_once_with(timeout=12)

    def test_verify_gazebo_startup_readiness_starts_bounded_remote_process(
        self,
    ) -> None:
        process = Mock()
        process.communicate.return_value = ("Serving world [empty]\n", "")
        process.returncode = 0

        with patch(
            "sar_copilot.remote_env.subprocess.Popen",
            return_value=process,
        ) as popen:
            result = verify_gazebo_startup_readiness(timeout_seconds=5)

        self.assertTrue(result.passed)
        self.assertEqual(result.command[0:2], ("ssh", "AILAB-jimin"))
        self.assertEqual(
            result.command[2],
            "cd ~/PX4-Autopilot && timeout 5s gz sim -s -r empty.sdf",
        )
        popen.assert_called_once_with(
            list(result.command),
            stdout=-1,
            stderr=-1,
            text=True,
        )
        process.communicate.assert_called_once_with(timeout=10)

    def test_startup_readiness_timeout_kills_process_and_reports_output(self) -> None:
        process = Mock()
        process.communicate.side_effect = [
            TimeoutExpired(
                cmd=["ssh", "AILAB-jimin", "launch"],
                timeout=10,
                output="PX4 starting\n",
                stderr="waiting for simulator\n",
            ),
            ("", "still waiting\n"),
        ]
        process.returncode = None

        with patch(
            "sar_copilot.remote_env.subprocess.Popen",
            return_value=process,
        ):
            result = verify_px4_sitl_startup_readiness(timeout_seconds=5)

        self.assertFalse(result.passed)
        self.assertTrue(result.timed_out)
        self.assertIn("PX4 starting", result.output)
        self.assertIn("still waiting", result.output)
        self.assertIn("startup timed out", result.reason)
        process.kill.assert_called_once_with()
        self.assertEqual(process.communicate.call_count, 2)


if __name__ == "__main__":
    unittest.main()
