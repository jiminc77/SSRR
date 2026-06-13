# Milestone 2 Handoff

Milestone 2 adds a deterministic remote-only disaster world and static,
data-driven UI views on top of the Milestone 1 web/backend skeleton in
`/home/jimin/Codex/Project-2` on `AILAB-jimin`.

## Seed 3 Can Build On

- `sar_copilot/disaster_world.py` exposes `world_payload()` for the fixed
  `urban_collapse_v1` scenario and `world_summary()` for compact state payloads.
- `/api/world` returns the full machine-readable disaster world with stable IDs
  for buildings, roads, blocked roads, hazards, search targets, drone pose,
  camera view, and map view.
- `/api/state` embeds a compact world summary that includes the scenario ID,
  counts, drone pose ID, camera view ID, and map view ID.
- `/api/capabilities` marks `simulated_disaster_world` and `ui_world_views` as
  available while parser, safety checker, mission preview approval, vehicle
  integration, and evaluation remain deferred.
- `web/index.html`, `web/styles.css`, and `web/app.js` render simulated offline
  camera and map views from the same `/api/world` data. The UI uses the stable
  world IDs, including `bldg_apartment_east`, `road_main_avenue`,
  `hazard_debris_main`, and `target_rooftop_01`.
- `tests/test_disaster_world.py` and `tests/test_web_backend.py` cover the world
  schema, deterministic payload behavior, cross-reference integrity, API
  contracts, static UI markers, and deferred capability boundaries without a
  browser or simulator.

## Intentionally Deferred

Milestone 2 does not implement deterministic natural-language parsing,
Observation Contract generation, safety checking, mission preview route
planning, approval execution, PX4/Gazebo/MAVLink integration, baseline
evaluation, or paper evidence logic.

Seed 3 can add Observation Contract parsing against the stable world IDs and
coordinate frame without changing the simulator boundary. Any parser output
should continue to treat approval and vehicle execution as unavailable until
the later safety and execution milestones exist.

## Verification

The following commands passed on `AILAB-jimin` from
`/home/jimin/Codex/Project-2`:

- `python3 -m unittest tests.test_disaster_world tests.test_web_backend -v`
  passed with 24 tests.
- `python3 -m unittest discover -s tests` passed with 109 tests.

All Seed 2 implementation, tests, artifact generation, and handoff writing were
performed inside the remote project root. No local Mac project filesystem write,
format, or test operation was performed for this seed.
