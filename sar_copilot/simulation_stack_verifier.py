"""Simulation stack readiness aggregation for PX4 SITL and Gazebo."""

from __future__ import annotations

from dataclasses import dataclass

from sar_copilot.remote_env import (
    EXPECTED_REMOTE_HOST,
    ExecutableProbeVerification,
    StartupReadinessVerification,
    verify_gazebo_executable,
    verify_gazebo_startup_readiness,
    verify_px4_sitl_executable,
    verify_px4_sitl_startup_readiness,
)


@dataclass(frozen=True)
class SimulationStackProbe:
    """Structured readiness entry for one installation or startup probe."""

    name: str
    category: str
    passed: bool
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "category": self.category,
            "passed": self.passed,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class SimulationStackReadinessReport:
    """Aggregated readiness report for the required simulation stack."""

    host: str
    probes: tuple[SimulationStackProbe, ...]

    @property
    def passed(self) -> bool:
        return all(probe.passed for probe in self.probes)

    @property
    def failed_probe_names(self) -> tuple[str, ...]:
        return tuple(probe.name for probe in self.probes if not probe.passed)

    @property
    def installation_ready(self) -> bool:
        return self._category_ready("installation")

    @property
    def startup_ready(self) -> bool:
        return self._category_ready("startup")

    def to_dict(self) -> dict[str, object]:
        return {
            "host": self.host,
            "passed": self.passed,
            "installation_ready": self.installation_ready,
            "startup_ready": self.startup_ready,
            "failed_probe_names": list(self.failed_probe_names),
            "probes": [probe.to_dict() for probe in self.probes],
        }

    def _category_ready(self, category: str) -> bool:
        category_probes = tuple(probe for probe in self.probes if probe.category == category)
        return bool(category_probes) and all(probe.passed for probe in category_probes)


def build_simulation_stack_readiness_report(
    *,
    host: str,
    px4_installation: ExecutableProbeVerification,
    gazebo_installation: ExecutableProbeVerification,
    px4_startup: StartupReadinessVerification,
    gazebo_startup: StartupReadinessVerification,
) -> SimulationStackReadinessReport:
    """Aggregate completed simulation-stack probe results into one report."""

    return SimulationStackReadinessReport(
        host=host,
        probes=(
            _installation_probe("px4_sitl_executable", px4_installation),
            _installation_probe("gazebo_executable", gazebo_installation),
            _startup_probe("px4_sitl_startup", px4_startup),
            _startup_probe("gazebo_startup", gazebo_startup),
        ),
    )


def verify_simulation_stack_readiness(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    timeout_seconds: int = 30,
) -> SimulationStackReadinessReport:
    """Run the required PX4/Gazebo installation and startup probes."""

    return build_simulation_stack_readiness_report(
        host=host,
        px4_installation=verify_px4_sitl_executable(host=host, timeout_seconds=timeout_seconds),
        gazebo_installation=verify_gazebo_executable(host=host, timeout_seconds=timeout_seconds),
        px4_startup=verify_px4_sitl_startup_readiness(
            host=host,
            timeout_seconds=timeout_seconds,
        ),
        gazebo_startup=verify_gazebo_startup_readiness(
            host=host,
            timeout_seconds=timeout_seconds,
        ),
    )


def _installation_probe(
    name: str,
    result: ExecutableProbeVerification,
) -> SimulationStackProbe:
    return SimulationStackProbe(
        name=name,
        category="installation",
        passed=result.passed,
        reason=result.reason,
    )


def _startup_probe(
    name: str,
    result: StartupReadinessVerification,
) -> SimulationStackProbe:
    return SimulationStackProbe(
        name=name,
        category="startup",
        passed=result.passed,
        reason=result.reason,
    )
