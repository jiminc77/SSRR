# Seed 5.4.4 Handoff

- status: pass
- driver_run_id: seed5_4_4_driver_20260610T122629Z
- representative_run_id: seed5_4_20260610T122814Z_scan-around-this-building_a287f1c6c6
- seed6_allowed: false
- seed6_started: false
- evaluation_started: false
- paper_writing_started: false
- execution claim: MAVROS2 OFFBOARD setpoint execution and camera/ROI action only
- parser claim: representative live flow uses OAuth parser evidence; Seed 5.4.2 wrappers remain smoke/cache evidence
- scan claim: compact 3-segment reconnaissance only
- return-home claim: degraded land fallback unless future fresh RTL evidence exists
- stop-hover claim: no-active-job/current-position hold unless future active-abort evidence exists
- PX4 AUTO.MISSION upload/start claim: false
- Gazebo set_pose fallback used: false

Key artifacts:
- artifacts/px4_execution/seed5_4_4_live_stack_startup.json
- artifacts/px4_execution/seed5_4_4_live_freshness_qa.json
- artifacts/px4_execution/seed5_4_4_parser_execution_source_ui_audit.json
- artifacts/px4_execution/seed5_4_4_representative_live_flow.json
- artifacts/px4_execution/seed5_4_4_run_id_correlation_audit.json
- artifacts/px4_execution/seed5_4_4_claim_boundary_audit.json
- artifacts/px4_execution/seed5_4_4_ui_desktop.png
- artifacts/px4_execution/seed5_4_4_ui_narrow.png
- artifacts/px4_execution/seed5_4_4_acceptance_qa.json
