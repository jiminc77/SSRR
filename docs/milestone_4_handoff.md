# Milestone 4 Handoff

Milestone 4 adds deterministic safety checking, non-executing mission previews,
preview-only operator approval, and structured artifact logging to the remote
SAR copilot web/backend in `/home/jimin/Codex/Project-2` on `AILAB-jimin`.

## Seed 5 Can Build On

- `sar_copilot/mission_preview.py` exposes the deterministic preview pipeline:
  `build_mission_preview()`, `evaluate_preview_safety()`,
  `build_approval_gate()`, `approve_preview()`,
  `build_artifact_log_record()`, and `write_artifact_log_record()`.
- `/api/mission/preview?command_text=...` parses a Seed 3 command and returns
  the parse result, Observation Contract, mission preview, safety report,
  approval gate, and explicit `execution_disabled`, `no_vehicle_command`, and
  `vehicle_command_emitted: false` markers.
- `/api/mission/approve?command_text=...&operator_id=...` uses deterministic
  GET query parameters for this prototype. Safe previews return
  `approved_preview_only` with an `approved_preview` JSONL artifact record.
  Unsupported commands return `blocked_parse_error`; unsafe previews return
  `blocked_unsafe`. Blocked cases are not written as approved records.
- `/api/state` and `/api/capabilities` now mark `safety_checker`,
  `mission_preview`, and `approval_gate` available for Milestone 4 while
  vehicle execution, PX4/Gazebo/MAVLink, and evaluation remain unavailable.
- `web/index.html`, `web/app.js`, and `web/styles.css` provide parse, preview,
  safety checklist, preview artifact JSON, preview-log approval, and disabled
  vehicle execution controls.

## Supported Preview Commands

- `Check behind that building` -> `inspect_side`,
  `preview-check-behind-that-building`, `bldg_apartment_east`, `side_view`.
- `Show surroundings from above that building` -> `show_surroundings`,
  `preview-show-surroundings-from-above-that-building`,
  `bldg_apartment_east`, `orbit`.
- `Return to launch` -> `return_to_launch`, `preview-return-to-launch`,
  no target, no ROI, no vehicle command emission.
- `Zoom in on that area` -> `zoom_roi`, `preview-zoom-in-on-that-area`,
  `roi_target_rooftop_01_camera_view_alpha` and `target_rooftop_01`.

## Safety Checks

Normal supported previews pass under `config/safety.yaml`. Each safety report
contains machine-readable checks and human-readable reasons for:

- `altitude_bounds`
- `range_with_reserve`
- `link_distance`
- `world_bounds`
- `hazard_collision_standoff`

Focused unsafe fixtures fail deterministically for altitude violations and
hazard/world boundary style violations, and approval remains blocked.

## Files Touched

- `sar_copilot/mission_preview.py`
- `sar_copilot/web_backend.py`
- `tests/test_mission_preview.py`
- `tests/test_web_backend.py`
- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `artifacts/milestone_4_safety_preview_approval_logs.json`
- `docs/milestone_4_handoff.md`

## Verification

The following commands passed from `/home/jimin/Codex/Project-2`:

- `python3 -m unittest tests.test_safety_config tests.test_safety_checker tests.test_observation_contract_parser tests.test_mission_preview tests.test_web_backend -v`
  passed with 43 tests.
- `python3 -m unittest discover -s tests` passed with 129 tests.

## Deferred Capabilities

Milestone 4 does not implement PX4, Gazebo, MAVLink, MAVSDK, vehicle command
emission, real simulator startup, baseline evaluation, paper evidence, or user
studies. Approval records only safe preview artifacts and does not enable
execution.

## Environment Notes

All implementation, tests, artifact writing, and handoff writing were performed
on `AILAB-jimin` under `/home/jimin/Codex/Project-2`. No local Mac project files
were read, modified, formatted, tested, or written. The project directory is not
a git repository in this environment.

## Seed 5 Notes

Seed 5 should treat `approved_preview` JSONL records as preview-only artifacts.
Any future vehicle integration must add a separate execution authorization
boundary, replace prototype GET approval with a hardened POST route, and keep
PX4/Gazebo/MAVLink command emission unavailable until explicitly implemented
and tested.

## Post-Execution QA Note

Remote Ouroboros post-execution QA was skipped because `claude_agent_sdk` is
not installed on `AILAB-jimin`. This is an Ouroboros QA runtime dependency, not
a project runtime dependency. Independent remote verification passed, and a
local MCP QA review passed with score `0.93` in session `qa-21056f22`.

## Seed 1-3 Preservation Evidence

- Seed 1 web/backend skeleton behavior is preserved through standard-library
  static routes, JSON route dispatch, health/state/capability payload shape, and
  no external web framework dependency; `tests.test_web_backend` passed.
- Seed 2 disaster world behavior is preserved through `/api/world` and stable
  IDs such as `urban_collapse_v1`, `bldg_apartment_east`,
  `camera_view_alpha`, `map_view_alpha`, and `target_rooftop_01`; full unittest
  discovery passed the disaster world coverage.
- Seed 3 parser behavior is preserved through the exact parser command set,
  schema-valid Observation Contracts, unsupported-command structured errors,
  and `/api/parse`; `tests.test_observation_contract_parser` passed.

## Unsafe Fixture Evidence

- `unsafe_altitude_200m`: sets `max_altitude_m` and the first waypoint altitude
  to `200`, fails `altitude_bounds`, and blocks approval as `blocked_unsafe`.
- `unsafe_hazard_standoff_overlap`: moves the first waypoint to `x=96, y=34`,
  fails `hazard_collision_standoff`, and blocks approval as `blocked_unsafe`.
- `unsafe_tight_range_and_link_config`: evaluates the orbit preview with
  `available_range_m=80`, `battery_reserve_margin_percent=25`, and
  `link_distance_max_m=50`, fails `range_with_reserve` and `link_distance`, and
  writes no approved preview record.

