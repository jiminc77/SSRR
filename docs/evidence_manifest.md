# Evidence Manifest

Curated evidence included in this repository is centered on Seed 5.4.4 final live demo readiness.

## Final Acceptance

- `artifacts/px4_execution/seed5_4_4_acceptance_qa.json`
  - All final gates passed.
  - `seed6_started=false` and `seed6_allowed=false`.

## Live Stack and Freshness

- `artifacts/px4_execution/seed5_4_4_live_stack_startup.json`
  - PX4/Gazebo, MAVROS2, camera bridge, telemetry bridge, and web backend startup status.
- `artifacts/px4_execution/seed5_4_4_live_freshness_qa.json`
  - Camera FPS and live camera/telemetry age checks.
- `artifacts/px4_execution/seed5_4_4_camera_fps_source.json`
  - Camera stream measurement source.

## Representative Browser Flow

- `artifacts/px4_execution/seed5_4_4_representative_live_flow.json`
  - Browser flow summary: building selection, OAuth parser evidence, preview, approval, execution status.
- `artifacts/px4_execution/seed5_4_4_representative_live_flow_trace.json`
  - Detailed browser automation trace.
- `artifacts/px4_execution/seed5_4_4_ui_desktop.png`
  - Desktop screenshot QA.
- `artifacts/px4_execution/seed5_4_4_ui_narrow.png`
  - Narrow viewport screenshot QA.
- `artifacts/px4_execution/seed5_4_4_ui_screenshot_qa.json`
  - Visual overflow and contradictory-claim checks.

## Run-ID Correlation

- `artifacts/px4_execution/seed5_4_4_run_id_correlation_audit.json`
  - Links parser source, preview, approval, execution, position trace, MAVROS state events, and UI screenshots.
- `artifacts/px4_execution/seed5_4_runs/seed5-4-20260610t122814z-scan-around-this-building-a287f1c6c6/`
  - Canonical correlated run directory.

## Claim Boundary and Safety

- `artifacts/px4_execution/seed5_4_4_claim_boundary_audit.json`
  - Final claim boundary audit.
- `artifacts/px4_execution/seed5_4_4_no_set_pose_scan.json`
  - Confirms default path does not use Gazebo `set_pose` fallback.
- `artifacts/px4_execution/seed5_4_4_no_auto_mission_claim_scan.json`
  - Confirms no positive PX4 `AUTO.MISSION` upload/start claim.
- `artifacts/px4_execution/seed5_4_4_secret_redaction_scan.json`
  - Confirms no secret hits in included Seed 5.4.4 artifacts.

## Handoff

- `artifacts/px4_execution/seed5_4_4_handoff.md`
  - Final status and next-step notes.
