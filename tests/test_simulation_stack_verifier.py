import unittest
from unittest.mock import patch

from sar_copilot.remote_env import (
    verify_executable_probe_result,
    verify_startup_readiness_probe_result,
)
from sar_copilot.simulation_stack_verifier import (
    build_simulation_stack_readiness_report,
    verify_simulation_stack_readiness,
)


class SimulationStackVerifierTest(unittest.TestCase):
    def test_readiness_report_passes_when_installation_and_startup_probes_pass(
        self,
    ) -> None:
        report = build_simulation_stack_readiness_report(
            host="AILAB-jimin",
            px4_installation=_passing_executable("PX4 SITL", "px4", "PX4 v1.14.0"),
            gazebo_installation=_passing_executable("Gazebo", "gz", "Gazebo Sim 8.6.0"),
            px4_startup=_passing_startup("PX4 SITL", "px4 starting"),
            gazebo_startup=_passing_startup("Gazebo", "serving world"),
        )

        self.assertTrue(report.passed)
        self.assertTrue(report.installation_ready)
        self.assertTrue(report.startup_ready)
        self.assertEqual(report.failed_probe_names, ())
        self.assertEqual(
            [probe.name for probe in report.probes],
            [
                "px4_sitl_executable",
                "gazebo_executable",
                "px4_sitl_startup",
                "gazebo_startup",
            ],
        )

        serialized = report.to_dict()
        self.assertEqual(serialized["host"], "AILAB-jimin")
        self.assertTrue(serialized["passed"])
        self.assertEqual(serialized["failed_probe_names"], [])
        self.assertEqual(len(serialized["probes"]), 4)

    def test_readiness_report_lists_failed_installation_and_startup_probes(
        self,
    ) -> None:
        report = build_simulation_stack_readiness_report(
            host="AILAB-jimin",
            px4_installation=_passing_executable("PX4 SITL", "px4", "PX4 v1.14.0"),
            gazebo_installation=_missing_executable("Gazebo", "gz"),
            px4_startup=_passing_startup("PX4 SITL", "px4 starting"),
            gazebo_startup=_failed_startup("Gazebo", "loading plugins"),
        )

        self.assertFalse(report.passed)
        self.assertFalse(report.installation_ready)
        self.assertFalse(report.startup_ready)
        self.assertEqual(
            report.failed_probe_names,
            ("gazebo_executable", "gazebo_startup"),
        )

        serialized = report.to_dict()
        self.assertFalse(serialized["passed"])
        self.assertEqual(
            serialized["failed_probe_names"],
            ["gazebo_executable", "gazebo_startup"],
        )
        self.assertIn("Gazebo executable not found", report.probes[1].reason)
        self.assertIn("Gazebo startup not ready", report.probes[3].reason)

    def test_verify_simulation_stack_readiness_runs_all_required_probes(self) -> None:
        px4_installation = _passing_executable("PX4 SITL", "px4", "PX4 v1.14.0")
        gazebo_installation = _passing_executable("Gazebo", "gz", "Gazebo Sim 8.6.0")
        px4_startup = _passing_startup("PX4 SITL", "px4 starting")
        gazebo_startup = _passing_startup("Gazebo", "serving world")

        with (
            patch(
                "sar_copilot.simulation_stack_verifier.verify_px4_sitl_executable",
                return_value=px4_installation,
            ) as px4_install,
            patch(
                "sar_copilot.simulation_stack_verifier.verify_gazebo_executable",
                return_value=gazebo_installation,
            ) as gazebo_install,
            patch(
                "sar_copilot.simulation_stack_verifier.verify_px4_sitl_startup_readiness",
                return_value=px4_startup,
            ) as px4_start,
            patch(
                "sar_copilot.simulation_stack_verifier.verify_gazebo_startup_readiness",
                return_value=gazebo_startup,
            ) as gazebo_start,
        ):
            report = verify_simulation_stack_readiness(
                host="AILAB-jimin",
                timeout_seconds=9,
            )

        self.assertTrue(report.passed)
        px4_install.assert_called_once_with(host="AILAB-jimin", timeout_seconds=9)
        gazebo_install.assert_called_once_with(host="AILAB-jimin", timeout_seconds=9)
        px4_start.assert_called_once_with(host="AILAB-jimin", timeout_seconds=9)
        gazebo_start.assert_called_once_with(host="AILAB-jimin", timeout_seconds=9)


def _passing_executable(label: str, binary: str, version: str):
    return verify_executable_probe_result(
        host="AILAB-jimin",
        executable_label=label,
        lookup_command=("ssh", "AILAB-jimin", f"command -v {binary}"),
        lookup_returncode=0,
        lookup_stdout=f"/usr/bin/{binary}\n",
        version_command=("ssh", "AILAB-jimin", f"{binary} --version"),
        version_returncode=0,
        version_stdout=f"{version}\n",
    )


def _missing_executable(label: str, binary: str):
    return verify_executable_probe_result(
        host="AILAB-jimin",
        executable_label=label,
        lookup_command=("ssh", "AILAB-jimin", f"command -v {binary}"),
        lookup_returncode=127,
        lookup_stderr=f"{binary}: not found\n",
        version_command=("ssh", "AILAB-jimin", f"{binary} --version"),
        version_returncode=127,
        version_stderr=f"{binary}: not found\n",
    )


def _passing_startup(label: str, ready_marker: str):
    return verify_startup_readiness_probe_result(
        host="AILAB-jimin",
        process_label=label,
        command=("ssh", "AILAB-jimin", f"start {label.lower()}"),
        returncode=0,
        stdout=f"{ready_marker}\n",
        ready_markers=(ready_marker,),
    )


def _failed_startup(label: str, output: str):
    return verify_startup_readiness_probe_result(
        host="AILAB-jimin",
        process_label=label,
        command=("ssh", "AILAB-jimin", f"start {label.lower()}"),
        returncode=0,
        stdout=f"{output}\n",
        ready_markers=("serving world",),
    )


if __name__ == "__main__":
    unittest.main()
