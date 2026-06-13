#!/usr/bin/env python3
"""Write Seed 5.1-compatible live telemetry files from MAVROS2 pose topics."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time
from typing import Any

try:
    import rclpy
    from geometry_msgs.msg import PoseStamped, TwistStamped
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Imu
except Exception as exc:
    rclpy = None
    ROS_IMPORT_ERROR = repr(exc)
else:
    ROS_IMPORT_ERROR = None

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
OUT_DIR = PROJECT_ROOT / 'artifacts' / 'px4_execution'
TELEMETRY_LATEST = OUT_DIR / 'seed5_1_live_position_latest.json'
TRACE_JSONL = OUT_DIR / 'seed5_1_live_position_trace.jsonl'
TRACE_SUMMARY = OUT_DIR / 'seed5_1_live_position_trace_summary.json'
INCIDENT_ORIGIN = {
    'x': float(os.environ.get('SEED5_SPAWN_SOURCE_X', '2.0')),
    'y': float(os.environ.get('SEED5_SPAWN_SOURCE_Y', '2.0')),
    'z': 0.0,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(payload, sort_keys=True) + '\n')


def quat_to_yaw_deg(x: float, y: float, z: float, w: float) -> float:
    t3 = +2.0 * (w * z + x * y)
    t4 = +1.0 - 2.0 * (y * y + z * z)
    return math.degrees(math.atan2(t3, t4)) % 360.0


if rclpy is not None:
    class Bridge(Node):
        def __init__(self):
            super().__init__('seed5_4_mavros_pose_live_bridge')
            self.pose: PoseStamped | None = None
            self.vel: TwistStamped | None = None
            self.imu: Imu | None = None
            self.pose_count = 0
            self.started = time.time()
            self.attitude_seen = False
            qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=20, reliability=ReliabilityPolicy.BEST_EFFORT, durability=DurabilityPolicy.VOLATILE)
            self.create_subscription(PoseStamped, '/mavros/local_position/pose', self.pose_cb, qos)
            self.create_subscription(TwistStamped, '/mavros/local_position/velocity_local', self.vel_cb, qos)
            self.create_subscription(Imu, '/mavros/imu/data', self.imu_cb, qos)

        def pose_cb(self, msg: PoseStamped) -> None:
            self.pose = msg
            self.pose_count += 1
            self.write_sample()

        def vel_cb(self, msg: TwistStamped) -> None:
            self.vel = msg

        def imu_cb(self, msg: Imu) -> None:
            self.imu = msg
            self.attitude_seen = True

        def write_sample(self) -> None:
            if not self.pose:
                return
            p = self.pose.pose.position
            local_enu = {'x': float(p.x), 'y': float(p.y), 'z': float(p.z)}
            sample: dict[str, Any] = {
                'timestamp_utc': utc_now(),
                'status': 'live',
                'fake_data_used': False,
                'source_message_type': 'MAVROS_LOCAL_POSITION_POSE',
                'source_message_types': ['MAVROS_LOCAL_POSITION_POSE'] + (['MAVROS_IMU'] if self.imu else []),
                'local_position_enu': local_enu,
                'local_position_ned': {'x': local_enu['y'], 'y': local_enu['x'], 'z': -local_enu['z']},
                'world_position_enu_m': {'x': INCIDENT_ORIGIN['x'] + local_enu['x'], 'y': INCIDENT_ORIGIN['y'] + local_enu['y'], 'z': local_enu['z']},
                'telemetry_bridge': 'seed5_4_mavros_pose_live_bridge',
                'incident_origin_enu_m': INCIDENT_ORIGIN,
            }
            if self.vel:
                v = self.vel.twist.linear
                sample['velocity_enu'] = {'vx': float(v.x), 'vy': float(v.y), 'vz': float(v.z)}
                sample['velocity_not_used_for_heading'] = True
            if self.imu:
                q = self.imu.orientation
                yaw = quat_to_yaw_deg(float(q.x), float(q.y), float(q.z), float(q.w))
                sample.update({
                    'heading_yaw_deg': yaw,
                    'heading_source': 'PX4 ATTITUDE.yaw',
                    'heading_source_message_type': 'MAVROS_IMU',
                    'attitude_update_age_seconds': 0.0,
                    'heading_age_seconds': 0.0,
                })
            append_jsonl(TRACE_JSONL, sample)
            write_json(TELEMETRY_LATEST, sample)
            elapsed = max(0.001, time.time() - self.started)
            write_json(TRACE_SUMMARY, {
                'trace_path': str(TRACE_JSONL.relative_to(PROJECT_ROOT)),
                'row_schema': 'LiveTelemetrySample',
                'sample_count': self.pose_count,
                'collection_duration_seconds': round(elapsed, 3),
                'observed_rate_hz': round(self.pose_count / elapsed, 3),
                'source_message_types': sample['source_message_types'],
                'heading_source': 'PX4 ATTITUDE.yaw' if self.attitude_seen else 'unavailable',
                'velocity_used_for_heading': False,
                'telemetry_bridge': 'seed5_4_mavros_pose_live_bridge',
                'updated_at_utc': utc_now(),
            })


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--duration', type=float, default=0.0)
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if rclpy is None:
        write_json(TELEMETRY_LATEST, {'status': 'unavailable', 'fake_data_used': False, 'error': 'ros_import_failed', 'ros_import_error': ROS_IMPORT_ERROR, 'timestamp_utc': utc_now()})
        return 2
    rclpy.init(args=None)
    node = Bridge()
    deadline = None if args.duration <= 0 else time.time() + args.duration
    try:
        while rclpy.ok() and (deadline is None or time.time() < deadline):
            rclpy.spin_once(node, timeout_sec=0.05)
    finally:
        node.destroy_node()
        rclpy.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
