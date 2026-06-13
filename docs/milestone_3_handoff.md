# Milestone 3 Handoff

Milestone 3 adds deterministic Observation Contract parsing to the remote-only
SAR copilot web/backend in `/home/jimin/Codex/Project-2` on `AILAB-jimin`.

## Seed 4 Can Build On

- `sar_copilot/observation_parser.py` exposes `parse_command()`,
  `normalize_command()`, `supported_commands()`, and
  `validate_observation_contract()`.
- `/api/parse?command_text=...` returns parser output as JSON. Successful
  responses include `observation_contract`, `parser_trace`, and
  `schema_valid: true`; unsupported commands return HTTP 400 with a structured
  `unsupported_command` error and no fabricated contract.
- Successful contracts validate against
  `schemas/observation_contract.schema.json` with `schema_version` `1.0.0`
  before being exposed by the API or UI.
- Supported commands are:
  - `Check behind that building` -> `inspect_side`, `behind`,
    `bldg_apartment_east`, `current_camera_view`, `side_view`.
  - `Show surroundings from above that building` -> `show_surroundings`,
    `above`, `bldg_apartment_east`, `current_camera_view`, `orbit`.
  - `Return to launch` -> `return_to_launch`, no target/side/ROI/viewpoint
    policy, `launch_frame`, empty ambiguity candidates.
  - `Zoom in on that area` -> `zoom_roi`, ROI
    `roi_target_rooftop_01_camera_view_alpha` derived from
    `target_rooftop_01`, `current_camera_view`, `roi_zoom`.
- Camera-reference tasks use Seed 2 camera-view candidates from `/api/world`,
  including `bldg_market_row`, `bldg_apartment_east`, and
  `bldg_school_wing`.
- `/api/state` and `/api/capabilities` now mark the Observation Contract parser
  available for Milestone 3 while preserving unavailable/deferred safety,
  mission preview, PX4/Gazebo/MAVLink, and evaluation capabilities.
- `web/index.html`, `web/app.js`, and `web/styles.css` provide a parse-only
  command submission path and read-only Observation Contract/parser trace
  display. Mission preview, safety checklist execution, approval, and vehicle
  execution controls remain disabled/deferred.

## Intentionally Deferred

Milestone 3 does not implement safety checking, route planning, mission preview
generation, operator approval execution, PX4/Gazebo/MAVLink integration,
baseline evaluation, or paper evidence logic.

Seed 4 can add deterministic safety checking over the generated contracts, but
should not change the parser command set or enable preview/execution unless that
seed explicitly requires it.

## Verification

The following commands passed on `AILAB-jimin` from
`/home/jimin/Codex/Project-2`:

- `python3 -m unittest tests.test_observation_contract_schema tests.test_observation_contract_parser tests.test_web_backend -v`
  passed with 36 tests.
- `python3 -m unittest discover -s tests` passed with 117 tests.

All Milestone 3 implementation, tests, generated artifact writing, and handoff
writing were performed inside the remote project root. No local Mac project file
operation was performed for this seed.
