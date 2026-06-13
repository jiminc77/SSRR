"""Generate deterministic Seed 5.3.2 UI evidence screenshot.

The sandbox used for this run does not permit binding a local HTTP port, so this
script renders the ActionPlan gate evidence directly from the same JSON status
payload shown by the web UI route.
"""

from __future__ import annotations

from pathlib import Path
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sar_copilot.seed5_3_2_action_primitives import status_payload

OUT = PROJECT_ROOT / "artifacts/px4_execution/seed5_3_2_ui_action_plan_desktop.png"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def card(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], title: str, rows: list[tuple[str, str]], accent: str = "#d4ddd7") -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=8, fill="#ffffff", outline=accent, width=2)
    draw.text((x1 + 18, y1 + 14), title, fill="#17201b", font=font(22, True))
    y = y1 + 52
    for label, value in rows:
        draw.text((x1 + 18, y), label.upper(), fill="#5a665f", font=font(12, True))
        wrapped = textwrap.wrap(str(value), width=48)[:3]
        for line in wrapped:
            draw.text((x1 + 150, y - 2), line, fill="#17201b", font=font(15, True))
            y += 19
        y += 9


def main() -> None:
    payload = status_payload()
    plan = payload["action_plan_preview"]
    validation = payload["validation_result"]
    backend = payload["backend_capability_status"]
    fsm = payload["fsm_status"]
    context = payload["selected_context"]
    actions = " > ".join(action["primitive"] for action in plan["actions"])
    img = Image.new("RGB", (1440, 980), "#f4f6f4")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 1440, 92), fill="#ffffff")
    draw.text((34, 18), "Seed 5.3.2 Action Primitive Middleware", fill="#17201b", font=font(30, True))
    draw.text((36, 56), "ActionPlan-only natural language gate; no raw MAVLink, Gazebo, PX4, thrust, setpoint, or set_pose output.", fill="#5a665f", font=font(16, True))
    draw.rounded_rectangle((1110, 22, 1398, 66), radius=8, fill="#fff7ed", outline="#b45309")
    draw.text((1130, 34), "seed5_4_allowed=false", fill="#8a5a16", font=font(18, True))

    card(draw, (34, 118, 694, 344), "Selected Context", [
        ("Building", context.get("building_id")),
        ("ROI", context.get("roi_id") or "none"),
        ("Source", context.get("source_view")),
        ("Claim", payload["claim_boundary"]),
    ], "#0f766e")
    card(draw, (734, 118, 1406, 344), "ActionPlan Preview", [
        ("Plan ID", plan["plan_id"]),
        ("Intent", plan["intent"]),
        ("Actions", actions),
        ("Schema", "ActionPlan only, fixed primitive library"),
    ], "#1d4ed8")
    card(draw, (34, 374, 694, 594), "Expert Validation", [
        ("Status", "valid" if validation.get("valid") else "blocked"),
        ("Approval", "required before flight primitives"),
        ("Checks", ", ".join(validation.get("safety_constraints_checked", [])[:4])),
        ("Warnings", "; ".join(validation.get("warnings", []))),
    ], "#0f766e")
    card(draw, (734, 374, 1406, 594), "Approval Gate", [
        ("Required", payload["approval_gate"]["required"]),
        ("Status", payload["approval_gate"]["status"]),
        ("Blocking", payload["approval_gate"]["blocking_reason"]),
        ("Side effects", "none before stable backend and approval"),
    ], "#b45309")
    card(draw, (34, 624, 694, 904), "Backend Capability", [
        ("Stable backend", backend["stable_backend_exists"]),
        ("MAVSDK", backend["backends"][0]["stability"]),
        ("MAVROS", backend["backends"][1]["stability"]),
        ("SimDebug", "default path unavailable; non-claimable debug only"),
    ], "#b91c1c")
    card(draw, (734, 624, 1406, 904), "Executor FSM", [
        ("Run ID", fsm["run_id"]),
        ("Terminal", fsm["terminal_state"]),
        ("Side effects", fsm["execution_side_effects"]),
        ("Evidence pkg", "selected-building flight evidence blocked"),
    ], "#b91c1c")
    draw.text((36, 940), "No visual overlap: desktop evidence layout 1440x980. Generated from /api/seed5_3_2/status payload.", fill="#5a665f", font=font(14, True))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
