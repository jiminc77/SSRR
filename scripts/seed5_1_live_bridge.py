#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any

from PIL import Image
from gz.transport13 import Node
from gz.msgs10 import image_pb2
from pymavlink import mavutil

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
DEFAULT_CAMERA_TOPIC = "/world/urban_collapse_v1/model/x500_mono_cam_0/link/camera_link/sensor/imager/image"
LEGACY_CAMERA_TOPIC = "/world/urban_collapse_v1/model/x500_mono_cam_seed5_0/link/camera_link/sensor/imager/image"
CAMERA_TOPIC = os.environ.get("SEED5_CAMERA_TOPIC", DEFAULT_CAMERA_TOPIC)
CAMERA_FRAME = OUT_DIR / "seed5_1_live_camera_latest.png"
CAMERA_JPEG_FRAME = OUT_DIR / "seed5_1_live_camera_latest.jpg"
CAMERA_STATUS = OUT_DIR / "seed5_1_live_camera_status.json"
TELEMETRY_LATEST = OUT_DIR / "seed5_1_live_position_latest.json"
TRACE_JSONL = OUT_DIR / "seed5_1_live_position_trace.jsonl"
TRACE_SUMMARY = OUT_DIR / "seed5_1_live_position_trace_summary.json"
COORDINATE_TRANSFORM = OUT_DIR / "seed5_1_coordinate_transform.json"
INCIDENT_ORIGIN = {
    "x": float(os.environ.get("SEED5_SPAWN_SOURCE_X", "2.0")),
    "y": float(os.environ.get("SEED5_SPAWN_SOURCE_Y", "2.0")),
    "z": 0.0,
}
ENDPOINT = "udpin:0.0.0.0:14540"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def write_transform() -> None:
    write_json(COORDINATE_TRANSFORM, {
        "incident_origin_enu_m": INCIDENT_ORIGIN,
        "bounds_source": "sar_copilot.disaster_world.world_bounds",
        "local_ned_to_world_enu_formula": "world_x_east_m = incident_origin_x_m + local_position_ned.y; world_y_north_m = incident_origin_y_m + local_position_ned.x; altitude_m = -local_position_ned.z",
        "screen_map_formula": "x/east maps right; y/north maps up; UI applies visual inset before CSS percentage placement",
        "accepted_position_source": "MAVLink LOCAL_POSITION_NED",
        "accepted_heading_source": "MAVLink ATTITUDE.yaw when available; no velocity-derived heading is used for camera frustum",
        "created_at_utc": utc_now(),
    })


def ned_to_world_enu(local: dict[str, float]) -> dict[str, float]:
    return {
        "x": INCIDENT_ORIGIN["x"] + float(local["y"]),
        "y": INCIDENT_ORIGIN["y"] + float(local["x"]),
        "z": -float(local["z"]),
    }


def yaw_deg_from_rad(yaw_rad: float) -> float:
    deg = math.degrees(float(yaw_rad)) % 360.0
    return deg if deg >= 0 else deg + 360.0


