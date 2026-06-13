import io
import unittest
from dataclasses import dataclass
from unittest.mock import patch

from sar_copilot import setup_validation
from sar_copilot.setup_validation import run_setup_validation_command
from sar_copilot.verifier_runner import ConfiguredVerifier


@dataclass(frozen=True)
class MockVerifierOutcome:
    passed: bool
    reason: str


class SetupValidationCommandTest(unittest.TestCase):
    def test_command_wires_runner_and_reporter_for_mocked_verifier_passes(self) -> None:
        output = io.StringIO()

        exit_code = run_setup_validation_command(
            verifiers=(
                ConfiguredVerifier(
                    name="simulation_stack",
                    run=lambda: MockVerifierOutcome(
                        passed=True,
                        reason="PX4 SITL and Gazebo setup ready",
                    ),
                ),
                ConfiguredVerifier(
                    name="mission_interface",
                    run=lambda: MockVerifierOutcome(
                        passed=True,
                        reason="MAVLink mission interface ready",
                    ),
                ),
            ),
            output=output,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            output.getvalue(),
            "\n".join(
                (
                    "verifier_status=PASS",
                    "verifiers_total=2",
                    "verifiers_passed=2",
                    "verifiers_failed=0",
                    "simulation_stack=PASS: PX4 SITL and Gazebo setup ready",
                    "mission_interface=PASS: MAVLink mission interface ready",
                    "",
                ),
            ),
        )

    def test_command_returns_failure_when_mocked_verifier_fails(self) -> None:
        output = io.StringIO()

        exit_code = run_setup_validation_command(
            verifiers=(
                ConfiguredVerifier(
                    name="simulation_stack",
                    run=lambda: MockVerifierOutcome(
                        passed=True,
                        reason="PX4 SITL and Gazebo setup ready",
                    ),
                ),
                ConfiguredVerifier(
                    name="mission_interface",
                    run=lambda: MockVerifierOutcome(
                        passed=False,
                        reason="MAVLink mission interface unavailable",
                    ),
                ),
            ),
            output=output,
        )

        self.assertEqual(exit_code, 1)
        self.assertIn("verifier_status=FAIL\n", output.getvalue())
        self.assertIn("failed_verifiers=mission_interface\n", output.getvalue())
        self.assertIn(
            "mission_interface=FAIL: MAVLink mission interface unavailable\n",
            output.getvalue(),
        )

    def test_main_builds_default_setup_verifiers_from_cli_args(self) -> None:
        output = io.StringIO()
        simulation_outcome = MockVerifierOutcome(
            passed=True,
            reason="simulation stack ready",
        )
        mission_interface_outcome = MockVerifierOutcome(
            passed=True,
            reason="MAVLink endpoint ready",
        )

        with (
            patch.object(
                setup_validation,
                "verify_simulation_stack_readiness",
                return_value=simulation_outcome,
            ) as simulation_verifier,
            patch.object(
                setup_validation,
                "verify_mavlink_mission_interface",
                return_value=mission_interface_outcome,
            ) as mission_interface_verifier,
        ):
            exit_code = setup_validation.main(
                [
                    "--host",
                    "AILAB-jimin",
                    "--mavlink-endpoint",
                    "tcp://127.0.0.1:5760",
                    "--simulation-timeout-seconds",
                    "12",
                    "--mavlink-timeout-seconds",
                    "1.5",
                ],
                output=output,
            )

        self.assertEqual(exit_code, 0)
        simulation_verifier.assert_called_once_with(
            host="AILAB-jimin",
            timeout_seconds=12,
        )
        mission_interface_verifier.assert_called_once_with(
            endpoint_uri="tcp://127.0.0.1:5760",
            timeout_seconds=1.5,
        )
        self.assertIn("verifier_status=PASS\n", output.getvalue())


if __name__ == "__main__":
    unittest.main()
