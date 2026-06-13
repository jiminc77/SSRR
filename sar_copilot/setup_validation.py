"""Single command for validating prototype setup readiness."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from typing import TextIO

from sar_copilot.mission_interface_verifier import (
    DEFAULT_MAVLINK_TCP_ENDPOINT,
    verify_mavlink_mission_interface,
)
from sar_copilot.remote_env import EXPECTED_REMOTE_HOST
from sar_copilot.simulation_stack_verifier import verify_simulation_stack_readiness
from sar_copilot.verifier_runner import (
    ConfiguredVerifier,
    VerifierRunReport,
    run_configured_verifiers,
)


ReporterCallable = Callable[[VerifierRunReport], str]


def render_setup_validation_report(report: VerifierRunReport) -> str:
    """Render setup validation output for CLI logs and scripted checks."""

    return report.to_summary_text()


def build_setup_validation_verifiers(
    *,
    host: str = EXPECTED_REMOTE_HOST,
    mavlink_endpoint: str = DEFAULT_MAVLINK_TCP_ENDPOINT,
    simulation_timeout_seconds: int = 30,
    mavlink_timeout_seconds: float = 2.0,
) -> tuple[ConfiguredVerifier, ...]:
    """Build the configured verifier set for the setup validation command."""

    return (
        ConfiguredVerifier(
            name="simulation_stack",
            run=lambda: verify_simulation_stack_readiness(
                host=host,
                timeout_seconds=simulation_timeout_seconds,
            ),
        ),
        ConfiguredVerifier(
            name="mission_interface",
            run=lambda: verify_mavlink_mission_interface(
                endpoint_uri=mavlink_endpoint,
                timeout_seconds=mavlink_timeout_seconds,
            ),
        ),
    )


def run_setup_validation_command(
    *,
    verifiers: tuple[ConfiguredVerifier, ...],
    output: TextIO | None = None,
    runner: Callable[[tuple[ConfiguredVerifier, ...]], VerifierRunReport] = run_configured_verifiers,
    reporter: ReporterCallable = render_setup_validation_report,
) -> int:
    """Run setup verifiers, print the report, and return a shell exit code."""

    report = runner(verifiers)
    if output is None:
        output = sys.stdout
    print(reporter(report), file=output)
    return 0 if report.passed else 1


def main(argv: Sequence[str] | None = None, *, output: TextIO | None = None) -> int:
    """CLI entrypoint for the setup validation command."""

    parser = argparse.ArgumentParser(
        prog="sar-copilot-validate-setup",
        description="Validate SAR copilot PX4/Gazebo and MAVLink setup readiness.",
    )
    parser.add_argument("--host", default=EXPECTED_REMOTE_HOST)
    parser.add_argument("--mavlink-endpoint", default=DEFAULT_MAVLINK_TCP_ENDPOINT)
    parser.add_argument("--simulation-timeout-seconds", type=int, default=30)
    parser.add_argument("--mavlink-timeout-seconds", type=float, default=2.0)
    args = parser.parse_args(argv)

    return run_setup_validation_command(
        verifiers=build_setup_validation_verifiers(
            host=args.host,
            mavlink_endpoint=args.mavlink_endpoint,
            simulation_timeout_seconds=args.simulation_timeout_seconds,
            mavlink_timeout_seconds=args.mavlink_timeout_seconds,
        ),
        output=output,
    )


if __name__ == "__main__":
    raise SystemExit(main())
