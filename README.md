# SSRR Disaster UAV Command Demo

A research prototype for an operator-in-the-loop disaster UAV command interface. The system lets an operator select a building or ROI in a web console, issue a constrained natural-language command, preview the resulting ActionPlan, approve execution, and collect run-id-correlated PX4/Gazebo/MAVROS2 evidence.

![Seed 5.4.4 desktop UI](artifacts/px4_execution/seed5_4_4_ui_desktop.png)

## Current Status

The latest packaged evidence is **Seed 5.4.4 PASS**.

Representative run:

- Command: `scan around this building`
- Selected entity: `bldg_school_wing`
- Execution backend: MAVROS2 OFFBOARD setpoint execution
- Run ID: `seed5_4_20260610T122814Z_scan-around-this-building_a287f1c6c6`
- Camera FPS during QA: `30.313 Hz`
- Camera age during QA: `0.013 s`
- Telemetry age during QA: `0.010 s`
- Target distance: `0.031 m`
- Gazebo `set_pose` fallback: `false`
- PX4 `AUTO.MISSION` upload/start claim: `false`

See:

- [`artifacts/px4_execution/seed5_4_4_acceptance_qa.json`](artifacts/px4_execution/seed5_4_4_acceptance_qa.json)
- [`artifacts/px4_execution/seed5_4_4_representative_live_flow.json`](artifacts/px4_execution/seed5_4_4_representative_live_flow.json)
- [`artifacts/px4_execution/seed5_4_4_run_id_correlation_audit.json`](artifacts/px4_execution/seed5_4_4_run_id_correlation_audit.json)
- [`docs/evidence_manifest.md`](docs/evidence_manifest.md)

## What This Claims

This repository supports a simulation-based systems claim:

> A web-based disaster UAV command middleware that maps grounded natural-language operator commands into constrained ActionPlan primitives, validates them through expert rules, gates execution by operator approval, executes approved flight primitives through MAVROS2 OFFBOARD setpoints, and stores parser/preview/approval/execution/camera/telemetry evidence under a shared run ID.

The core contribution is not a new low-level controller. It is the auditable command architecture around LLM parsing, grounding, safety validation, approval, and evidence traceability.

## What This Does Not Claim

Do not overstate the current system:

- Not a real-world drone validation.
- Not a full autonomous rescue system.
- Not victim detection or full disaster search coverage.
- Not PX4 `AUTO.MISSION` mission upload/start execution.
- Not a verified complete RTL behavior; `return home` is currently bounded as degraded land fallback unless fresh RTL evidence is added.
- Not a verified active-job emergency abort; `stop and hover` is current-position hold unless future active-abort evidence is added.
- `scan around` is compact 3-segment reconnaissance, not full orbit/search coverage.

See [`docs/claim_boundary.md`](docs/claim_boundary.md).

## Architecture

```mermaid
flowchart LR
  UI[Web operator console] --> Grounding[Selected building / ROI context]
  UI --> NL[Natural-language command]
  NL --> Parser[Codex OAuth parser]
  Grounding --> Parser
  Parser --> OC[Observation Contract]
  OC --> Plan[ActionPlan primitives]
  Plan --> Validator[Expert rule validator]
  Validator --> Preview[Mission preview]
  Preview --> Approval[Operator approval gate]
  Approval --> Backend[MAVROS2 OFFBOARD backend]
  Backend --> PX4[PX4 SITL + Gazebo]
  PX4 --> Camera[Live Gazebo camera]
  PX4 --> Telemetry[MAVROS2 telemetry]
  Camera --> UI
  Telemetry --> UI
  Backend --> Artifacts[run_id-correlated artifacts]
```

Key modules:

- `web/`: browser UI for camera, map, selected context, parser output, preview, approval, and evidence status.
- `sar_copilot/web_backend.py`: standard-library HTTP backend and JSON API.
- `sar_copilot/codex_oauth_parser.py`: Codex OAuth CLI based structured command parser with redaction safeguards.
- `sar_copilot/seed5_3_2_action_primitives.py`: Action primitive library, ActionPlan schema, expert validator, capability probe, and FSM surface.
- `sar_copilot/seed5_4_flow.py`: Seed 5.4 preview/approval/run-id integration flow.
- `scripts/seed5_4_execute_offboard.py`: MAVROS2 OFFBOARD execution path.
- `scripts/seed5_1_live_bridge.py`: persistent Gazebo camera bridge.
- `scripts/seed5_4_mavros_pose_live_bridge.py`: MAVROS2 pose/attitude bridge for the map.

## Supported Commands

The current constrained command set is:

- `check behind that building`
- `scan around this building`
- `zoom in on that area`
- `return home`
- `hover here`
- `hold position`
- `stop and hover`

Grounding rules:

