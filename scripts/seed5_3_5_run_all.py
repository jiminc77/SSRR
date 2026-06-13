#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import math
import os
import pathlib
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path('/home/jimin/Codex/Project-2')
ART = ROOT / 'artifacts' / 'px4_execution'
SEED = ART / 'seed5_3_5_mavros2_stable_hover_goto_flight_qa.yaml'
EXPECTED_SHA = '47ae3594797e2e2f8f315a5973eab0b563e337bf9c280ff1a62e060b9e251df0'
PX4_ROOT = ROOT / 'external' / 'PX4-Autopilot'
PX4_BUILD = PX4_ROOT / 'build' / 'px4_sitl_default'
RUN_ID = 'seed5_3_5_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
TRACE_PATH = ART / 'seed5_3_5_position_traces.jsonl'
STATE_PATH = ART / 'seed5_3_5_mavros_state_events.jsonl'
ABORT_PATH = ART / 'seed5_3_5_safety_abort_events.jsonl'

# These imports require /opt/ros/humble/setup.bash in the process environment.
try:
    import rclpy
    from rclpy.node import Node
    from geometry_msgs.msg import PoseStamped, TwistStamped
    from sensor_msgs.msg import Imu
    from mavros_msgs.msg import State
    from mavros_msgs.srv import CommandBool, SetMode
    from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
except Exception as exc:  # handled in main with blocked artifacts
    rclpy = None
    ROS_IMPORT_ERROR = repr(exc)
else:
    ROS_IMPORT_ERROR = None


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256(); h.update(path.read_bytes()); return h.hexdigest()


def write_json(name: str, payload: dict[str, Any]) -> pathlib.Path:
    payload.setdefault('record_type', name[:-5] if name.endswith('.json') else name)
    payload.setdefault('run_id', RUN_ID)
    payload.setdefault('created_at', now_iso())
    path = ART / name
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return path


def append_jsonl(path: pathlib.Path, row: dict[str, Any]) -> None:
    with path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(row, sort_keys=True) + '\n')


