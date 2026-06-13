# Milestone 5 Handoff

Milestone 5 adds PX4/Gazebo/MAVLink dry-run integration bridge surfaces to the
remote-only SAR copilot in `/home/jimin/Codex/Project-2` on `AILAB-Jimin`.
Seed 4 `approved_preview` records remain preview-only artifacts; they authorize
only deterministic mission-plan drafting and do not authorize vehicle execution.

## Implemented

- `sar_copilot/mavlink_integration.py` exposes a dependency-free bridge API for
  loading or rebuilding approved-preview context, drafting MAVLink-like mission
  plans, aggregating readiness, building dry-run gates, and constructing JSONL
  integration records.
- `/api/integration/readiness` returns HTTP 200 JSON with combined PX4, Gazebo,
  and MAVLink readiness metadata, failed probes, reasons, and no-command
  markers.
- `/api/integration/mission_plan?command_text=...&operator_id=...` returns a
  deterministic dry-run mission-plan draft when readiness is ready. Unsupported
  commands return HTTP 400 `blocked_parse_error`; unavailable readiness returns
  HTTP 409 `blocked_integration_unavailable`.
- Mission-plan drafts include `plan_id`, source `preview_id`, `contract_id`,
  `command_text`, frame metadata, sequence-numbered `mission_items`, local
  x/y/altitude coordinates from preview waypoints, action labels,
  `acceptance_radius_m`, `dry_run`, `no_send`, and `no_upload`.
- `/api/state` and `/api/capabilities` now mark
  `px4_gazebo_mavlink_bridge` and `mavlink_mission_plan_export` available as
  dry-run bridge capabilities. `real_vehicle_execution`, `mission_upload`,
  `arming_takeoff`, and `evaluation` remain deferred/unavailable.
- `web/index.html`, `web/app.js`, and `web/styles.css` expose integration
  readiness, MAVLink mission-plan draft, and integration gate/status panels.
  The real execute/upload/arm control remains disabled.

## Safety Boundary

Milestone 5 does not import `pymavlink` or `mavsdk`, does not upload missions,
does not send MAVLink write/send calls, does not arm, take off, land, change
mode, stream setpoints, or emit vehicle commands. All integration responses and
records keep `execution_enabled: false`, `vehicle_command_emitted: false`, and
`no_vehicle_command: true`.

The allowed Seed 5 command set is exactly:

- `Check behind that building`
- `Show surroundings from above that building`
- `Return to launch`
- `Zoom in on that area`

The parser command set and Observation Contract schema were not expanded.

## Artifact And Records

- Milestone evidence: `artifacts/milestone_5_px4_gazebo_mavlink_bridge.json`
- Seed 4 approvals remain in `artifacts/mission_preview_approvals.jsonl`
- Integration attempt helpers use distinct record types:
  `integration_plan`, `blocked_integration_unavailable`,
  `blocked_parse_error`, and `blocked_unsafe`.
- `executed_vehicle_command` is reserved as a prohibited negative-assertion
  value; tests prove it is never written.

## Real Environment Smoke

Bounded real route smoke checks from `/home/jimin/Codex/Project-2` returned:

- `/api/integration/readiness`: HTTP 200,
  `integration_status: blocked_integration_unavailable`, `overall_ready: false`
- `/api/integration/mission_plan?command_text=Return%20to%20launch&operator_id=real-smoke`:
  HTTP 409, `record_type: blocked_integration_unavailable`

Observed limitations were sandbox/stack unavailability:

- SSH readiness probes for PX4/Gazebo returned `Operation not permitted`.
- MAVLink endpoint `tcp://127.0.0.1:5760` returned `Operation not permitted`.
- No actual MAVLink send/upload or vehicle command path exists.

## Files Touched

- `sar_copilot/mavlink_integration.py`
- `sar_copilot/web_backend.py`
- `tests/test_mavlink_integration.py`
- `tests/test_web_backend.py`
- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `artifacts/milestone_5_px4_gazebo_mavlink_bridge.json`
- `docs/milestone_5_handoff.md`

## Verification

The following commands passed from `/home/jimin/Codex/Project-2`:

- `python3 -m unittest tests.test_mission_interface_verifier tests.test_simulation_stack_verifier tests.test_mission_preview tests.test_mavlink_integration tests.test_web_backend -v`
  passed with 46 tests.
- `python3 -m unittest discover -s tests` passed with 140 tests.
- `python3 -m json.tool artifacts/milestone_4_safety_preview_approval_logs.json`
  passed before Seed 5 artifact writing.
- `python3 -m json.tool artifacts/milestone_5_px4_gazebo_mavlink_bridge.json`
  passed.
- `python3 -m py_compile sar_copilot/mavlink_integration.py sar_copilot/web_backend.py`
  passed.

## Seed 6 Notes

- Run metrics-backed smoke scenarios only after PX4/Gazebo/MAVLink readiness is
  explicitly available outside the current sandbox restrictions.
- Add evaluation datasets, metrics, and paper-evidence tables in Seed 6.
- Keep a separate hardened authorization boundary before any mission upload,
  arming, takeoff, landing, mode change, setpoint streaming, or vehicle command
  emission is considered.
- Replace prototype GET planning routes with hardened operator workflows before
  any future real-execution seed.