def discover_camera_topic() -> str:
    configured = os.environ.get("SEED5_CAMERA_TOPIC")
    candidates = [configured, DEFAULT_CAMERA_TOPIC, LEGACY_CAMERA_TOPIC]
    try:
        completed = subprocess.run(["gz", "topic", "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4, check=False)
        listed = set(line.strip() for line in completed.stdout.splitlines() if line.strip())
        for topic in candidates:
            if topic and topic in listed:
                return topic
        for topic in sorted(listed):
            if "/link/camera_link/sensor/imager/image" in topic and "/world/urban_collapse_v1/model/x500_mono_cam" in topic:
                return topic
    except Exception:
        pass
    return configured or DEFAULT_CAMERA_TOPIC


def decode_proto_frame(msg: Any) -> tuple[Image.Image, dict[str, Any]]:
    width = int(msg.width)
    height = int(msg.height)
    raw = bytes(msg.data)
    image = Image.frombytes("RGB", (width, height), raw)
    seq = None
    stamp = None
    try:
        for item in msg.header.data:
            if item.key == "seq" and item.value:
                seq = int(item.value[0])
        stamp = f"{msg.header.stamp.sec}.{msg.header.stamp.nsec}"
    except Exception:
        pass
    return image, {"width": width, "height": height, "gazebo_sequence": seq, "gazebo_stamp": stamp, "pixel_format": int(msg.pixel_format_type)}


def camera_loop(stop: threading.Event, interval: float) -> None:
    sequence = 0
    last_png_at = 0.0
    frame_times: deque[float] = deque(maxlen=300)
    last_gz_seq: int | None = None
    dropped_frames = 0
    lock = threading.Lock()
    last_error = None

    def on_frame(msg: Any) -> None:
        nonlocal sequence, last_png_at, last_gz_seq, dropped_frames, last_error
        if stop.is_set():
            return
        started = time.time()
        try:
            image, meta = decode_proto_frame(msg)
            ui_image = image.resize((640, 480))
            tmp_jpeg = CAMERA_JPEG_FRAME.with_suffix(CAMERA_JPEG_FRAME.suffix + ".tmp")
            ui_image.save(tmp_jpeg, format="JPEG", quality=78, optimize=False)
            digest = hashlib.sha256(tmp_jpeg.read_bytes()).hexdigest()
            tmp_jpeg.replace(CAMERA_JPEG_FRAME)
            now = time.time()
            if now - last_png_at >= 1.0:
                tmp_png = CAMERA_FRAME.with_suffix(CAMERA_FRAME.suffix + ".tmp")
                ui_image.save(tmp_png, format="PNG")
                tmp_png.replace(CAMERA_FRAME)
                last_png_at = now
            gz_seq = meta.get("gazebo_sequence")
            if isinstance(gz_seq, int) and isinstance(last_gz_seq, int) and gz_seq > last_gz_seq + 1:
                dropped_frames += gz_seq - last_gz_seq - 1
            if isinstance(gz_seq, int):
                last_gz_seq = gz_seq
            with lock:
                sequence += 1
                frame_times.append(now)
                times = list(frame_times)
            intervals = [b - a for a, b in zip(times, times[1:])]
            fps = (len(times) - 1) / max(0.001, times[-1] - times[0]) if len(times) >= 2 else 0.0
            write_json(CAMERA_STATUS, {
                "status": "live",
                "fake_data_used": False,
                "topic": CAMERA_TOPIC,
                "topic_short_label": "x500 mono cam",
                "frame_path": str(CAMERA_FRAME.relative_to(PROJECT_ROOT)),
                "frame_jpeg_path": str(CAMERA_JPEG_FRAME.relative_to(PROJECT_ROOT)),
                "frame_sha256": digest,
                "frame_sequence": sequence,
                "bridge_timestamp_utc": utc_now(),
                "subscriber_mode": "gz_transport13_persistent_subscriber",
                "stream_endpoint": "/api/live/camera/stream.mjpg",
                "ui_frame_width": 640,
                "ui_frame_height": 480,
                "fps_estimate_hz": round(fps, 3),
                "interval_min_ms": round(min(intervals) * 1000, 3) if intervals else None,
                "interval_mean_ms": round((sum(intervals) / len(intervals)) * 1000, 3) if intervals else None,
                "interval_max_ms": round(max(intervals) * 1000, 3) if intervals else None,
                "dropped_frame_count_estimate": dropped_frames,
                "encode_latency_ms": round((time.time() - started) * 1000, 3),
                **meta,
            })
            last_error = None
        except Exception as exc:
            last_error = str(exc)

    try:
        global CAMERA_TOPIC
        CAMERA_TOPIC = discover_camera_topic()
        node = Node()
        subscribed = node.subscribe(image_pb2.Image, CAMERA_TOPIC, on_frame)
        if not subscribed:
            raise RuntimeError(f"subscribe failed for {CAMERA_TOPIC}")
        write_json(CAMERA_STATUS, {
            "status": "waiting",
            "fake_data_used": False,
            "topic": CAMERA_TOPIC,
            "topic_short_label": "x500 mono cam",
            "subscriber_mode": "gz_transport13_persistent_subscriber",
            "bridge_timestamp_utc": utc_now(),
        })
        while not stop.is_set():
            if last_error:
                write_json(CAMERA_STATUS, {
                    "status": "unavailable",
                    "fake_data_used": False,
                    "topic": CAMERA_TOPIC,
                    "topic_short_label": "x500 mono cam",
                    "subscriber_mode": "gz_transport13_persistent_subscriber",
                    "error": last_error,
                    "bridge_timestamp_utc": utc_now(),
                })
            stop.wait(0.2)
    except Exception as exc:
        write_json(CAMERA_STATUS, {
            "status": "unavailable",
            "fake_data_used": False,
            "topic": CAMERA_TOPIC,
            "topic_short_label": "x500 mono cam",
            "subscriber_mode": "gz_transport13_persistent_subscriber",
            "error": str(exc),
            "bridge_timestamp_utc": utc_now(),
        })
        while not stop.is_set():
            stop.wait(1.0)

def msg_dict(msg: Any) -> dict[str, Any]:
    data = msg.to_dict()
    data["mavpackettype"] = msg.get_type()
    return data


def telemetry_loop(stop: threading.Event) -> None:
    samples: list[dict[str, Any]] = []
    start = time.time()
    attitude_seen = False
    latest_attitude: dict[str, Any] | None = None
    latest_attitude_monotonic: float | None = None
    try:
        master = mavutil.mavlink_connection(ENDPOINT, autoreconnect=True, source_system=253)
        master.wait_heartbeat(timeout=2)
        master.mav.request_data_stream_send(master.target_system, mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1, mavutil.mavlink.MAV_DATA_STREAM_ALL, 30, 1)
    except Exception as exc:
        write_json(TELEMETRY_LATEST, {"status": "unavailable", "fake_data_used": False, "source_message_type": "LOCAL_POSITION_NED", "error": str(exc), "timestamp_utc": utc_now()})
        return
    while not stop.is_set():
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=True, timeout=0.5)
        if msg is None:
            if time.time() - start > 1.0 and not samples:
                write_json(TELEMETRY_LATEST, {"status": "unavailable", "fake_data_used": False, "source_message_type": "LOCAL_POSITION_NED", "timestamp_utc": utc_now()})
            continue
        data = msg_dict(msg)
        typ = msg.get_type()
        if typ == "ATTITUDE":
            yaw_rad = float(data.get("yaw", 0.0))
            latest_attitude_monotonic = time.time()
            latest_attitude = {
                "timestamp_utc": utc_now(),
                "attitude_euler_rad": {
                    "roll": float(data.get("roll", 0.0)),
                    "pitch": float(data.get("pitch", 0.0)),
                    "yaw": yaw_rad,
                },
                "attitude_euler_deg": {
                    "roll": math.degrees(float(data.get("roll", 0.0))),
                    "pitch": math.degrees(float(data.get("pitch", 0.0))),
                    "yaw": yaw_deg_from_rad(yaw_rad),
                },
                "heading_yaw_deg": yaw_deg_from_rad(yaw_rad),
                "heading_source": "PX4 ATTITUDE.yaw",
                "heading_source_message_type": "ATTITUDE",
            }
            attitude_seen = True
            continue
        local = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
        sample = {
            "timestamp_utc": utc_now(),
            "status": "live",
            "fake_data_used": False,
            "source_message_type": "LOCAL_POSITION_NED",
            "source_message_types": ["LOCAL_POSITION_NED"] + (["ATTITUDE"] if latest_attitude else []),
            "local_position_ned": local,
            "world_position_enu_m": ned_to_world_enu(local),
        }
        if latest_attitude:
            sample.update(latest_attitude)
            age = max(0.0, time.time() - latest_attitude_monotonic) if latest_attitude_monotonic is not None else None
            sample["attitude_update_age_seconds"] = age
            sample["heading_age_seconds"] = age
        if all(k in data for k in ("vx", "vy")):
            sample["velocity_ned"] = {"vx": float(data["vx"]), "vy": float(data["vy"]), "vz": float(data.get("vz", 0.0))}
            sample["velocity_not_used_for_heading"] = True
        samples.append(sample)
        with TRACE_JSONL.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(sample, sort_keys=True) + "\n")
        write_json(TELEMETRY_LATEST, sample)
        elapsed = max(0.001, time.time() - start)
        write_json(TRACE_SUMMARY, {
            "trace_path": str(TRACE_JSONL.relative_to(PROJECT_ROOT)),
            "row_schema": "LiveTelemetrySample",
            "sample_count": len(samples),
            "collection_duration_seconds": round(elapsed, 3),
            "observed_rate_hz": round(len(samples) / elapsed, 3),
            "source_message_types": ["LOCAL_POSITION_NED"] + (["ATTITUDE"] if attitude_seen else []),
            "heading_source": "PX4 ATTITUDE.yaw" if attitude_seen else "unavailable",
            "velocity_used_for_heading": False,
            "updated_at_utc": utc_now(),
        })


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=float, default=0.0, help="Run duration in seconds; 0 means until interrupted")
    parser.add_argument("--camera-interval", type=float, default=0.0, help="Deprecated; camera uses a persistent Gazebo subscriber")
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TRACE_JSONL.write_text("", encoding="utf-8")
    write_transform()
    stop = threading.Event()
    threads = [threading.Thread(target=camera_loop, args=(stop, args.camera_interval), daemon=True)]
    if os.environ.get("SEED5_CAMERA_ONLY") != "1":
        threads.append(threading.Thread(target=telemetry_loop, args=(stop,), daemon=True))
    else:
        write_json(TRACE_SUMMARY, {
            "trace_path": str(TRACE_JSONL.relative_to(PROJECT_ROOT)),
            "row_schema": "LiveTelemetrySample",
            "sample_count": 0,
            "collection_duration_seconds": 0.0,
            "source_message_types": [],
            "heading_source": "mavros_pose_bridge_external",
            "camera_only_mode": True,
            "updated_at_utc": utc_now(),
        })
    for thread in threads:
        thread.start()
    deadline = None if args.duration <= 0 else time.time() + args.duration
    try:
        while deadline is None or time.time() < deadline:
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=2.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