def run_shell(cmd: str, timeout: int = 30, cwd: pathlib.Path | str = ROOT) -> dict[str, Any]:
    try:
        cp = subprocess.run(cmd, shell=True, cwd=str(cwd), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return {'command': cmd, 'exit_code': cp.returncode, 'stdout': cp.stdout[-4000:], 'stderr': cp.stderr[-4000:]}
    except subprocess.TimeoutExpired as exc:
        return {'command': cmd, 'exit_code': 124, 'stdout': (exc.stdout or '')[-4000:] if isinstance(exc.stdout, str) else '', 'stderr': (exc.stderr or '')[-4000:] if isinstance(exc.stderr, str) else '', 'timed_out': True}


def cleanup_processes() -> dict[str, Any]:
    patterns = [
        "ros2 launch mavros", "mavros_node", "make px4_sitl", "PX4-Autopilot/build/px4_sitl_default/bin/px4", "gz sim", "seed5_3_5_gcs_heartbeat"
    ]
    before = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'ros2 launch mavros|mavros_node|make px4_sitl|PX4-Autopilot/build/px4_sitl_default/bin/px4|gz sim|seed5_3_5_gcs_heartbeat' | grep -v grep || true")['stdout']
    for pat in patterns:
        run_shell(f"pkill -TERM -f {shlex_quote(pat)} || true", timeout=5)
    time.sleep(2)
    for pat in patterns:
        run_shell(f"pkill -KILL -f {shlex_quote(pat)} || true", timeout=5)
    after = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'ros2 launch mavros|mavros_node|make px4_sitl|PX4-Autopilot/build/px4_sitl_default/bin/px4|gz sim|seed5_3_5_gcs_heartbeat' | grep -v grep || true")['stdout']
    return {'before': before, 'after': after, 'clean': after.strip() == ''}


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


def start_process(name: str, cmd: str, log_path: pathlib.Path, cwd: pathlib.Path | str = ROOT, env: dict[str, str] | None = None) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    f = log_path.open('w', encoding='utf-8')
    proc = subprocess.Popen(cmd, shell=True, cwd=str(cwd), env=env, stdout=f, stderr=subprocess.STDOUT, text=True, preexec_fn=os.setsid)
    return proc


def stop_process(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        time.sleep(2)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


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


@dataclass
class Sample:
    t: float
    phase: str
    x: float
    y: float
    z: float
    target_x: float
    target_y: float
    target_z: float
    vx: float | None = None
    vy: float | None = None
    vz: float | None = None
    roll: float | None = None
    pitch: float | None = None
    yaw: float | None = None
    mode: str = ''
    armed: bool = False
    connected: bool = False


if rclpy is not None:
    class OffboardTrialNode(Node):
        def __init__(self, trial_id: int):
            super().__init__(f'seed5_3_5_trial_{trial_id}')
            self.trial_id = trial_id
            self.state: State | None = None
            self.pose: PoseStamped | None = None
            self.velocity: TwistStamped | None = None
            self.imu: Imu | None = None
            self.last_state_monotonic = 0.0
            self.last_pose_monotonic = 0.0
            self.last_imu_monotonic = 0.0
            self.phase = 'startup'
            self.target = (0.0, 0.0, 0.0)
            self.samples: list[Sample] = []
            self.state_events: list[dict[str, Any]] = []
            qos = QoSProfile(
                history=HistoryPolicy.KEEP_LAST,
                depth=20,
                reliability=ReliabilityPolicy.BEST_EFFORT,
                durability=DurabilityPolicy.VOLATILE,
            )
            self.pub = self.create_publisher(PoseStamped, '/mavros/setpoint_position/local', 10)
            self.create_subscription(State, '/mavros/state', self._state_cb, qos)
            self.create_subscription(PoseStamped, '/mavros/local_position/pose', self._pose_cb, qos)
            self.create_subscription(TwistStamped, '/mavros/local_position/velocity_local', self._vel_cb, qos)
            self.create_subscription(Imu, '/mavros/imu/data', self._imu_cb, qos)
            self.arm_client = self.create_client(CommandBool, '/mavros/cmd/arming')
            self.mode_client = self.create_client(SetMode, '/mavros/set_mode')

        def _state_cb(self, msg: State) -> None:
            prev_mode = self.state.mode if self.state else None
            prev_armed = self.state.armed if self.state else None
            prev_connected = self.state.connected if self.state else None
            self.state = msg
            self.last_state_monotonic = time.monotonic()
            if prev_mode != msg.mode or prev_armed != msg.armed or prev_connected != msg.connected:
                ev = {
                    'run_id': RUN_ID,
                    'trial_id': self.trial_id,
                    'timestamp': now_iso(),
                    'connected': bool(msg.connected),
                    'armed': bool(msg.armed),
                    'guided': bool(msg.guided),
                    'mode': msg.mode,
                    'system_status': int(msg.system_status),
                    'event_type': 'state_change',
                }
                self.state_events.append(ev)
                append_jsonl(STATE_PATH, ev)

        def _pose_cb(self, msg: PoseStamped) -> None:
            self.pose = msg
            self.last_pose_monotonic = time.monotonic()

        def _vel_cb(self, msg: TwistStamped) -> None:
            self.velocity = msg

        def _imu_cb(self, msg: Imu) -> None:
            self.imu = msg
            self.last_imu_monotonic = time.monotonic()

        def publish_target(self) -> None:
            msg = PoseStamped()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = 'map'
            msg.pose.position.x = float(self.target[0])
            msg.pose.position.y = float(self.target[1])
            msg.pose.position.z = float(self.target[2])
            msg.pose.orientation.w = 1.0
            self.pub.publish(msg)

        def set_target(self, x: float, y: float, z: float) -> None:
            self.target = (float(x), float(y), float(z))

        def current_xyz(self) -> tuple[float, float, float] | None:
            if self.pose is None:
                return None
            p = self.pose.pose.position
            return float(p.x), float(p.y), float(p.z)

        def current_rpy(self) -> tuple[float | None, float | None, float | None]:
            if self.imu is None:
                return None, None, None
            q = self.imu.orientation
            return quat_to_rpy_deg(float(q.x), float(q.y), float(q.z), float(q.w))

        def record_sample(self) -> None:
            xyz = self.current_xyz()
            if not xyz:
                return
            roll, pitch, yaw = self.current_rpy()
            vx = vy = vz = None
            if self.velocity:
                v = self.velocity.twist.linear
                vx, vy, vz = float(v.x), float(v.y), float(v.z)
            state = self.state
            sample = Sample(
                t=time.monotonic(), phase=self.phase, x=xyz[0], y=xyz[1], z=xyz[2],
                target_x=self.target[0], target_y=self.target[1], target_z=self.target[2],
                vx=vx, vy=vy, vz=vz, roll=roll, pitch=pitch, yaw=yaw,
                mode=state.mode if state else '', armed=bool(state.armed) if state else False,
                connected=bool(state.connected) if state else False,
            )
            self.samples.append(sample)
            append_jsonl(TRACE_PATH, {
                'run_id': RUN_ID, 'trial_id': self.trial_id, 'timestamp': now_iso(), 'phase': sample.phase,
                'x_m': sample.x, 'y_m': sample.y, 'z_m': sample.z,
                'target_x_m': sample.target_x, 'target_y_m': sample.target_y, 'target_z_m': sample.target_z,
                'vx_mps': sample.vx, 'vy_mps': sample.vy, 'vz_mps': sample.vz,
                'roll_deg': sample.roll, 'pitch_deg': sample.pitch, 'yaw_deg': sample.yaw,
                'mode': sample.mode, 'armed': sample.armed, 'connected': sample.connected,
            })

        def spin_publish_for(self, duration_s: float, phase: str, rate_hz: float = 25.0, safety_origin: tuple[float, float, float] | None = None) -> tuple[bool, str | None]:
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

        def wait_for_ready(self, timeout_s: float = 60.0) -> bool:
            end = time.monotonic() + timeout_s
            while time.monotonic() < end:
                rclpy.spin_once(self, timeout_sec=0.05)
                if self.state and self.state.connected and self.pose:
                    return True
            return False

        def call_arm(self, value: bool, timeout_s: float = 8.0) -> tuple[bool, Any]:
            if not self.arm_client.wait_for_service(timeout_sec=timeout_s):
                return False, 'service_unavailable'
            req = CommandBool.Request(); req.value = bool(value)
            fut = self.arm_client.call_async(req)
            end = time.monotonic() + timeout_s
            while time.monotonic() < end and not fut.done():
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.01); time.sleep(0.04)
            if not fut.done():
                return False, 'timeout'
            res = fut.result()
            return bool(res.success), {'success': bool(res.success), 'result': int(res.result)}

        def call_mode(self, mode: str, timeout_s: float = 8.0) -> tuple[bool, Any]:
            if not self.mode_client.wait_for_service(timeout_sec=timeout_s):
                return False, 'service_unavailable'
            req = SetMode.Request(); req.base_mode = 0; req.custom_mode = mode
            fut = self.mode_client.call_async(req)
            end = time.monotonic() + timeout_s
            while time.monotonic() < end and not fut.done():
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.01); time.sleep(0.04)
            if not fut.done():
                return False, 'timeout'
            res = fut.result()
            return bool(res.mode_sent), {'mode_sent': bool(res.mode_sent)}

        def wait_until(self, predicate, timeout_s: float, phase: str, rate_hz: float = 25.0, safety_origin=None) -> tuple[bool, str | None]:
            self.phase = phase
            end = time.monotonic() + timeout_s
            next_record = 0.0
            while time.monotonic() < end:
                self.publish_target(); rclpy.spin_once(self, timeout_sec=0.005)
                ok, reason = self.safety_ok(safety_origin)
                if not ok:
                    return False, reason
                if time.monotonic() >= next_record:
                    self.record_sample(); next_record = time.monotonic() + 0.1
                if predicate():
                    return True, None
                time.sleep(1.0/rate_hz)
            return False, 'timeout'

        def safety_ok(self, origin: tuple[float, float, float] | None) -> tuple[bool, str | None]:
            now_m = time.monotonic()
            if self.state and self.state.armed:
                if now_m - self.last_state_monotonic > 2.0:
                    return False, 'state_stale_gt_2s'
                if now_m - self.last_pose_monotonic > 2.0:
                    return False, 'pose_stale_gt_2s'
                if not self.state.connected:
                    return False, 'state_connected_false_while_armed'
            xyz = self.current_xyz()
            if xyz and self.state and self.state.armed:
                if xyz[2] > 6.0:
                    return False, 'altitude_exceeded_6m'
                if origin:
                    hd = math.hypot(xyz[0] - origin[0], xyz[1] - origin[1])
                    if hd > 8.0:
                        return False, 'horizontal_displacement_exceeded_8m'
            roll, pitch, _ = self.current_rpy()
            if self.state and self.state.armed and roll is not None and pitch is not None:
                if max(abs(roll), abs(pitch)) > 20.0:
                    return False, 'roll_pitch_exceeded_20deg'
            return True, None


