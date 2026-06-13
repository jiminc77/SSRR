# Claim Boundary

This project is packaged as a simulation-based disaster UAV command-interface prototype. The contribution should be framed around grounded command interpretation, constrained ActionPlan generation, expert validation, approval gating, and auditable execution evidence.

## Supported Claims

The current evidence supports these claims:

- A web UI can ground deictic commands such as `this building` through selected building context.
- A Codex OAuth parser can produce structured command / Observation Contract evidence for the representative live flow.
- Commands are mapped to constrained ActionPlan primitives rather than raw MAVLink, ROS, or Gazebo commands.
- Expert validation and preview run before approval.
- Approval is required before MAVROS2 OFFBOARD flight execution.
- The representative Seed 5.4.4 flow executed through MAVROS2 OFFBOARD setpoints with no Gazebo `set_pose` fallback.
- Live camera and telemetry freshness were verified during QA.
- Parser, preview, approval, execution, position trace, camera evidence, and UI screenshots are correlated by run ID.

Representative run ID:

```text
seed5_4_20260610T122814Z_scan-around-this-building_a287f1c6c6
```

## Unsupported Claims

Do not claim:

- Real-drone or field validation.
- A complete autonomous rescue-search system.
- Victim detection, casualty assessment, or semantic perception.
- Full orbit / complete area coverage for `scan around`.
- PX4 `AUTO.MISSION` upload/start execution.
- Verified complete RTL for `return home`.
- Verified interruption of an active unsafe job for `stop and hover`.
- That every command has fresh OAuth-driven real flight execution evidence.

## Current Command Boundaries

| Command | Current boundary |
| --- | --- |
| `check behind that building` | Selected-building compact viewpoint movement, not full disaster-world mission coverage. |
| `scan around this building` | Compact 3-segment reconnaissance with camera frames, not full orbit/search coverage. |
| `zoom in on that area` | Camera/ROI action only; no PX4 flight side effect expected. |
| `return home` | Degraded land fallback unless future fresh RTL mode/completion evidence exists. |
| `hover here` | MAVROS2 OFFBOARD hover/hold primitive where backend is available. |
| `hold position` | MAVROS2 OFFBOARD hold primitive where backend is available. |
| `stop and hover` | Current-position hold; not a verified active-job abort unless future evidence proves interruption. |

## SSRR Paper Framing

A defensible paper contribution is:

> An auditable, approval-gated natural-language command interface for simulated disaster UAV reconnaissance, using UI-grounded Observation Contracts, primitive-constrained ActionPlans, expert validation, MAVROS2 OFFBOARD execution, and run-id-correlated evidence.

The system should not be framed as a novel low-level flight controller or as a field-ready autonomous rescue drone.