- `that building` resolves through the selected building in the UI.
- `that area` resolves through the selected ROI in the UI.
- Missing required context should block/clarify rather than silently execute.
- LLM output is restricted to structured commands / ActionPlan primitives; raw MAVLink, ROS, or Gazebo commands are not accepted as the LLM output surface.

## Repository Layout

```text
sar_copilot/     Python backend, parser, world model, preview, ActionPlan flow
scripts/         PX4/Gazebo/MAVROS2 launch, bridge, QA, and execution scripts
web/             Operator console HTML/CSS/JS
schemas/         Structured command and Observation Contract JSON schemas
config/          Safety configuration
docs/            Claim boundary, setup notes, evidence manifest, handoff notes
tests/           Unit tests for parser, safety, preview, backend, and evaluation helpers
artifacts/       Curated final evidence artifacts only; bulky runtime archives are ignored
```

## Prerequisites

Validated environment:

- Ubuntu 22.04 remote host
- Python 3.10
- ROS2 Humble
- MAVROS2 and MAVROS GeographicLib datasets
- PX4 SITL with Gazebo `gz_x500_mono_cam`
- Gazebo / `gz sim` compatible with PX4 SITL
- Codex CLI with OAuth login (`codex login`) for live parser use
- Chrome or Chromium for browser screenshot QA
- Node.js for browser automation scripts

Python-only dependencies are listed in [`requirements.txt`](requirements.txt). ROS2/MAVROS2 and PX4 are system-level dependencies and are intentionally not vendored into this repository.

The live runner scripts currently assume the remote project path:

```bash
/home/jimin/Codex/Project-2
```

For a different path, update the absolute `ROOT`/`REMOTE_PROJECT_ROOT` constants in the run scripts or create a matching symlink.

## Quick Start: Web Backend Only

This starts the operator console and JSON API. It does not start PX4/Gazebo by itself.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/run_web_backend.py --host 0.0.0.0 --port 8014
```

Then open:

```text
http://127.0.0.1:8014/
```

From a laptop connecting to a remote host:

```bash
ssh -L 8014:127.0.0.1:8014 AILAB-jimin-remote
```

## Quick Start: Live Seed 5.4.4 Demo QA

This is the full live stack QA runner used for the latest packaged evidence. It starts PX4/Gazebo, MAVROS2, camera/telemetry bridges, the web backend, Chrome automation, and the representative browser flow.

```bash
cd /home/jimin/Codex/Project-2
codex login  # required once; do not commit ~/.codex/auth.json
python3 scripts/seed5_4_4_run_all.py
```

Expected final artifact:

```bash
cat artifacts/px4_execution/seed5_4_4_acceptance_qa.json
```

A passing run should show all boolean gates passed and keep:

```json
{
  "seed6_started": false,
  "seed6_allowed": false,
  "passed": true
}
```

## Tests

Run unit tests that do not require the full simulator stack:

```bash
python3 -m unittest discover -s tests
```

The full live QA requires ROS2, MAVROS2, PX4 SITL, Gazebo, Chrome, and a valid Codex OAuth login.

## Evidence Included in This Repository

The repository intentionally includes only curated evidence from the latest final demo readiness run and its correlated execution run. Large external repositories, PX4 builds, virtual environments, caches, old archived artifacts, and raw simulator logs are excluded by `.gitignore`.

Important evidence:

- `seed5_4_4_acceptance_qa.json`: final pass/fail gate summary.
- `seed5_4_4_live_stack_startup.json`: live stack startup evidence.
- `seed5_4_4_live_freshness_qa.json`: camera FPS and telemetry freshness.
- `seed5_4_4_representative_live_flow.json`: browser-driven representative flow.
- `seed5_4_4_run_id_correlation_audit.json`: parser/preview/approval/execution/camera/position artifact correlation.
- `seed5_4_4_claim_boundary_audit.json`: explicit claim boundary.
- `seed5_4_4_ui_desktop.png`, `seed5_4_4_ui_narrow.png`: final UI QA screenshots.
- `artifacts/px4_execution/seed5_4_runs/seed5-4-20260610t122814z-scan-around-this-building-a287f1c6c6/`: correlated run directory.

## Security Notes

- Do not commit `~/.codex/auth.json` or any OAuth token material.
- Parser artifacts must record parser status and redacted metadata only.
- The included secret scan for Seed 5.4.4 passed with zero secret hits.

## Paper Direction

The most defensible SSRR-style framing is a systems paper around:

1. UI-grounded Observation Contracts for deictic disaster UAV commands.
2. Primitive-constrained LLM command interpretation.
3. Expert validation and approval-gated execution.
4. Run-id-correlated evidence traces linking parser, preview, approval, MAVROS2 OFFBOARD execution, camera, and telemetry.

Seed 6 evaluation and paper packaging have not been started in this repository snapshot.