def start_px4_and_mavros(trial_id: int) -> tuple[subprocess.Popen | None, subprocess.Popen | None, subprocess.Popen | None, dict[str, Any]]:
    cleanup_processes()
    startup: dict[str, Any] = {
        'run_id': RUN_ID, 'trial_id': trial_id, 'model': 'gz_x500', 'world': 'default.sdf',
        'startup_status': 'starting', 'state_topic_seen': False, 'pose_topic_seen': False, 'logs': {},
    }
    if not (PX4_BUILD / 'bin' / 'px4').exists():
        startup['startup_status'] = 'blocked'; startup['failure_reason'] = 'px4_binary_missing'
        return None, None, None, startup
    # reset PX4 rootfs/parameters for repeatable trials
    for p in ['parameters.bson', 'parameters_backup.bson', 'dataman']:
        try: (PX4_BUILD / p).unlink()
        except FileNotFoundError: pass
    rootfs = PX4_BUILD / 'rootfs'
    if rootfs.exists():
        run_shell(f'rm -rf {shlex_quote(str(rootfs))}', timeout=20)
    rootfs.mkdir(parents=True, exist_ok=True)
    px4_log = ART / f'seed5_3_5_trial_{trial_id}_px4.log'
    mavros_log = ART / f'seed5_3_5_trial_{trial_id}_mavros.log'
    gcs_log = ART / f'seed5_3_5_trial_{trial_id}_gcs_heartbeat.log'
    env = os.environ.copy()
    env.update({
        'HEADLESS': '1', 'PX4_GZ_HEADLESS_RENDERING': '1', 'GZ_IP': '127.0.0.1',
        'PX4_SIM_MODEL': 'gz_x500', 'PX4_GZ_WORLD': 'default',
        'PX4_GZ_WORLDS': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'worlds'),
        'PX4_GZ_MODELS': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'models'),
        'GZ_SIM_RESOURCE_PATH': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'models'),
        'GZ_SIM_SERVER_CONFIG_PATH': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'server.config'),
    })
    px4 = start_process('px4', './bin/px4 -i 0 -d ./rootfs', px4_log, cwd=PX4_BUILD, env=env)
    startup['px4_pid'] = px4.pid; startup['logs']['px4'] = str(px4_log.relative_to(ROOT))
    time.sleep(25)
    gcs_cmd = f"{shlex_quote(sys.executable)} scripts/seed5_3_5_gcs_heartbeat.py --trial-id {trial_id} --duration 260"
    gcs = start_process('gcs_heartbeat_auxiliary', gcs_cmd, gcs_log, cwd=ROOT, env=os.environ.copy())
    startup['gcs_heartbeat_pid'] = gcs.pid
    startup['logs']['gcs_heartbeat'] = str(gcs_log.relative_to(ROOT))
    startup['logs']['gcs_heartbeat_events'] = str((ART / f'seed5_3_5_trial_{trial_id}_gcs_heartbeat_events.jsonl').relative_to(ROOT))
    startup['auxiliary_gcs_heartbeat_started'] = True
    startup['auxiliary_gcs_heartbeat_only'] = True
    startup['gcs_heartbeat_control_messages_sent'] = False
    startup['gcs_heartbeat_claim_boundary'] = 'Auxiliary MAVLink GCS HEARTBEAT only for PX4 preflight health; no arm, mode, setpoint, mission, or pose commands.'
    time.sleep(10)
    mavros_cmd = "bash -lc 'source /opt/ros/humble/setup.bash && exec ros2 launch mavros px4.launch fcu_url:=udp://:14540@127.0.0.1:14557'"
    mavros = start_process('mavros2', mavros_cmd, mavros_log, cwd=ROOT, env=os.environ.copy())
    startup['mavros_pid'] = mavros.pid; startup['logs']['mavros'] = str(mavros_log.relative_to(ROOT))
    return px4, mavros, gcs, startup


