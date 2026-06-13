# Milestone 1 Handoff

Milestone 1 establishes the remote-only web/backend skeleton for the SAR drone copilot in `/home/jimin/Codex/Project-2` on `AILAB-jimin`.

## Seed 2 Can Build On

- `sar_copilot/web_backend.py` provides the standard-library backend surface for the operator console skeleton.
- The backend exposes machine-readable JSON contracts for `/api/health`, `/api/state`, and `/api/capabilities`.
- `web/index.html`, `web/styles.css`, and `web/app.js` provide a static browser operator-console shell served by the Python backend.
- The UI includes explicit non-functional placeholder panels for camera, map, safety, approval, and execution status.
- `tests/test_web_backend.py` covers the skeleton backend payloads and static asset availability with `python3 -m unittest`.
- `artifacts/milestone_1_web_backend_skeleton.json` records milestone evidence for the remote-only run.

## Intentionally Deferred

Seed 1 does not implement any Observation Contract parsing, deterministic safety checking, mission preview generation, PX4/Gazebo/MAVLink integration, disaster world simulation, baseline evaluation, or paper evidence work.

Seed 2 should treat the current backend and UI as a shell for simulated disaster-world views and state wiring. Any new behavior should keep the existing health, state, and capability payloads machine-readable and preserve explicit capability flags for unavailable drone execution features until those later milestones are implemented.

## Remote-Only Boundary

All Seed 1 project work was scoped to `AILAB-jimin:/home/jimin/Codex/Project-2`. No local Mac project files are part of this milestone handoff.
