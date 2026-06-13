from dataclasses import dataclass
from pathlib import Path
import re
import sys


SCOPE_BOUNDARY_HEADING = "Scope Boundary"
REQUIRED_SCOPE_PATTERNS = {
    "simulation_scope": re.compile(
        r"simulation-based\s+prototype\s+validation\s+and\s+systems-paper\s+evidence",
        re.IGNORECASE,
    ),
    "real_drone_exclusion": re.compile(
        r"real-drone\s+validation\s+is\s+explicitly\s+out\s+of\s+scope",
        re.IGNORECASE,
    ),
    "formal_user_study_exclusion": re.compile(
        r"formal\s+participant-based\s+user\s+study\s+is\s+out\s+of\s+scope",
        re.IGNORECASE,
    ),
    "general_purpose_assistance_exclusion": re.compile(
        r"broad\s+general-purpose\s+drone\s+assistance\s+is\s+explicitly\s+out\s+of\s+scope",
        re.IGNORECASE,
    ),
    "real_cv_exclusion": re.compile(
        r"real\s+CV\s+building\s+detection\s+is\s+out\s+of\s+scope",
        re.IGNORECASE,
    ),
    "full_gcs_replacement_exclusion": re.compile(
        r"full\s+GCS\s+replacement\s+is\s+explicitly\s+out\s+of\s+scope",
        re.IGNORECASE,
    ),
    "world_model_candidates": re.compile(
        r"building\s+candidates\s+come\s+from\s+simulator\s+semantic\s+or\s+world-model\s+ground\s+truth",
        re.IGNORECASE,
    ),
}


@dataclass(frozen=True)
class ManuscriptLintResult:
    scope_boundary_section: str | None
    missing_scope_requirements: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return self.scope_boundary_section is not None and not self.missing_scope_requirements


def extract_markdown_section(markdown_text: str, heading: str) -> str | None:
    heading_pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    match = heading_pattern.search(markdown_text)
    if match is None:
        return None

    next_heading = re.search(r"^##\s+", markdown_text[match.end() :], re.MULTILINE)
    section_end = match.end() + next_heading.start() if next_heading else len(markdown_text)
    return markdown_text[match.end() : section_end].strip()


def lint_manuscript_scope_boundary(path: str | Path = "paper/manuscript.md") -> ManuscriptLintResult:
    manuscript = Path(path).read_text(encoding="utf-8")
    section = extract_markdown_section(manuscript, SCOPE_BOUNDARY_HEADING)
    if section is None:
        return ManuscriptLintResult(None, tuple(REQUIRED_SCOPE_PATTERNS))

    missing = tuple(
        requirement
        for requirement, pattern in REQUIRED_SCOPE_PATTERNS.items()
        if pattern.search(section) is None
    )
    return ManuscriptLintResult(section, missing)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    path = args[0] if args else "paper/manuscript.md"
    result = lint_manuscript_scope_boundary(path)
    if result.passed:
        print("manuscript scope boundary lint passed")
        return 0

    missing = ", ".join(result.missing_scope_requirements)
    if result.scope_boundary_section is None:
        print(f"manuscript scope boundary lint failed: missing {SCOPE_BOUNDARY_HEADING} section")
    else:
        print(f"manuscript scope boundary lint failed: missing {missing}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