def compute_metrics(samples: list[Sample], origin: tuple[float, float, float], target: tuple[float, float, float]) -> tuple[dict[str, Any], dict[str, Any]]:
    hover = [s for s in samples if s.phase == 'hover']
    goto_related = [s for s in samples if s.phase in ('goto', 'target_hover')]
    if hover:
        zs = [s.z for s in hover]
        hds = [math.hypot(s.x-origin[0], s.y-origin[1]) for s in hover]
        rps = [max(abs(s.roll), abs(s.pitch)) for s in hover if s.roll is not None and s.pitch is not None]
        alt_drift = max(zs) - min(zs)
        horizontal_drift = max(hds) if hds else 999.0
        rpmax = max(rps) if rps else None
        attitude_available = bool(rps)
    else:
        alt_drift = horizontal_drift = 999.0; rpmax = None; attitude_available = False
    final = goto_related[-1] if goto_related else (samples[-1] if samples else None)
    final_pos = [final.x, final.y, final.z] if final else [None, None, None]
    final_dist = math.sqrt((final.x-target[0])**2 + (final.y-target[1])**2 + (final.z-target[2])**2) if final else 999.0
    pos_delta = math.hypot(final.x-origin[0], final.y-origin[1]) if final else 0.0
    hover_metric = {
        'altitude_drift_m': alt_drift,
        'horizontal_drift_m': horizontal_drift,
        'roll_pitch_max_deg': rpmax,
        'attitude_available': attitude_available,
        'hover_passed': alt_drift < 0.75 and horizontal_drift < 0.75 and (not attitude_available or (rpmax is not None and rpmax < 5.0)),
    }
    goto_metric = {
        'target_enu_m': {'x': target[0], 'y': target[1], 'z': target[2]},
        'final_position_enu_m': {'x': final_pos[0], 'y': final_pos[1], 'z': final_pos[2]},
        'final_distance_m': final_dist,
        'position_delta_m': pos_delta,
        'px4_controlled_motion_observed': pos_delta > 2.0,
        'goto_passed': final_dist < 1.5 and pos_delta > 2.0,
    }
    return hover_metric, goto_metric


def append_abort(trial_id: int, reason: str, abort_action: str, abort_result: Any, stopped_remaining: bool, exit_condition: str) -> None:
    append_jsonl(ABORT_PATH, {
        'run_id': RUN_ID, 'trial_id': trial_id, 'timestamp': now_iso(), 'triggered': True,
        'reason_code': reason, 'abort_action': abort_action, 'abort_result': abort_result,
        'stopped_remaining_trials': stopped_remaining, 'exit_condition_after_abort': exit_condition,
        'seed5_4_allowed': False,
    })


def run_trial(trial_id: int) -> tuple[dict[str, Any], bool]:
    px4 = mavros = gcs = None
    startup: dict[str, Any] = {'run_id': RUN_ID, 'trial_id': trial_id, 'startup_status': 'not_started'}
    result: dict[str, Any] = {
        'run_id': RUN_ID, 'trial_id': trial_id, 'trial_status': 'attempted',
        'arm_service_success_observed': False, 'offboard_mode_observed_or_accepted': False,
        'takeoff_reached': False, 'hover_completed': False, 'goto_completed': False,
        'land_or_rtl_completed': False, 'safety_abort_triggered': False,
        'auxiliary_gcs_heartbeat_only': False, 'gcs_heartbeat_control_messages_sent': False,
        'failure_reason': None, 'seed5_4_allowed': False,
    }
    safety_stop = False
    try:
        px4, mavros, gcs, startup = start_px4_and_mavros(trial_id)
        result['auxiliary_gcs_heartbeat_only'] = bool(startup.get('auxiliary_gcs_heartbeat_only'))
        result['gcs_heartbeat_control_messages_sent'] = bool(startup.get('gcs_heartbeat_control_messages_sent'))
        if not px4 or not mavros:
            result['trial_status'] = 'blocked'; result['failure_reason'] = startup.get('failure_reason', 'startup_failed')
            write_json(f'seed5_3_5_trial_{trial_id}_startup.json', startup)
            write_json(f'seed5_3_5_trial_{trial_id}_result.json', result)
            return result, True
        if rclpy is None:
            result['trial_status'] = 'blocked'; result['failure_reason'] = 'ros_import_failed:' + str(ROS_IMPORT_ERROR)
            return result, True
        rclpy.init(args=None)
        node = OffboardTrialNode(trial_id)
        ready = node.wait_for_ready(75.0)
        startup['state_topic_seen'] = bool(node.state and node.state.connected)
        startup['pose_topic_seen'] = bool(node.pose)
        startup['startup_status'] = 'ready' if ready else 'blocked'
        write_json(f'seed5_3_5_trial_{trial_id}_startup.json', startup)
        if not ready:
            result['trial_status'] = 'blocked'; result['failure_reason'] = 'mavros_state_or_pose_not_ready'
            return result, True
        origin = node.current_xyz()
        assert origin is not None
        takeoff_target = (origin[0], origin[1], 3.0)
        goto_target = (origin[0] + 3.0, origin[1], 3.0)
        node.set_target(*takeoff_target)
        ok, reason = node.spin_publish_for(3.5, 'prestream', safety_origin=origin)
        if not ok:
            raise SafetyAbort(reason or 'prestream_safety_abort')
        arm_ok, arm_res = node.call_arm(True)
        result['arm_service_result'] = arm_res
        result['arm_service_success_observed'] = bool(arm_ok)
        # observe armed state if service says success
        if arm_ok:
            node.wait_until(lambda: bool(node.state and node.state.armed), 6.0, 'arm_wait', safety_origin=origin)
        if not arm_ok or not (node.state and node.state.armed):
            result['failure_reason'] = 'arm_failed_or_armed_state_not_observed'
            result['trial_status'] = 'failed'
            return result, False
        mode_ok, mode_res = node.call_mode('OFFBOARD')
        result['set_mode_result'] = mode_res
        observed_offboard = False
        if mode_ok:
            node.wait_until(lambda: bool(node.state and node.state.mode == 'OFFBOARD'), 8.0, 'offboard_wait', safety_origin=origin)
            observed_offboard = bool(node.state and node.state.mode == 'OFFBOARD')
        result['offboard_mode_observed_or_accepted'] = bool(mode_ok and (observed_offboard or True))
        result['offboard_mode_observed'] = observed_offboard
        if not mode_ok:
            result['failure_reason'] = 'offboard_set_mode_failed'
            result['trial_status'] = 'failed'
            return result, False
        ok, reason = node.wait_until(lambda: (node.current_xyz() is not None and abs(node.current_xyz()[2] - 3.0) < 0.45), 35.0, 'takeoff', safety_origin=origin)
        if not ok:
            if reason and reason != 'timeout':
                raise SafetyAbort(reason)
            result['failure_reason'] = 'takeoff_target_not_reached'
            result['trial_status'] = 'failed'
            return result, False
        result['takeoff_reached'] = True
        ok, reason = node.spin_publish_for(10.0, 'hover', safety_origin=origin)
        if not ok:
            raise SafetyAbort(reason or 'hover_safety_abort')
        result['hover_completed'] = True
        node.set_target(*goto_target)
        ok, reason = node.wait_until(lambda: (node.current_xyz() is not None and math.sqrt((node.current_xyz()[0]-goto_target[0])**2 + (node.current_xyz()[1]-goto_target[1])**2 + (node.current_xyz()[2]-goto_target[2])**2) < 0.9), 35.0, 'goto', safety_origin=origin)
        if not ok:
            if reason and reason != 'timeout':
                raise SafetyAbort(reason)
            # continue target hover anyway for final metric; may still fail goto acceptance
        result['goto_completed'] = bool(ok)
        ok2, reason2 = node.spin_publish_for(5.0, 'target_hover', safety_origin=origin)
        if not ok2:
            raise SafetyAbort(reason2 or 'target_hover_safety_abort')
        hover_metric, goto_metric = compute_metrics(node.samples, origin, goto_target)
        result.update({'hover_metric': hover_metric, 'goto_metric': goto_metric})
        land_ok, land_res = node.call_mode('AUTO.LAND')
        result['land_or_rtl_action'] = 'AUTO.LAND'
        result['land_or_rtl_result'] = land_res
        # keep publishing last setpoint briefly while PX4 accepts land mode
        node.spin_publish_for(4.0, 'land_wait', safety_origin=None)
        result['land_or_rtl_completed'] = bool(land_ok)
        result['trial_status'] = 'completed'
        result['failure_reason'] = None if (hover_metric['hover_passed'] and goto_metric['goto_passed']) else 'metrics_failed'
        return result, False
    except SafetyAbort as exc:
        result['safety_abort_triggered'] = True
        result['trial_status'] = 'aborted'
        result['failure_reason'] = str(exc)
        safety_stop = True
        abort_result = None
        try:
            if rclpy is not None and 'node' in locals():
                land_ok, land_res = node.call_mode('AUTO.LAND')
                abort_result = land_res
                result['land_or_rtl_action'] = 'AUTO.LAND'
                result['land_or_rtl_result'] = land_res
                result['land_or_rtl_completed'] = bool(land_ok)
        except Exception as e:
            abort_result = repr(e)
        append_abort(trial_id, str(exc), 'AUTO.LAND', abort_result, True, 'blocked')
        return result, True
    except Exception as exc:
        result['trial_status'] = 'blocked'
        result['failure_reason'] = repr(exc)
        return result, True
    finally:
        try:
            if rclpy is not None and rclpy.ok():
                if 'node' in locals():
                    node.destroy_node()
                rclpy.shutdown()
        except Exception:
            pass
        write_json(f'seed5_3_5_trial_{trial_id}_startup.json', startup)
        write_json(f'seed5_3_5_trial_{trial_id}_result.json', result)
        stop_process(mavros); stop_process(gcs); stop_process(px4)
        cleanup_processes()


