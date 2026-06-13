import unittest
from dataclasses import dataclass
from unittest.mock import Mock

from sar_copilot.verifier_runner import (
    ConfiguredVerifier,
    run_configured_verifiers,
)


@dataclass(frozen=True)
class MockVerifierOutcome:
    passed: bool
    reason: str


class VerifierRunnerTest(unittest.TestCase):
    def test_runner_invokes_all_configured_verifiers_and_aggregates_failures(
        self,
    ) -> None:
        simulation_verifier = Mock(
            return_value=MockVerifierOutcome(
                passed=True,
                reason="simulation stack ready",
            ),
        )
        mission_interface_verifier = Mock(
            return_value=MockVerifierOutcome(
                passed=False,
                reason="MAVLink mission interface not ready",
            ),
        )

        report = run_configured_verifiers(
            (
                ConfiguredVerifier(
                    name="simulation_stack",
                    run=simulation_verifier,
                ),
                ConfiguredVerifier(
                    name="mission_interface",
                    run=mission_interface_verifier,
                ),
            ),
        )

        simulation_verifier.assert_called_once_with()
        mission_interface_verifier.assert_called_once_with()
        self.assertFalse(report.passed)
        self.assertEqual(report.status, "FAIL")
        self.assertTrue(report.failure_indicated)
        self.assertEqual(report.passed_count, 1)
        self.assertEqual(report.failed_count, 1)
        self.assertEqual(report.failed_verifier_names, ("mission_interface",))
        self.assertEqual(
            report.to_dict(),
            {
                "passed": False,
                "status": "FAIL",
                "failure_indicated": True,
                "passed_count": 1,
                "failed_count": 1,
                "failed_verifier_names": ["mission_interface"],
                "results": [
                    {
                        "name": "simulation_stack",
                        "passed": True,
                        "reason": "simulation stack ready",
                    },
                    {
                        "name": "mission_interface",
                        "passed": False,
                        "reason": "MAVLink mission interface not ready",
                    },
                ],
            },
        )
        self.assertEqual(
            report.to_summary_text(),
            "\n".join(
                (
                    "verifier_status=FAIL",
                    "verifiers_total=2",
                    "verifiers_passed=1",
                    "verifiers_failed=1",
                    "failed_verifiers=mission_interface",
                    "simulation_stack=PASS: simulation stack ready",
                    "mission_interface=FAIL: MAVLink mission interface not ready",
                ),
            ),
        )

    def test_runner_reports_deterministic_pass_summary(self) -> None:
        simulation_verifier = Mock(
            return_value=MockVerifierOutcome(
                passed=True,
                reason="simulation stack ready",
            ),
        )
        mission_interface_verifier = Mock(
            return_value=MockVerifierOutcome(
                passed=True,
                reason="MAVLink mission interface ready",
            ),
        )

        report = run_configured_verifiers(
            (
                ConfiguredVerifier(
                    name="simulation_stack",
                    run=simulation_verifier,
                ),
                ConfiguredVerifier(
                    name="mission_interface",
                    run=mission_interface_verifier,
                ),
            ),
        )

        self.assertTrue(report.passed)
        self.assertEqual(report.status, "PASS")
        self.assertFalse(report.failure_indicated)
        self.assertEqual(report.passed_count, 2)
        self.assertEqual(report.failed_count, 0)
        self.assertEqual(report.failed_verifier_names, ())
        self.assertEqual(
            report.to_summary_text(),
            "\n".join(
                (
                    "verifier_status=PASS",
                    "verifiers_total=2",
                    "verifiers_passed=2",
                    "verifiers_failed=0",
                    "simulation_stack=PASS: simulation stack ready",
                    "mission_interface=PASS: MAVLink mission interface ready",
                ),
            ),
        )


if __name__ == "__main__":
    unittest.main()
