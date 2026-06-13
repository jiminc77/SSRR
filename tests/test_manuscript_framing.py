import re
import unittest
from pathlib import Path

from src.manuscript_lint import (
    extract_markdown_section,
    lint_manuscript_scope_boundary,
)


MANUSCRIPT_PATH = Path(__file__).resolve().parents[1] / "paper" / "manuscript.md"


class ManuscriptFramingTests(unittest.TestCase):
    def test_manuscript_frames_contribution_as_testable_simulation_systems_prototype(
        self,
    ) -> None:
        manuscript = MANUSCRIPT_PATH.read_text(encoding="utf-8")

        self.assertRegex(
            manuscript,
            re.compile(
                r"contributes?\s+a\s+simulation-based\s+systems\s+prototype",
                re.IGNORECASE,
            ),
        )
        self.assertRegex(manuscript, re.compile(r"\btestable\b", re.IGNORECASE))
        self.assertIn("PX4 SITL/Gazebo", manuscript)
        self.assertIn("Observation Contracts", manuscript)

    def test_manuscript_marks_real_drone_validation_out_of_scope(self) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Scope Boundary",
        )
        self.assertIsNotNone(section)

        self.assertRegex(
            section,
            re.compile(
                r"real-drone\s+validation\s+is\s+explicitly\s+out\s+of\s+scope",
                re.IGNORECASE,
            ),
        )

    def test_manuscript_marks_formal_user_study_out_of_scope(self) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Scope Boundary",
        )
        self.assertIsNotNone(section)

        self.assertRegex(
            section,
            re.compile(
                r"formal\s+participant-based\s+user\s+study\s+is\s+out\s+of\s+scope",
                re.IGNORECASE,
            ),
        )

    def test_manuscript_marks_general_purpose_drone_assistance_out_of_scope(
        self,
    ) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Scope Boundary",
        )
        self.assertIsNotNone(section)

        self.assertRegex(
            section,
            re.compile(
                r"broad\s+general-purpose\s+drone\s+assistance\s+is\s+explicitly\s+out\s+of\s+scope",
                re.IGNORECASE,
            ),
        )
        self.assertRegex(
            section,
            re.compile(
                r"only\s+the\s+fixed\s+SAR\s+reconnaissance\s+command\s+set",
                re.IGNORECASE,
            ),
        )

    def test_manuscript_marks_real_cv_building_detection_out_of_scope(self) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Scope Boundary",
        )
        self.assertIsNotNone(section)

        self.assertRegex(
            section,
            re.compile(
                r"real\s+CV\s+building\s+detection\s+is\s+out\s+of\s+scope",
                re.IGNORECASE,
            ),
        )
        self.assertRegex(
            section,
            re.compile(
                r"building\s+candidates\s+come\s+from\s+simulator\s+semantic\s+or\s+world-model\s+ground\s+truth",
                re.IGNORECASE,
            ),
        )

    def test_manuscript_marks_full_gcs_replacement_out_of_scope(self) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Scope Boundary",
        )
        self.assertIsNotNone(section)

        self.assertRegex(
            section,
            re.compile(
                r"full\s+GCS\s+replacement\s+is\s+explicitly\s+out\s+of\s+scope",
                re.IGNORECASE,
            ),
        )
        self.assertRegex(
            section,
            re.compile(
                r"not\s+a\s+replacement\s+for\s+ground\s+control\s+station\s+functions",
                re.IGNORECASE,
            ),
        )

    def test_manuscript_scope_boundary_section_passes_lint(self) -> None:
        result = lint_manuscript_scope_boundary(MANUSCRIPT_PATH)

        self.assertTrue(result.passed)
        self.assertIsNotNone(result.scope_boundary_section)
        self.assertEqual((), result.missing_scope_requirements)

    def test_manuscript_evaluation_evidence_section_is_simulation_only(self) -> None:
        section = extract_markdown_section(
            MANUSCRIPT_PATH.read_text(encoding="utf-8"),
            "Evaluation Evidence",
        )
        self.assertIsNotNone(section)

        self.assertIn("four supported commands", section)
        self.assertIn("Observation Contract", section)
        self.assertIn("deterministic safety-check", section)
        self.assertIn("PX4 SITL/Gazebo", section)
        self.assertIn("MAV_MISSION_ACCEPTED", section)
        self.assertIn("GLOBAL_POSITION_INT", section)
        self.assertRegex(section, re.compile(r"simulation-only", re.IGNORECASE))
        self.assertRegex(section, re.compile(r"do not claim real-drone validation", re.IGNORECASE))
        self.assertRegex(section, re.compile(r"participant user study", re.IGNORECASE))

    def test_scope_lint_rejects_missing_scope_boundary_section(self) -> None:
        manuscript = "## Contribution Framing\n\nreal-drone validation is explicitly out of scope."

        section = extract_markdown_section(manuscript, "Scope Boundary")

        self.assertIsNone(section)


if __name__ == "__main__":
    unittest.main()