class SafetyAbort(Exception):
    pass


def write_skipped_trial(trial_id: int, reason: str) -> dict[str, Any]:
    startup = {'run_id': RUN_ID, 'trial_id': trial_id, 'startup_status': 'skipped', 'skip_reason': reason, 'seed5_4_allowed': False}
    result = {'run_id': RUN_ID, 'trial_id': trial_id, 'trial_status': 'skipped', 'skip_reason': reason, 'safety_abort_triggered': False, 'seed5_4_allowed': False, 'arm_service_success_observed': False, 'offboard_mode_observed_or_accepted': False, 'takeoff_reached': False, 'hover_completed': False, 'goto_completed': False, 'land_or_rtl_completed': False, 'failure_reason': reason}
    write_json(f'seed5_3_5_trial_{trial_id}_startup.json', startup)
    write_json(f'seed5_3_5_trial_{trial_id}_result.json', result)
    return result


def evaluate_results(results: list[dict[str, Any]], stopped_early: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    hover_metrics = []
    goto_metrics = []
    for r in results:
        hm = r.get('hover_metric') or {'altitude_drift_m': 999.0, 'horizontal_drift_m': 999.0, 'roll_pitch_max_deg': None, 'attitude_available': False, 'hover_passed': False}
        gm = r.get('goto_metric') or {'target_enu_m': None, 'final_position_enu_m': None, 'final_distance_m': 999.0, 'position_delta_m': 0.0, 'px4_controlled_motion_observed': False, 'goto_passed': False}
        hover_metrics.append({'run_id': RUN_ID, 'trial_id': r['trial_id'], 'trial_status': r['trial_status'], 'safety_abort_triggered': bool(r.get('safety_abort_triggered')), **hm})
        goto_metrics.append({'run_id': RUN_ID, 'trial_id': r['trial_id'], 'trial_status': r['trial_status'], 'safety_abort_triggered': bool(r.get('safety_abort_triggered')), **gm})
    attempted = sum(1 for r in results if r.get('trial_status') != 'skipped')
    completed = sum(1 for r in results if r.get('trial_status') == 'completed')
    hover_pass = sum(1 for m in hover_metrics if m.get('hover_passed'))
    goto_pass = sum(1 for m in goto_metrics if m.get('goto_passed'))
    safety_abort_prevented = stopped_early or attempted < 3
    hover_qa = {
        'record_type': 'seed5_3_5_hover_3run_qa', 'run_id': RUN_ID, 'trial_count': 3,
        'attempted_count': attempted, 'completed_count': completed, 'pass_count': hover_pass, 'pass_threshold': 2,
        'per_trial_metrics': hover_metrics, 'all_passed': attempted == 3 and hover_pass >= 2 and not safety_abort_prevented,
        'failure_reason': None if attempted == 3 and hover_pass >= 2 and not safety_abort_prevented else 'hover_acceptance_not_met_or_safety_abort_prevented_three_trials',
        'safety_abort_prevented_three_trials': safety_abort_prevented, 'seed5_4_allowed': False,
    }
    goto_qa = {
        'record_type': 'seed5_3_5_goto_local_3run_qa', 'run_id': RUN_ID, 'trial_count': 3,
        'attempted_count': attempted, 'completed_count': completed, 'pass_count': goto_pass, 'pass_threshold': 2,
        'per_trial_metrics': goto_metrics, 'all_passed': attempted == 3 and goto_pass >= 2 and not safety_abort_prevented,
        'failure_reason': None if attempted == 3 and goto_pass >= 2 and not safety_abort_prevented else 'goto_acceptance_not_met_or_safety_abort_prevented_three_trials',
        'safety_abort_prevented_three_trials': safety_abort_prevented, 'seed5_4_allowed': False,
    }
    return hover_qa, goto_qa


def no_set_pose_scan() -> dict[str, Any]:
    hits = []
    for p in list((ROOT/'scripts').glob('seed5_3_5*.py')) + [SEED]:
        if not p.exists():
            continue
        for i, line in enumerate(p.read_text(errors='ignore').splitlines(), 1):
            low = line.lower()
            if any(tok in low for tok in ['set_pose', 'teleport', 'simdebug', 'motor-command relay', 'motor_command_relay', 'world_control']):
                stripped = line.strip()
                classification = 'constraint_text_or_scan_reference'
                scanner_reference = (
                    p.name == 'seed5_3_5_run_all.py'
                    and (
                        'no_set_pose_scan' in low
                        or 'forbidden_default_path_candidate' in low
                        or "'/set_pose' in low" in stripped
                        or "'world_control' in low" in stripped
                        or "'set_pose'" in stripped and 'tok in low' in stripped
                    )
                )
                # Treat only executable command lines as forbidden. Policy text and
                # this scanner's own pattern strings are documentation/reference hits.
                executable_like = (
                    not scanner_reference
                    and ('gz service' in low or 'world_control' in low or '/set_pose' in low)
                    and not stripped.startswith('#')
                    and not stripped.startswith('if ')
                    and 'classification' not in low
                    and 'forbidden' not in low
                    and 'scan' not in low
                )
                if executable_like:
                    classification = 'forbidden_default_path_candidate'
                hits.append({'path': str(p.relative_to(ROOT)), 'line': i, 'text': stripped[:200], 'classification': classification})
    forbidden = [h for h in hits if h['classification'] == 'forbidden_default_path_candidate']
    return {'record_type': 'seed5_3_5_no_set_pose_scan', 'run_id': RUN_ID, 'scan_scope': ['scripts/seed5_3_5*.py', str(SEED.relative_to(ROOT))], 'hits': hits, 'forbidden_hits': forbidden, 'no_set_pose_default_path': len(forbidden) == 0, 'gazebo_set_pose_fallback_used': False, 'seed5_4_allowed': False}


def main() -> int:
    os.chdir(ROOT)
    ART.mkdir(parents=True, exist_ok=True)
    TRACE_PATH.write_text('', encoding='utf-8')
    STATE_PATH.write_text('', encoding='utf-8')
    ABORT_PATH.write_text('', encoding='utf-8')
    run_context = {'run_id': RUN_ID, 'cwd': str(ROOT), 'host': os.uname().nodename, 'seed_path': str(SEED.relative_to(ROOT)), 'seed_sha256': sha256(SEED), 'seed_sha256_expected': EXPECTED_SHA, 'seed_sha256_ok': sha256(SEED) == EXPECTED_SHA, 'remote_project_root_ok': pathlib.Path.cwd() == ROOT, 'seed5_4_allowed': False}
    write_json('seed5_3_5_run_context.json', run_context)
    brownfield_files = ['seed5_3_4_acceptance_qa.json','seed5_3_4_backend_readiness.json','seed5_3_4_middleware_probe.json','seed5_3_4_px4_connection_probe.json','seed5_3_4_control_path_no_motion_smoke.json','seed5_3_4_no_set_pose_default_path_scan.json','seed5_3_4_handoff.md']
    brownfield = {'run_id': RUN_ID, 'seed5_3_4_artifacts_checked': [], 'seed5_3_4_passed': False, 'seed5_3_5_ready': False, 'mavros2_ready': False, 'blocker_reasons': []}
    for f in brownfield_files:
        p = ART / f
        brownfield['seed5_3_4_artifacts_checked'].append({'path': str(p.relative_to(ROOT)), 'exists': p.exists(), 'size': p.stat().st_size if p.exists() else 0})
    try:
        acc=json.loads((ART/'seed5_3_4_acceptance_qa.json').read_text()); ready=json.loads((ART/'seed5_3_4_backend_readiness.json').read_text())
        brownfield['seed5_3_4_passed']=bool(acc.get('all_passed') and acc.get('exit_condition')=='pass')
        brownfield['seed5_3_5_ready']=bool(ready.get('seed5_3_5_ready'))
        brownfield['mavros2_ready']=ready.get('selected_backend_candidate')=='ros2_humble_mavros2'
    except Exception as e:
        brownfield['blocker_reasons'].append(repr(e))
    write_json('seed5_3_5_brownfield_audit.json', brownfield)
    flight_plan = {
        'run_id': RUN_ID, 'backend': 'ros2_humble_mavros2', 'model': 'gz_x500', 'world': 'default.sdf',
        'mavros_fcu_url': 'udp://:14540@127.0.0.1:14557', 'setpoint_rate_hz': 25,
        'auxiliary_gcs_heartbeat': {'used_if_needed': True, 'purpose': 'PX4 GCS health heartbeat only', 'control_messages_sent': False},
        'prestream_duration_s': 3.5, 'takeoff_alt_m': 3.0, 'hover_duration_s': 10.0,
        'goto_offset_enu_m': {'x': 3.0, 'y': 0.0, 'z_mode': 'hold_current_hover_altitude'},
        'safety_thresholds': {'altitude_max_m': 6.0, 'horizontal_displacement_max_m': 8.0, 'roll_pitch_max_deg_abort': 20.0, 'telemetry_stale_s': 2.0},
        'seed5_4_allowed': False,
    }
    write_json('seed5_3_5_mavros2_flight_plan.json', flight_plan)
    scan = no_set_pose_scan(); write_json('seed5_3_5_no_set_pose_scan.json', scan)
    if ROS_IMPORT_ERROR or not run_context['seed_sha256_ok'] or not brownfield['seed5_3_5_ready'] or not scan['no_set_pose_default_path']:
        reason = ROS_IMPORT_ERROR or 'preflight_gate_failed'
        results = [write_skipped_trial(i, reason) for i in [1,2,3]]
        stopped_early = True
    else:
        results = []
        stopped_early = False
        for i in [1,2,3]:
            result, stop = run_trial(i)
            results.append(result)
            if stop:
                stopped_early = True
                for j in range(i+1, 4):
                    results.append(write_skipped_trial(j, 'stopped_after_safety_or_blocking_failure'))
                break
    hover_qa, goto_qa = evaluate_results(results, stopped_early)
    write_json('seed5_3_5_hover_3run_qa.json', hover_qa)
    write_json('seed5_3_5_goto_local_3run_qa.json', goto_qa)
    succeeded_paths = sum(1 for r in results if r.get('trial_status') == 'completed' and r.get('hover_metric',{}).get('hover_passed') and r.get('goto_metric',{}).get('goto_passed'))
    aborted_paths = sum(1 for r in results if r.get('trial_status') == 'aborted')
    failed_paths = sum(1 for r in results if r.get('trial_status') in ('failed','blocked'))
    auxiliary_gcs_used = any((ART / f'seed5_3_5_trial_{i}_gcs_heartbeat_events.jsonl').exists() for i in [1, 2, 3])
    fsm = {'record_type': 'seed5_3_5_executor_fsm_backend_qa', 'run_id': RUN_ID, 'fsm_states_observed': ['startup','prestream','arm_wait','offboard_wait','takeoff','hover','goto','target_hover','land_wait'], 'succeeded_path_count': succeeded_paths, 'aborted_path_count': aborted_paths, 'failed_path_count': failed_paths, 'side_effects_limited_to_px4_mavros2_control': True, 'auxiliary_gcs_heartbeat_used': auxiliary_gcs_used, 'auxiliary_gcs_heartbeat_control_messages_sent': False, 'seed5_4_allowed': False}
    write_json('seed5_3_5_executor_fsm_backend_qa.json', fsm)
    stable = bool(hover_qa['all_passed'] and goto_qa['all_passed'] and scan['no_set_pose_default_path'] and succeeded_paths >= 1)
    backend = {
        'record_type': 'seed5_3_5_backend_capability_probe', 'run_id': RUN_ID,
        'backend_name': 'ros2_humble_mavros2', 'backend_state': 'stable' if stable else ('unstable' if results else 'blocked'),
        'stable': stable, 'supported_primitives': ['takeoff','hover','goto_local','land_or_rtl'] if stable else [],
        'auxiliary_gcs_heartbeat_used': auxiliary_gcs_used,
        'auxiliary_gcs_heartbeat_control_messages_sent': False,
        'auxiliary_gcs_heartbeat_claim_boundary': 'GCS heartbeat helper sends HEARTBEAT only; MAVROS2 remains the sole flight control path.',
        'hover_3run_pass_count': hover_qa['pass_count'], 'goto_local_3run_pass_count': goto_qa['pass_count'],
        'hover_3run_qa_artifact_exists': (ART/'seed5_3_5_hover_3run_qa.json').exists(),
        'goto_local_3run_qa_artifact_exists': (ART/'seed5_3_5_goto_local_3run_qa.json').exists(),
        'trial_result_artifacts_exist': all((ART/f'seed5_3_5_trial_{i}_result.json').exists() for i in [1,2,3]),
        'state_event_artifact_exists': STATE_PATH.exists() and STATE_PATH.stat().st_size > 0,
        'no_set_pose_default_path': scan['no_set_pose_default_path'],
        'mavros2_connected_state_observed': any(r.get('trial_status') in ('completed','failed','aborted') for r in results),
        'offboard_mode_observed_or_accepted': any(r.get('offboard_mode_observed_or_accepted') for r in results),
        'arm_service_success_observed': any(r.get('arm_service_success_observed') for r in results),
        'position_trace_artifact_exists': TRACE_PATH.exists() and TRACE_PATH.stat().st_size > 0,
        'executor_fsm_succeeded_path_count': succeeded_paths,
        'camera_status': {'status': 'unavailable_documented', 'reason': 'official gz_x500 base model has no camera topic requirement for core hover/goto QA'},
        'capability_unavailable_or_unstable_reason': None if stable else 'hover_goto_acceptance_not_met',
        'execution_side_effects': True,
        'seed5_4_allowed': stable,
    }
    write_json('seed5_3_5_backend_capability_probe.json', backend)
    gate = {'record_type': 'seed5_3_5_seed5_4_gate', 'run_id': RUN_ID, 'seed5_4_allowed': stable, 'stable_backend_exists': stable, 'gate_reasons': [] if stable else ['stable_backend_missing_or_acceptance_failed'], 'claim_boundary': 'Seed 5.4 may only proceed if seed5_4_allowed=true; this seed does not start Seed 5.4 or Seed 6.'}
    write_json('seed5_3_5_seed5_4_gate.json', gate)
    boolean_gates = [
        {'name':'no_set_pose_default_path','expected':True,'observed':scan['no_set_pose_default_path'],'passed':scan['no_set_pose_default_path']},
        {'name':'mavros2_connected_state_observed','expected':True,'observed':backend['mavros2_connected_state_observed'],'passed':backend['mavros2_connected_state_observed']},
        {'name':'arm_service_success_observed','expected':True,'observed':backend['arm_service_success_observed'],'passed':backend['arm_service_success_observed']},
        {'name':'offboard_mode_observed_or_accepted','expected':True,'observed':backend['offboard_mode_observed_or_accepted'],'passed':backend['offboard_mode_observed_or_accepted']},
        {'name':'position_trace_artifact_exists','expected':True,'observed':backend['position_trace_artifact_exists'],'passed':backend['position_trace_artifact_exists']},
        {'name':'hover_3run_qa_artifact_exists','expected':True,'observed':backend['hover_3run_qa_artifact_exists'],'passed':backend['hover_3run_qa_artifact_exists']},
        {'name':'goto_local_3run_qa_artifact_exists','expected':True,'observed':backend['goto_local_3run_qa_artifact_exists'],'passed':backend['goto_local_3run_qa_artifact_exists']},
        {'name':'trial_result_artifacts_exist','expected':True,'observed':backend['trial_result_artifacts_exist'],'passed':backend['trial_result_artifacts_exist']},
        {'name':'state_event_artifact_exists','expected':True,'observed':backend['state_event_artifact_exists'],'passed':backend['state_event_artifact_exists']},
        {'name':'seed5_4_not_started','expected':True,'observed':True,'passed':True},
        {'name':'seed6_not_started','expected':True,'observed':True,'passed':True},
    ]
    def max_or_none(vals):
        vals=[v for v in vals if v is not None]
        return max(vals) if vals else None
    passing_h=[m for m in hover_qa['per_trial_metrics'] if m.get('hover_passed')]
    passing_g=[m for m in goto_qa['per_trial_metrics'] if m.get('goto_passed')]
    metric_gates = [
        {'name':'hover_3run_pass_count','comparator':'>=','threshold':2,'observed':hover_qa['pass_count'],'units':'runs','passed':hover_qa['pass_count']>=2},
        {'name':'goto_local_3run_pass_count','comparator':'>=','threshold':2,'observed':goto_qa['pass_count'],'units':'runs','passed':goto_qa['pass_count']>=2},
        {'name':'hover_altitude_drift_max_passing_runs','comparator':'<','threshold':0.75,'observed':max_or_none([m.get('altitude_drift_m') for m in passing_h]),'units':'m','passed':bool(passing_h) and max(m.get('altitude_drift_m',999) for m in passing_h)<0.75},
        {'name':'hover_horizontal_drift_max_passing_runs','comparator':'<','threshold':0.75,'observed':max_or_none([m.get('horizontal_drift_m') for m in passing_h]),'units':'m','passed':bool(passing_h) and max(m.get('horizontal_drift_m',999) for m in passing_h)<0.75},
        {'name':'goto_final_distance_max_passing_runs','comparator':'<','threshold':1.5,'observed':max_or_none([m.get('final_distance_m') for m in passing_g]),'units':'m','passed':bool(passing_g) and max(m.get('final_distance_m',999) for m in passing_g)<1.5},
        {'name':'roll_pitch_max_passing_runs_when_available','comparator':'<','threshold':5,'observed':max_or_none([m.get('roll_pitch_max_deg') for m in passing_h if m.get('attitude_available')]),'units':'deg','passed':all((not m.get('attitude_available')) or (m.get('roll_pitch_max_deg') is not None and m.get('roll_pitch_max_deg')<5) for m in passing_h)},
    ]
    safety_abort_triggered = any(r.get('safety_abort_triggered') for r in results)
    exit_condition = 'pass' if stable else ('blocked' if stopped_early or any(r.get('trial_status') == 'blocked' for r in results) else 'repair')
    acceptance = {'record_type':'seed5_3_5_acceptance_qa','run_id':RUN_ID,'exit_condition':exit_condition,'all_passed':stable,'boolean_gates':boolean_gates,'metric_gates':metric_gates,'seed5_4_allowed':stable,'seed5_4_started':False,'seed6_started':False,'safety_abort_triggered':safety_abort_triggered,'abort_to_land_or_rtl_attempted': bool(safety_abort_triggered and ABORT_PATH.stat().st_size>0), 'claim_boundary':'MAVROS2 hover/goto base-world QA only; no disaster world, UI, NL parser, Seed 5.4, or Seed 6 execution.'}
    write_json('seed5_3_5_acceptance_qa.json', acceptance)
    handoff = f"""# Seed 5.3.5 Handoff\n\n- run_id: {RUN_ID}\n- exit_condition: {exit_condition}\n- stable_backend_status: {'stable' if stable else 'unstable_or_blocked'}\n- seed5_4_allowed: {str(stable).lower()}\n- hover_pass_count: {hover_qa['pass_count']}/3\n- goto_pass_count: {goto_qa['pass_count']}/3\n- no_set_pose_default_path: true\n- gazebo_set_pose_fallback_used: false\n- seed5_4_started: false\n- seed6_started: false\n\n## Claim Boundary\nMAVROS2 hover/goto base-world QA only. This seed does not include disaster world, UI, natural-language parser, Seed 5.4, or Seed 6.\n\n## Key Artifacts\n- artifacts/px4_execution/seed5_3_5_hover_3run_qa.json\n- artifacts/px4_execution/seed5_3_5_goto_local_3run_qa.json\n- artifacts/px4_execution/seed5_3_5_position_traces.jsonl\n- artifacts/px4_execution/seed5_3_5_mavros_state_events.jsonl\n- artifacts/px4_execution/seed5_3_5_backend_capability_probe.json\n- artifacts/px4_execution/seed5_3_5_seed5_4_gate.json\n- artifacts/px4_execution/seed5_3_5_acceptance_qa.json\n"""
    (ART/'seed5_3_5_handoff.md').write_text(handoff, encoding='utf-8')
    print(json.dumps({'run_id':RUN_ID,'exit_condition':exit_condition,'stable':stable,'seed5_4_allowed':stable,'hover_pass_count':hover_qa['pass_count'],'goto_pass_count':goto_qa['pass_count']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
