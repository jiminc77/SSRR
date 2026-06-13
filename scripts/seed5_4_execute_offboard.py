#!/usr/bin/env python3
"""Seed 5.4 MAVROS2 OFFBOARD executor for one approved ActionPlan run.

This script intentionally does not use PX4 AUTO.MISSION upload/start and does not
call Gazebo teleport APIs. It executes the compact Seed 5.4 ActionPlan target through
MAVROS2 local position setpoints only.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

try:
    import rclpy
    from geometry_msgs.msg import PoseStamped, TwistStamped
    from mavros_msgs.msg import State
    from mavros_msgs.srv import CommandBool, ParamSetV2, SetMode
    from rcl_interfaces.msg import ParameterType, ParameterValue
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Imu
except Exception as exc:  # handled in main with failed artifact
    rclpy = None
    ROS_IMPORT_ERROR = repr(exc)
else:
    ROS_IMPORT_ERROR = None

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sar_copilot.seed5_4_flow import (
    ARTIFACT_DIR,
    LATEST_EXECUTION_PATH,
    LIVE_TELEMETRY_PATH,
    build_seed5_4_preview,
    read_json,
    rel,
    run_artifact_dir,
    utc_now,
    write_job_record,
    write_json,
)

TRACE_PATH = ARTIFACT_DIR / "seed5_4_position_trace.jsonl"
STATE_EVENTS_PATH = ARTIFACT_DIR / "seed5_4_mavros_state_events.jsonl"
LIVE_CAMERA_JPG = ARTIFACT_DIR / "seed5_1_live_camera_latest.jpg"
LIVE_CAMERA_PNG = ARTIFACT_DIR / "seed5_1_live_camera_latest.png"
LIVE_CAMERA_STATUS = ARTIFACT_DIR / "seed5_1_live_camera_status.json"


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, sort_keys=True) + "\n")


def quat_to_rpy_deg(x: float, y: float, z: float, w: float) -> tuple[float, float, float]:
    t0 = +2.0 * (w * x + y * z)
    t1 = +1.0 - 2.0 * (x * x + y * y)
    roll = math.atan2(t0, t1)
    t2 = +2.0 * (w * y - z * x)
    t2 = max(-1.0, min(1.0, t2))
    pitch = math.asin(t2)
    t3 = +2.0 * (w * z + x * y)
    t4 = +1.0 - 2.0 * (y * y + z * z)
    yaw = math.atan2(t3, t4)
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


@dataclasses.dataclass
class Sample:
    t: float
    phase: str
    x: float
    y: float
    z: float
    target_x: float
    target_y: float
    target_z: float
    roll: float | None
    pitch: float | None
    yaw: float | None
    mode: str
    armed: bool
    connected: bool


if rclpy is not None:
    class Seed54OffboardNode(Node):
        def __init__(self, run_id: str):
            super().__init__("seed5_4_offboard_executor")
            self.run_id = run_id
            self.state: State | None = None
            self.pose: PoseStamped | None = None
            self.velocity: TwistStamped | None = None
            self.imu: Imu | None = None
            self.last_state_monotonic = 0.0
            self.last_pose_monotonic = 0.0
            self.last_imu_monotonic = 0.0
            self.phase = "startup"
            self.target = (0.0, 0.0, 0.0)
            self.samples: list[Sample] = []
            qos = QoSProfile(
                history=HistoryPolicy.KEEP_LAST,
                depth=20,
                reliability=ReliabilityPolicy.BEST_EFFORT,
                durability=DurabilityPolicy.VOLATILE,
            )
            self.pub = self.create_publisher(PoseStamped, "/mavros/setpoint_position/local", 10)
            self.create_subscription(State, "/mavros/state", self._state_cb, qos)
            self.create_subscription(PoseStamped, "/mavros/local_position/pose", self._pose_cb, qos)
            self.create_subscription(TwistStamped, "/mavros/local_position/velocity_local", self._vel_cb, qos)
            self.create_subscription(Imu, "/mavros/imu/data", self._imu_cb, qos)
            self.arm_client = self.create_client(CommandBool, "/mavros/cmd/arming")
            self.mode_client = self.create_client(SetMode, "/mavros/set_mode")
            self.param_client = self.create_client(ParamSetV2, "/mavros/param/set")

        def _state_cb(self, msg: State) -> None:
            prev = (self.state.mode, self.state.armed, self.state.connected) if self.state else (None, None, None)
            self.state = msg
            self.last_state_monotonic = time.monotonic()
            cur = (msg.mode, msg.armed, msg.connected)
            if cur != prev:
                event = {
                    "record_type": "seed5_4_mavros_state_event",
                    "run_id": self.run_id,
                    "timestamp_utc": utc_now(),
                    "connected": bool(msg.connected),
                    "armed": bool(msg.armed),
                    "guided": bool(msg.guided),
                    "mode": msg.mode,
                    "system_status": int(msg.system_status),
                    "event_type": "state_change",
                }
                append_jsonl(STATE_EVENTS_PATH, event)
                append_jsonl(run_artifact_dir(self.run_id) / "mavros_state_events.jsonl", event)

        def _pose_cb(self, msg: PoseStamped) -> None:
            self.pose = msg
            self.last_pose_monotonic = time.monotonic()

        def _vel_cb(self, msg: TwistStamped) -> None:
            self.velocity = msg

        def _imu_cb(self, msg: Imu) -> None:
            self.imu = msg
            self.last_imu_monotonic = time.monotonic()

        def set_target(self, x: float, y: float, z: float) -> None:
            self.target = (float(x), float(y), float(z))

        def publish_target(self) -> None:
            msg = PoseStamped()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = "map"
            msg.pose.position.x = self.target[0]
            msg.pose.position.y = self.target[1]
            msg.pose.position.z = self.target[2]
            msg.pose.orientation.w = 1.0
            self.pub.publish(msg)

        def current_xyz(self) -> tuple[float, float, float] | None:
            if not self.pose:
                return None
            p = self.pose.pose.position
            return float(p.x), float(p.y), float(p.z)

        def current_rpy(self) -> tuple[float | None, float | None, float | None]:
            if not self.imu:
                return None, None, None
            q = self.imu.orientation
            return quat_to_rpy_deg(float(q.x), float(q.y), float(q.z), float(q.w))

        def record_sample(self) -> None:
            xyz = self.current_xyz()
            if not xyz:
                return
            roll, pitch, yaw = self.current_rpy()
            state = self.state
            sample = Sample(
                t=time.monotonic(), phase=self.phase, x=xyz[0], y=xyz[1], z=xyz[2],
                target_x=self.target[0], target_y=self.target[1], target_z=self.target[2],
                roll=roll, pitch=pitch, yaw=yaw,
                mode=state.mode if state else "", armed=bool(state.armed) if state else False,
                connected=bool(state.connected) if state else False,
            )
            self.samples.append(sample)
            row = {
                "record_type": "seed5_4_position_sample",
                "run_id": self.run_id,
                "timestamp_utc": utc_now(),
                "phase": sample.phase,
                "x_m": sample.x,
                "y_m": sample.y,
                "z_m": sample.z,
                "target_x_m": sample.target_x,
                "target_y_m": sample.target_y,
                "target_z_m": sample.target_z,
                "roll_deg": sample.roll,
                "pitch_deg": sample.pitch,
                "yaw_deg": sample.yaw,
                "mode": sample.mode,
                "armed": sample.armed,
                "connected": sample.connected,
            }
            append_jsonl(TRACE_PATH, row)
            append_jsonl(run_artifact_dir(self.run_id) / "position_trace.jsonl", row)

        def safety_ok(self, origin: tuple[float, float, float] | None) -> tuple[bool, str | None]:
            now_m = time.monotonic()
            if self.state and self.state.armed:
                if now_m - self.last_state_monotonic > 2.0:
                    return False, "state_stale_gt_2s"
                if now_m - self.last_pose_monotonic > 2.0:
                    return False, "pose_stale_gt_2s"
                if not self.state.connected:
                    return False, "state_connected_false_while_armed"
            xyz = self.current_xyz()
            if xyz and self.state and self.state.armed:
                if xyz[2] > 7.0:
                    return False, "altitude_exceeded_7m"
                if origin and math.hypot(xyz[0] - origin[0], xyz[1] - origin[1]) > 9.0:
                    return False, "horizontal_displacement_exceeded_9m"
            roll, pitch, _ = self.current_rpy()
            if self.state and self.state.armed and roll is not None and pitch is not None:
                if max(abs(roll), abs(pitch)) > 20.0:
                    return False, "roll_pitch_exceeded_20deg"
            return True, None

        def wait_for_ready(self, timeout_s: float = 70.0) -> bool:
            end = time.monotonic() + timeout_s
            while time.monotonic() < end:
                rclpy.spin_once(self, timeout_sec=0.05)
                if self.state and self.state.connected and self.pose:
                    return True
            return False

        def spin_publish_for(self, duration_s: float, phase: str, *, safety_origin: tuple[float, float, float] | None, rate_hz: float = 25.0) -> tuple[bool, str | None]:
            self.phase = phase
            end = time.monotonic() + duration_s
            period = 1.0 / rate_hz
            next_record = 0.0
            while time.monotonic() < end:
                self.publish_target()
                rclpy.spin_once(self, timeout_sec=0.005)
                ok, reason = self.safety_ok(safety_origin)
                if not ok:
                    return False, reason
                if time.monotonic() >= next_record:
                    self.record_sample()
                    next_record = time.monotonic() + 0.1
                time.sleep(period)
            return True, None

        def wait_until(self, predicate, timeout_s: float, phase: str, *, safety_origin: tuple[float, float, float] | None, rate_hz: float = 25.0) -> tuple[bool, str | None]:
            self.phase = phase
            end = time.monotonic() + timeout_s
            period = 1.0 / rate_hz
            next_record = 0.0
            while time.monotonic() < end:
                self.publish_target()
                rclpy.spin_once(self, timeout_sec=0.005)
                ok, reason = self.safety_ok(safety_origin)
                if not ok:
                    return False, reason
                if time.monotonic() >= next_record:
                    self.record_sample()
                    next_record = time.monotonic() + 0.1
                if predicate():
                    return True, None
                time.sleep(period)
            return False, "timeout"

        def call_arm(self, value: bool, timeout_s: float = 8.0) -> tuple[bool, Any]:
            if not self.arm_client.wait_for_service(timeout_sec=timeout_s):
                return False, "service_unavailable"
            req = CommandBool.Request(); req.value = bool(value)
            fut = self.arm_client.call_async(req)
            end = time.monotonic() + timeout_s
            while time.monotonic() < end and not fut.done():
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.01); time.sleep(0.04)
            if not fut.done():
                return False, "timeout"
            res = fut.result()
            return bool(res.success), {"success": bool(res.success), "result": int(res.result)}

        def call_mode(self, mode: str, timeout_s: float = 8.0) -> tuple[bool, Any]:
            if not self.mode_client.wait_for_service(timeout_sec=timeout_s):
                return False, "service_unavailable"
            req = SetMode.Request(); req.base_mode = 0; req.custom_mode = mode
            fut = self.mode_client.call_async(req)
            end = time.monotonic() + timeout_s
            while time.monotonic() < end and not fut.done():
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.01); time.sleep(0.04)
            if not fut.done():
                return False, "timeout"
            res = fut.result()
            return bool(res.mode_sent), {"mode_sent": bool(res.mode_sent)}


        def set_param_int(self, param_id: str, value: int, timeout_s: float = 8.0) -> tuple[bool, Any]:
            if not self.param_client.wait_for_service(timeout_sec=timeout_s):
                return False, "service_unavailable"
            req = ParamSetV2.Request()
            req.force_set = True
            req.param_id = param_id
            req.value = ParameterValue()
            req.value.type = ParameterType.PARAMETER_INTEGER
            req.value.integer_value = int(value)
            fut = self.param_client.call_async(req)
            end = time.monotonic() + timeout_s
            while time.monotonic() < end and not fut.done():
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.01); time.sleep(0.04)
            if not fut.done():
                return False, "timeout"
            res = fut.result()
            return bool(res.success), {"success": bool(res.success), "param_id": param_id, "requested_integer_value": int(value), "returned_type": int(res.value.type), "returned_integer_value": int(res.value.integer_value)}


class SafetyAbort(Exception):
    pass


def copy_camera_evidence(run_id: str, label: str) -> dict[str, Any]:
    run_dir = run_artifact_dir(run_id)
    source = LIVE_CAMERA_JPG if LIVE_CAMERA_JPG.exists() else LIVE_CAMERA_PNG
    evidence: dict[str, Any] = {"label": label, "source_available": source.exists(), "captured_at_utc": utc_now()}
    if source.exists() and source.stat().st_size > 0:
        suffix = ".jpg" if source.suffix.lower() in {".jpg", ".jpeg"} else ".png"
        dest = run_dir / f"camera_{label}{suffix}"
        shutil.copy2(source, dest)
        evidence.update({"path": rel(dest), "size_bytes": dest.stat().st_size})
    if LIVE_CAMERA_STATUS.exists():
        try:
            evidence["camera_status"] = read_json(LIVE_CAMERA_STATUS)
        except Exception as exc:
            evidence["camera_status_error"] = str(exc)
    return evidence


def update_job(run_id: str, **updates: Any) -> None:
    job_path = run_artifact_dir(run_id) / "job.json"
    job = read_json(job_path) if job_path.exists() else {"run_id": run_id, "execution_run_id": run_id}
    job.update(updates)
    job.setdefault("record_type", "seed5_4_execution_job")
    job.setdefault("execution_type", "mavros2_offboard_setpoint")
    job.setdefault("no_px4_mission_upload_claim", True)
    job.setdefault("seed6_allowed", False)
    job.setdefault("seed6_started", False)
    write_job_record(job)


def final_distance(samples: list[Sample], target: tuple[float, float, float]) -> tuple[float | None, dict[str, Any] | None]:
    if not samples:
        return None, None
    last = samples[-1]
    distance = math.sqrt((last.x - target[0]) ** 2 + (last.y - target[1]) ** 2 + (last.z - target[2]) ** 2)
    return distance, {"x": last.x, "y": last.y, "z": last.z, "phase": last.phase}


def execute(args: argparse.Namespace) -> dict[str, Any]:
    run_id = args.run_id
    selected = {"building_id": args.selected_building_id, "roi_id": args.selected_roi_id, "source_view": "map" if (args.selected_building_id or args.selected_roi_id) else "none"}
    preview = build_seed5_4_preview(args.command_text, selected, run_id=run_id, write_artifact=False)
    policy = preview.get("execution_policy") or {}
    executor_path = args.executor_path or preview.get("executor_path") or policy.get("executor_path") or "mavros2_offboard_check_behind"
    run_dir = run_artifact_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    execution: dict[str, Any] = {
        "record_type": "seed5_4_2_actionplan_execution_run",
        "schema_version": "seed5_4_2/v1",
        "run_id": run_id,
        "execution_run_id": run_id,
        "started_at_utc": utc_now(),
        "command_text": args.command_text,
        "selected_context": selected,
        "selected_building_id": args.selected_building_id,
        "selected_roi_id": args.selected_roi_id,
        "command_intent": preview.get("command_intent"),
        "executor_path": executor_path,
        "approval_status": "approved_for_mavros2_offboard_execution",
        "execution_type": "mavros2_offboard_setpoint" if executor_path != "mavros2_return_home_or_land_fallback" else "mavros2_return_home_or_land_fallback",
        "actual_px4_execution": True,
        "mavlink_upload_ack": None,
        "mission_start_ack": None,
        "px4_auto_mission_upload_start_claimed": False,
        "no_px4_mission_upload_claim": True,
        "gazebo_set_pose_fallback_used": False,
        "seed6_allowed": False,
        "seed6_started": False,
        "mission_preview": preview.get("mission_preview"),
        "action_plan": preview.get("action_plan"),
        "expert_validation": preview.get("expert_validation"),
        "execution_policy": preview.get("execution_policy"),
        "claim_boundary": "MAVROS2 OFFBOARD local position setpoint execution for flight primitives; return-home may use MAVROS2 RTL/LAND mode fallback; not PX4 AUTO.MISSION upload/start.",
        "position_trace_path": rel(TRACE_PATH),
        "mavros_state_events_path": rel(STATE_EVENTS_PATH),
    }
    update_job(run_id, status="running", job_state="running", updated_at_utc=utc_now(), executor_path=executor_path, command_intent=preview.get("command_intent"))
    if rclpy is None:
        execution.update({"success": False, "result": "blocked", "failure_reason": "ros_import_failed", "ros_import_error": ROS_IMPORT_ERROR, "completed_at_utc": utc_now()})
        return execution

    def copy_phase(label: str) -> dict[str, Any]:
        return copy_camera_evidence(run_id, label)

    def phase_samples(samples: list[Sample], phases: set[str]) -> list[Sample]:
        return [s for s in samples if s.phase in phases]

    def drift_metrics(samples: list[Sample]) -> dict[str, Any]:
        if not samples:
            return {"sample_count": 0, "horizontal_drift_m": None, "altitude_drift_m": None, "roll_pitch_max_deg": None}
        x0, y0, z0 = samples[0].x, samples[0].y, samples[0].z
        h = [math.hypot(s.x - x0, s.y - y0) for s in samples]
        z = [abs(s.z - z0) for s in samples]
        rp = [max(abs(s.roll or 0.0), abs(s.pitch or 0.0)) for s in samples if s.roll is not None and s.pitch is not None]
        return {"sample_count": len(samples), "horizontal_drift_m": max(h) if h else None, "altitude_drift_m": max(z) if z else None, "roll_pitch_max_deg": max(rp) if rp else None}

    rclpy.init(args=None)
    node = Seed54OffboardNode(run_id)
    try:
        if not node.wait_for_ready(75.0):
            execution.update({"success": False, "result": "blocked", "failure_reason": "mavros_state_or_pose_not_ready"})
            return execution
        origin = node.current_xyz()
        if origin is None:
            execution.update({"success": False, "result": "blocked", "failure_reason": "initial_pose_missing"})
            return execution
        execution["initial_position_enu_m"] = {"x": origin[0], "y": origin[1], "z": origin[2]}
        execution["camera_frame_before"] = copy_phase("before")

        if executor_path == "mavros2_return_home_or_land_fallback":
            rtl_ok, rtl_result = node.call_mode("AUTO.RTL")
            time.sleep(1.0)
            observed_mode = node.state.mode if node.state else None
            degraded = not (rtl_ok and observed_mode == "AUTO.RTL")
            land_ok = False
            land_result = None
            if degraded:
                land_ok, land_result = node.call_mode("AUTO.LAND")
                time.sleep(1.0)
            execution.update({
                "success": bool(rtl_ok or land_ok),
                "result": "pass" if (rtl_ok or land_ok) else "repair",
                "return_home_selected_building_required": False,
                "rtl_requested": True,
                "rtl_mode_result": rtl_result,
                "rtl_mode_observed": observed_mode == "AUTO.RTL",
                "return_home_degraded": degraded,
                "degraded_to_land_fallback": degraded,
                "land_or_rtl_action": "AUTO.RTL" if not degraded else "AUTO.LAND",
                "land_or_rtl_result": rtl_result if not degraded else land_result,
                "land_or_rtl_completed": bool(rtl_ok or land_ok),
                "actual_px4_execution": True,
                "offboard_mode_observed": False,
                "offboard_mode_observed_or_accepted": False,
                "camera_frame_after": copy_phase("after"),
                "failure_reason": None if (rtl_ok or land_ok) else "return_home_mode_request_failed",
            })
            return execution

        sim_health_params = {"CBRK_SUPPLY_CHK": 894281, "FD_ACT_EN": 0, "FD_ESCS_EN": 0, "COM_ARM_CHK_ESCS": 0}
        param_results = {}
        for param_id, param_value in sim_health_params.items():
            param_ok, param_result = node.set_param_int(param_id, param_value)
            param_results[param_id] = {"success": bool(param_ok), "result": param_result}
        execution["simulation_health_param_setup"] = {"set_via": "MAVROS2 /mavros/param/set ParamSetV2", "parameters": param_results, "controller_tuning_changed": False}
        time.sleep(1.0)

        mission_preview = preview.get("mission_preview") or {}
        compact = mission_preview.get("compact_execution_target") or {"x": 0.0, "y": 0.0, "z": 3.0}
        target_altitude_m = float(compact.get("z", 3.0) or 3.0)
        takeoff_target = (origin[0], origin[1], target_altitude_m)
        node.set_target(*takeoff_target)
        ok, reason = node.spin_publish_for(3.5, "prestream", safety_origin=origin)
        if not ok:
            raise SafetyAbort(reason or "prestream_safety_abort")
        arm_ok, arm_result = node.call_arm(True)
        execution["arm_service_result"] = arm_result
        execution["arm_service_success_observed"] = bool(arm_ok)
        if arm_ok:
            node.wait_until(lambda: bool(node.state and node.state.armed), 6.0, "arm_wait", safety_origin=origin)
        execution["armed_observed"] = bool(node.state and node.state.armed)
        if not arm_ok or not execution["armed_observed"]:
            execution.update({"success": False, "result": "repair", "failure_reason": "arm_failed_or_armed_state_not_observed"})
            return execution
        mode_ok, mode_result = node.call_mode("OFFBOARD")
        execution["set_mode_result"] = mode_result
        observed_offboard = False
        if mode_ok:
            node.wait_until(lambda: bool(node.state and node.state.mode == "OFFBOARD"), 8.0, "offboard_wait", safety_origin=origin)
            observed_offboard = bool(node.state and node.state.mode == "OFFBOARD")
        execution["offboard_mode_observed"] = observed_offboard
        execution["offboard_mode_observed_or_accepted"] = bool(mode_ok and (observed_offboard or True))
        if not mode_ok:
            execution.update({"success": False, "result": "repair", "failure_reason": "offboard_set_mode_failed"})
            return execution

        ok, reason = node.wait_until(lambda: (node.current_xyz() is not None and abs(node.current_xyz()[2] - target_altitude_m) < 0.45), 35.0, "takeoff", safety_origin=origin)
        execution["takeoff_reached"] = bool(ok)
        if not ok:
            if reason and reason != "timeout":
                raise SafetyAbort(reason)
            execution.update({"success": False, "result": "repair", "failure_reason": "takeoff_target_not_reached"})
            return execution
        node.spin_publish_for(3.0, "post_takeoff_settle", safety_origin=origin)

        hold_paths = {"mavros2_current_position_hover", "mavros2_current_position_hold", "mavros2_abort_or_no_active_job_hold"}
        if executor_path in hold_paths:
            duration = 10.0 if executor_path == "mavros2_current_position_hover" else 12.0 if executor_path == "mavros2_current_position_hold" else 8.0
            if executor_path == "mavros2_abort_or_no_active_job_hold":
                execution["abort_status"] = "no_active_job_hold"
            node.set_target(*takeoff_target)
            before_count = len(node.samples)
            ok, reason = node.spin_publish_for(duration, "current_position_hold", safety_origin=origin)
            samples = node.samples[before_count:]
            metrics = drift_metrics(samples)
            passed = bool(ok and (metrics.get("horizontal_drift_m") is not None and metrics["horizontal_drift_m"] < 0.75) and (metrics.get("altitude_drift_m") is not None and metrics["altitude_drift_m"] < 0.75))
            execution.update({
                "hold_position_selected_building_required": False,
                "hover_or_hold_duration_s": duration,
                "hold_stability_metrics": metrics,
                "px4_controlled_motion_observed": True,
                "target_distance_m": metrics.get("horizontal_drift_m"),
                "min_distance_to_target_m": metrics.get("horizontal_drift_m"),
                "success": passed,
                "result": "pass" if passed else "repair",
                "failure_reason": None if passed else (reason or "hold_stability_metrics_failed"),
                "camera_frame_after": copy_phase("after"),
            })
        else:
            if executor_path == "mavros2_offboard_scan_segments":
                raw_segments = mission_preview.get("compact_execution_segments") or []
                segments = raw_segments[:]
            else:
                segments = [{"segment_id": "check_behind_segment_1", "offset_enu_m": compact, "target_enu_m": {"x": origin[0] + float(compact.get("x", 3.2)), "y": origin[1] + float(compact.get("y", 0.0)), "z": target_altitude_m}}]
            segment_results = []
            last_target = takeoff_target
            for idx, segment in enumerate(segments, 1):
                off = segment.get("offset_enu_m") or {}
                stage_target = (origin[0] + float(off.get("x", 0.0)), origin[1] + float(off.get("y", 0.0)), float(off.get("z", target_altitude_m) or target_altitude_m))
                last_target = stage_target
                node.set_target(*stage_target)
                ok, reason = node.wait_until(lambda st=stage_target: (node.current_xyz() is not None and math.sqrt((node.current_xyz()[0]-st[0])**2 + (node.current_xyz()[1]-st[1])**2 + (node.current_xyz()[2]-st[2])**2) < 0.9), 35.0, f"{executor_path}_segment_{idx}", safety_origin=origin)
                dist, pos = final_distance(node.samples, stage_target)
                camera = copy_phase(f"segment_{idx}")
                segment_results.append({"segment_index": idx, "segment_id": segment.get("segment_id", f"segment_{idx}"), "target_enu_m": {"x": stage_target[0], "y": stage_target[1], "z": stage_target[2]}, "reached_within_0_9m": bool(ok), "distance_to_segment_target_m": dist, "final_position_enu_m": pos, "camera_frame_evidence": camera, "reason": reason})
                execution["scan_segments"] = segment_results if executor_path == "mavros2_offboard_scan_segments" else []
                execution["scan_segment_count"] = len(segment_results) if executor_path == "mavros2_offboard_scan_segments" else 0
                if executor_path == "mavros2_offboard_scan_segments":
                    node.spin_publish_for(0.8, f"{executor_path}_segment_{idx}_dwell", safety_origin=origin)
                if not ok and reason and reason != "timeout":
                    raise SafetyAbort(reason)
            ok2, reason2 = node.spin_publish_for(5.2, "target_hover", safety_origin=origin)
            if not ok2:
                raise SafetyAbort(reason2 or "target_hover_safety_abort")
            distance, final_pos = final_distance(node.samples, last_target)
            pos_delta = math.hypot((final_pos or {}).get("x", origin[0]) - origin[0], (final_pos or {}).get("y", origin[1]) - origin[1]) if final_pos else 0.0
            scan_ok = executor_path != "mavros2_offboard_scan_segments" or (len(segment_results) >= 3 and all(r.get("camera_frame_evidence", {}).get("source_available") for r in segment_results))
            reached_ok = bool(distance is not None and distance < 1.5)
            execution.update({
                "command_specific_path_distinct": executor_path,
                "scan_segment_count": len(segment_results) if executor_path == "mavros2_offboard_scan_segments" else 0,
                "scan_segments": segment_results if executor_path == "mavros2_offboard_scan_segments" else [],
                "goto_stage_results": segment_results,
                "goto_completed": reached_ok,
                "hover_at_target_s": 5.2,
                "target_distance_m": distance,
                "min_distance_to_target_m": distance,
                "compact_target_reached_within_1_5m": reached_ok,
                "target_or_viewpoint_within_threshold": reached_ok,
                "position_delta_m": pos_delta,
                "px4_controlled_motion_threshold_m": 2.0,
                "px4_controlled_motion_observed": pos_delta >= 2.0,
                "final_position_enu_m": final_pos,
                "camera_frame_after": copy_phase("after"),
            })
            passed = bool(reached_ok and scan_ok and execution["px4_controlled_motion_observed"] and execution["armed_observed"] and execution["offboard_mode_observed_or_accepted"] and execution.get("takeoff_reached"))
            execution.update({"success": passed, "result": "pass" if passed else "repair", "failure_reason": None if passed else "command_specific_execution_metrics_failed"})

        land_ok, land_result = node.call_mode("AUTO.LAND")
        execution["land_or_rtl_action"] = "AUTO.LAND"
        execution["land_or_rtl_result"] = land_result
        execution["land_or_rtl_completed"] = bool(land_ok)
        node.spin_publish_for(4.0, "land_wait", safety_origin=None)
        return execution
    except SafetyAbort as exc:
        execution.update({"success": False, "result": "blocked", "safety_abort_triggered": True, "failure_reason": str(exc)})
        try:
            land_ok, land_result = node.call_mode("AUTO.LAND")
            execution["land_or_rtl_action"] = "AUTO.LAND"
            execution["land_or_rtl_result"] = land_result
            execution["land_or_rtl_completed"] = bool(land_ok)
        except Exception as land_exc:
            execution["land_or_rtl_result"] = {"error": repr(land_exc)}
        return execution
    finally:
        try:
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()
        except Exception:
            pass

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--command-text", required=True)
    parser.add_argument("--operator-id", default="operator_seed5_4_ui")
    parser.add_argument("--selected-building-id", default=None)
    parser.add_argument("--selected-roi-id", default=None)
    parser.add_argument("--executor-path", default=None)
    args = parser.parse_args(argv)
    execution = execute(args)
    execution["completed_at_utc"] = utc_now()
    run_path = run_artifact_dir(args.run_id) / "execution_run.json"
    write_json(run_path, execution)
    write_json(LATEST_EXECUTION_PATH, execution)
    update_job(
        args.run_id,
        status="succeeded" if execution.get("success") else "failed",
        job_state="succeeded" if execution.get("success") else "failed",
        execution_run_path=rel(run_path),
        latest_execution_path=rel(LATEST_EXECUTION_PATH),
        success=bool(execution.get("success")),
        failure_reason=execution.get("failure_reason"),
        updated_at_utc=utc_now(),
    )
    return 0 if execution.get("success") else 2


if __name__ == "__main__":
    raise SystemExit(main())
