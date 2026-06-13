# Seed 5.1 Handoff

Generated: 2026-06-08T02:34:59.158037+00:00

Remote project root: `/home/jimin/Codex/Project-2`

Remote URL: `http://127.0.0.1:8000/`

Port forwarding:

```bash
ssh -L 8000:127.0.0.1:8000 AILAB-jimin-remote
```

## Acceptance

- Gazebo `urban_collapse_v1` disaster world loaded with static buildings/roads/hazards/targets.
- Gazebo camera frame is live and visible in the web UI.
- MAVLink `LOCAL_POSITION_NED` drives the 2D map drone marker.
- Natural-language parser and PX4 mission execution are intentionally not implemented in Seed 5.1.
- UI screenshot QA passed for desktop and narrow viewports.
- Existing PX4 base evidence hashes are preserved.

## Seed 5.2 Interfaces

- `GET /api/world` for entity IDs and map grounding.
- `GET /api/live/status` for camera/telemetry status.
- `GET /api/live/camera/frame` for the live Gazebo PNG.
- `web/app.js` `selectedContext` for selected building/ROI grounding.
- `artifacts/px4_execution/seed5_1_coordinate_transform.json` for map transform.

## Key Artifacts

- `artifacts/px4_execution/seed5_1_world_manifest.json` (5680 bytes)
- `artifacts/px4_execution/seed5_1_gazebo_entity_list.json` (5246 bytes)
- `artifacts/px4_execution/seed5_1_repair_no_publishers_probe.json` (906 bytes)
- `artifacts/px4_execution/seed5_1_live_camera_status.json` (525 bytes)
- `artifacts/px4_execution/seed5_1_gazebo_camera_frame.png` (8387 bytes)
- `artifacts/px4_execution/seed5_1_gazebo_camera_frame_evidence.json` (727 bytes)
- `artifacts/px4_execution/seed5_1_live_position_latest.json` (507 bytes)
- `artifacts/px4_execution/seed5_1_live_position_trace.jsonl` (2461101 bytes)
- `artifacts/px4_execution/seed5_1_live_position_trace_summary.json` (328 bytes)
- `artifacts/px4_execution/seed5_1_live_position_evidence.json` (620 bytes)
- `artifacts/px4_execution/seed5_1_coordinate_transform.json` (446 bytes)
- `artifacts/px4_execution/seed5_1_web_camera_endpoint_evidence.json` (670 bytes)
- `artifacts/px4_execution/seed5_1_ui_qa_desktop.png` (107364 bytes)
- `artifacts/px4_execution/seed5_1_ui_qa_narrow.png` (44560 bytes)
- `artifacts/px4_execution/seed5_1_ui_screenshot_pixel_qa.json` (1018 bytes)
- `artifacts/px4_execution/seed5_1_ui_dom_qa.json` (562 bytes)
- `artifacts/px4_execution/seed5_1_base_evidence_hashes.json` (1749 bytes)
- `artifacts/px4_execution/px4_minimal_flight_launch.log` (5203 bytes)
- `artifacts/px4_execution/seed5_1_live_bridge.log` (0 bytes)
- `artifacts/px4_execution/seed5_1_web_backend.log` (30 bytes)
