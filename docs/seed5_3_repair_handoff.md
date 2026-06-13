# Seed 5.3 Repair Handoff

Status: passed Seed 5.3 repair end-to-end UI job flow.

Web UI on remote: `http://127.0.0.1:8000/`

Port forward from local Mac:

```bash
ssh -L 8000:127.0.0.1:8000 AILAB-jimin-remote
```

Repair outcomes:

- UI approve creates a run_id execution job and status endpoint.
- Approval-before-upload evidence is recorded.
- `check behind that building`, `scan around this building`, and `return home` completed actual compact PX4/Gazebo smoke with upload ACK, start ACK, target within 2m, and RTL.
- `zoom in on that area` is camera/ROI preview-only with no upload/start.
- Parser, preview, approval, job, execution, camera, and position artifacts are correlated by run_id.
- Selected-building waypoints are computed from building geometry and current pose; stale apartment-east waypoint ids are removed.

Primary artifact: `artifacts/px4_execution/seed5_3_repair_handoff.json`.

Known limitation: actual PX4 execution uses the compact smoke mission as the real post-approval path; full world-scale disaster waypoint upload remains a later repair/scope item.
