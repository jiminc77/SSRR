"""Aggregate configured prototype verifier outcomes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class VerifierOutcome(Protocol):
    """Minimum result shape expected from a verifier module."""

    passed: bool
    reason: str


VerifierCallable = Callable[[], VerifierOutcome]


@dataclass(frozen=True)
class ConfiguredVerifier:
    """Named verifier entry invoked by the verifier runner."""

    name: str
    run: VerifierCallable


@dataclass(frozen=True)
class VerifierRunResult:
    """Normalized result for one configured verifier."""

    name: str
    passed: bool
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "passed": self.passed,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class VerifierRunReport:
    """Aggregated report across all configured verifier modules."""

    results: tuple[VerifierRunResult, ...]

    @property
    def passed(self) -> bool:
        return bool(self.results) and all(result.passed for result in self.results)

    @property
    def failed_verifier_names(self) -> tuple[str, ...]:
        return tuple(result.name for result in self.results if not result.passed)

    @property
    def status(self) -> str:
        return "PASS" if self.passed else "FAIL"

    @property
    def failure_indicated(self) -> bool:
        return not self.passed

    @property
    def passed_count(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def failed_count(self) -> int:
        return len(self.results) - self.passed_count

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "status": self.status,
            "failure_indicated": self.failure_indicated,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "failed_verifier_names": list(self.failed_verifier_names),
            "results": [result.to_dict() for result in self.results],
        }

    def to_summary_text(self) -> str:
        """Return deterministic pass/fail output for logs and CLI surfaces."""

        lines = [
            f"verifier_status={self.status}",
            f"verifiers_total={len(self.results)}",
            f"verifiers_passed={self.passed_count}",
            f"verifiers_failed={self.failed_count}",
        ]
        if self.failed_verifier_names:
            lines.append(
                "failed_verifiers=" + ",".join(self.failed_verifier_names),
            )
        for result in self.results:
            result_status = "PASS" if result.passed else "FAIL"
            lines.append(f"{result.name}={result_status}: {result.reason}")
        return "\n".join(lines)


def run_configured_verifiers(
    verifiers: tuple[ConfiguredVerifier, ...],
) -> VerifierRunReport:
    """Invoke every configured verifier and aggregate normalized outcomes."""

    return VerifierRunReport(
        results=tuple(
            VerifierRunResult(
                name=verifier.name,
                passed=outcome.passed,
                reason=outcome.reason,
            )
            for verifier in verifiers
            for outcome in (verifier.run(),)
        ),
    )
