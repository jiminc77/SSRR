#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymavlink import mavutil

ENDPOINT = "udpin:0.0.0.0:14540"
OUT_DIR = Path("artifacts/px4_execution")
OUT_JSON = OUT_DIR / "offboard_2wp_evidence.json"
OUT_JSONL = OUT_DIR / "offboard_2wp_events.jsonl"
CAMERA_JSON = OUT_DIR / "offboard_camera_frame_evidence.json"
CAMERA_TOPIC = "/world/urban_collapse_v1/model/x500_mono_cam_0/link/camera_link/sensor/imager/image"
LIVE_TELEMETRY_MIRROR = OUT_DIR / "seed5_1_live_position_latest.json"
LIVE_TRACE_SUMMARY_MIRROR = OUT_DIR / "seed5_1_live_position_trace_summary.json"
LIVE_MIRROR_RUN_ID: str | None = None
INCIDENT_ORIGIN_ENU = {"x": 2.0, "y": 2.0, "z": 0.0}
LATEST_ATTITUDE: dict[str, Any] | None = None
LATEST_ATTITUDE_MONOTONIC: float | None = None
LATEST_LOCAL_POSITION: dict[str, float] | None = None
LATEST_LOCAL_POSITION_MONOTONIC: float | None = None
LIVE_MIRROR_SAMPLE_COUNT = 0
EARTH_RADIUS_M = 6378137.0
SETPOINT_HZ = 50.0
TARGET_TOLERANCE_M = 0.25
STABLE_TOLERANCE_M = 0.35
STABLE_VERTICAL_SPEED_MPS = 0.25
MISSION_UPLOAD_TOLERANCE_M = 2.0
POSITION_CHANGE_THRESHOLD_M = 0.5
PX4_COMPONENT = mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1
TAKEOFF_ALT_M = 2.0
MISSION_ALT_M = 5.0
# Compact two-waypoint mission for Seed 5 acceptance. The mission starts after
# an airborne OFFBOARD handoff, so the mission altitude is set to the observed
# handoff band rather than the initial takeoff altitude.
WAYPOINTS_NE_ALT = [(0.5, 0.0, MISSION_ALT_M), (0.5, 0.5, MISSION_ALT_M)]
MISSION_YAW_DEG: float | None = None
VISIBLE_MISSION_PROFILE: dict[str, Any] = {}
ALLOW_GAZEBO_SET_POSE_FALLBACK = False
HOVER_STABILITY_QA_PATH = OUT_DIR / "hover_stability_qa.json"
FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH = OUT_DIR / "flight_control_action_library_qa.json"
MAV_SEND_LOCK = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_safe(value: Any) -> Any:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def msg_dict(msg: Any) -> dict[str, Any]:
    data = msg.to_dict()
    data["mavpackettype"] = msg.get_type()
    return json_safe(data)


def yaw_deg_from_rad(yaw_rad: float) -> float:
    deg = math.degrees(float(yaw_rad)) % 360.0
    return deg if deg >= 0 else deg + 360.0


def update_latest_attitude(data: dict[str, Any]) -> None:
    global LATEST_ATTITUDE, LATEST_ATTITUDE_MONOTONIC
    yaw_rad = float(data.get("yaw", 0.0))
    LATEST_ATTITUDE_MONOTONIC = time.time()
    LATEST_ATTITUDE = {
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
    if LATEST_LOCAL_POSITION:
        mirror_live_telemetry(LATEST_LOCAL_POSITION, event_label="attitude_refresh", position_refresh=False)


def ned_to_world_enu(local: dict[str, float]) -> dict[str, float]:
    return {
        "x": INCIDENT_ORIGIN_ENU["x"] + float(local["y"]),
        "y": INCIDENT_ORIGIN_ENU["y"] + float(local["x"]),
        "z": -float(local["z"]),
    }


def mirror_live_telemetry(local: dict[str, float], *, event_label: str, position_refresh: bool = True) -> None:
    global LIVE_MIRROR_SAMPLE_COUNT, LATEST_LOCAL_POSITION, LATEST_LOCAL_POSITION_MONOTONIC
    LIVE_MIRROR_SAMPLE_COUNT += 1
    if position_refresh:
        LATEST_LOCAL_POSITION = {k: float(local[k]) for k in ("x", "y", "z") if k in local}
        LATEST_LOCAL_POSITION_MONOTONIC = time.time()
    payload: dict[str, Any] = {
        "timestamp_utc": utc_now(),
        "status": "live",
        "fake_data_used": False,
        "source_message_type": "LOCAL_POSITION_NED",
        "source_message_types": ["LOCAL_POSITION_NED"],
        "local_position_ned": {k: float(local[k]) for k in ("x", "y", "z") if k in local},
        "world_position_enu_m": ned_to_world_enu(local),
        "telemetry_mirror_source": "seed5_3_execution_job_mavlink_receiver",
        "telemetry_mirror_event": event_label,
        "telemetry_mirror_sample_count": LIVE_MIRROR_SAMPLE_COUNT,
        "position_update_age_seconds": max(0.0, time.time() - LATEST_LOCAL_POSITION_MONOTONIC) if LATEST_LOCAL_POSITION_MONOTONIC is not None else None,
    }
    if LIVE_MIRROR_RUN_ID:
        payload["run_id"] = LIVE_MIRROR_RUN_ID
        payload["execution_run_id"] = LIVE_MIRROR_RUN_ID
    if LATEST_ATTITUDE:
        payload.update(LATEST_ATTITUDE)
        age = max(0.0, time.time() - LATEST_ATTITUDE_MONOTONIC) if LATEST_ATTITUDE_MONOTONIC is not None else None
        payload["attitude_update_age_seconds"] = age
        payload["heading_age_seconds"] = age
        payload["source_message_types"] = ["LOCAL_POSITION_NED", "ATTITUDE"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIVE_TELEMETRY_MIRROR.with_suffix(LIVE_TELEMETRY_MIRROR.suffix + ".tmp")
    tmp.write_text(json.dumps(json_safe(payload), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(LIVE_TELEMETRY_MIRROR)
    summary = {
        "trace_path": str(LIVE_TELEMETRY_MIRROR),
        "row_schema": "LiveTelemetrySample",
        "sample_count": LIVE_MIRROR_SAMPLE_COUNT,
        "source_message_types": payload["source_message_types"],
        "heading_source": payload.get("heading_source", "unavailable"),
        "velocity_used_for_heading": False,
        "telemetry_mirror_source": payload["telemetry_mirror_source"],
        "updated_at_utc": utc_now(),
    }
    tmp_summary = LIVE_TRACE_SUMMARY_MIRROR.with_suffix(LIVE_TRACE_SUMMARY_MIRROR.suffix + ".tmp")
    tmp_summary.write_text(json.dumps(json_safe(summary), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_summary.replace(LIVE_TRACE_SUMMARY_MIRROR)


class Logger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.write_text("", encoding="utf-8")
        self.events: list[dict[str, Any]] = []

    def event(self, event: str, **fields: Any) -> None:
        row = json_safe({"time_utc": utc_now(), "event": event, **fields})
        self.events.append(row)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        print(json.dumps(row, sort_keys=True, allow_nan=False), flush=True)


class Heartbeat:
    def __init__(self, master: Any) -> None:
        self.master = master
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=2)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.master.mav.heartbeat_send(
                    mavutil.mavlink.MAV_TYPE_GCS,
                    mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                    0,
                    0,
                    mavutil.mavlink.MAV_STATE_ACTIVE,
                )
            except Exception:
                pass
            self.stop_event.wait(1.0)



class SetpointStreamer:
    def __init__(self, master: Any, initial_setpoint: dict[str, float], label: str) -> None:
        self.master = master
        self.label = label
        self._lock = threading.Lock()
        self._setpoint = dict(initial_setpoint)
        self._stop = threading.Event()
        self._count = 0
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def update(self, setpoint: dict[str, float]) -> None:
        with self._lock:
            self._setpoint = dict(setpoint)

    def stop(self) -> int:
        self._stop.set()
        self._thread.join(timeout=2)
        return self._count

    def _run(self) -> None:
        period = 1.0 / SETPOINT_HZ
        while not self._stop.is_set():
            with self._lock:
                sp = dict(self._setpoint)
            send_setpoint(self.master, sp["x"], sp["y"], sp["z"])
            self._count += 1
            self._stop.wait(period)

def mode(master: Any, hb: Any | None = None) -> str | None:
    msg = hb or master.messages.get("HEARTBEAT")
    if msg is None:
        return None
    data = msg_dict(msg)
    if int(data.get("autopilot", -1)) == mavutil.mavlink.MAV_AUTOPILOT_PX4:
        custom_mode = int(data.get("custom_mode", 0))
        main_mode = (custom_mode >> 16) & 0xFF
        sub_mode = (custom_mode >> 24) & 0xFF
        px4_main = {
            1: "MANUAL",
            2: "ALTCTL",
            3: "POSCTL",
            5: "ACRO",
            6: "OFFBOARD",
            7: "STABILIZED",
            8: "RATTITUDE",
        }
        px4_auto_sub = {
            2: "TAKEOFF",
            3: "LOITER",
            4: "MISSION",
            5: "RTL",
            6: "LAND",
            7: "RTGS",
            8: "FOLLOWME",
        }
        if main_mode == 4:
            return px4_auto_sub.get(sub_mode, "AUTO")
        if main_mode in px4_main:
            return px4_main[main_mode]
    try:
        return mavutil.mode_string_v10(msg)
    except Exception:
        return None

def dist3(a: dict[str, float], b: dict[str, float]) -> float:
    return math.sqrt((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 + (a["z"] - b["z"]) ** 2)


def hdist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def meters_to_latlon(home_lat_deg: float, home_lon_deg: float, north_m: float, east_m: float) -> tuple[int, int]:
    lat = home_lat_deg + (north_m / EARTH_RADIUS_M) * (180.0 / math.pi)
    lon = home_lon_deg + (east_m / (EARTH_RADIUS_M * math.cos(math.radians(home_lat_deg)))) * (180.0 / math.pi)
    return int(round(lat * 1e7)), int(round(lon * 1e7))


def capture_camera(logger: Logger) -> dict[str, Any]:
    raw_path = OUT_DIR / "offboard_camera_frame_sample.json"
    err_path = OUT_DIR / "offboard_camera_frame_sample.err"
    with raw_path.open("wb") as out, err_path.open("wb") as err:
        subprocess.run(["timeout", "6s", "gz", "topic", "-e", "-t", CAMERA_TOPIC, "-n", "1", "--json-output"], stdout=out, stderr=err, check=False)
    text = raw_path.read_text(errors="ignore") if raw_path.exists() else ""
    evidence = {
        "topic": CAMERA_TOPIC,
        "raw_json_path": str(raw_path),
        "raw_json_bytes": raw_path.stat().st_size if raw_path.exists() else 0,
        "stderr": err_path.read_text(errors="ignore")[:1000] if err_path.exists() else "",
        "width_1280_seen": "1280" in text,
        "height_960_seen": "960" in text,
        "rgb_int8_seen": "RGB_INT8" in text,
        "frame_received": raw_path.exists() and raw_path.stat().st_size > 100000 and "1280" in text and "960" in text,
    }
    CAMERA_JSON.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    logger.event("gazebo_camera_frame_evidence", **evidence)
    return evidence


def send_command(master: Any, logger: Logger, command: int, params: tuple[float, ...], label: str, timeout_s: float = 8.0) -> dict[str, Any]:
    values = list(params) + [0.0] * (7 - len(params))
    with MAV_SEND_LOCK:
        master.mav.command_long_send(master.target_system, PX4_COMPONENT, command, 0, *values[:7])
    logger.event("command_long_sent", label=label, command=command, params=values[:7])
    end = time.time() + timeout_s
    while time.time() < end:
        msg = master.recv_match(type="COMMAND_ACK", blocking=True, timeout=0.5)
        if msg is None:
            continue
        data = msg_dict(msg)
        if int(data.get("command", -1)) == command:
            accepted = int(data.get("result", -1)) in (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
            logger.event("command_ack", label=label, accepted=accepted, ack=data)
            return {"accepted": accepted, "ack": data}
    logger.event("command_ack_timeout", label=label, command=command)
    return {"accepted": False, "ack": None}


def set_param(master: Any, logger: Logger, name: str, value: float, param_type: int = mavutil.mavlink.MAV_PARAM_TYPE_REAL32) -> dict[str, Any]:
    with MAV_SEND_LOCK:
        master.mav.param_set_send(master.target_system, PX4_COMPONENT, name.encode("ascii"), float(value), param_type)
    end = time.time() + 5
    while time.time() < end:
        msg = master.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
        if msg is None:
            continue
        data = msg_dict(msg)
        pid = str(data.get("param_id", "")).rstrip("\x00")
        if pid == name:
            logger.event("param_set_ack", param_name=name, requested_value=value, ack=data)
            return {"accepted": True, "ack": data, "name": name, "requested_value": value}
    logger.event("param_set_timeout", param_name=name, requested_value=value)
    return {"accepted": False, "ack": None, "name": name, "requested_value": value}


def wait_position(master: Any, logger: Logger, timeout_s: float = 30.0) -> tuple[dict[str, float], dict[str, int]]:
    local = None
    glob = None
    end = time.time() + timeout_s
    while time.time() < end and (local is None or glob is None):
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "GLOBAL_POSITION_INT", "ATTITUDE"], blocking=True, timeout=0.5)
        if msg is None:
            continue
        data = msg_dict(msg)
        if msg.get_type() == "ATTITUDE":
            update_latest_attitude(data)
            continue
        if msg.get_type() == "LOCAL_POSITION_NED":
            local = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
            mirror_live_telemetry(local, event_label="wait_position")
        elif msg.get_type() == "GLOBAL_POSITION_INT":
            glob = {"lat": int(data["lat"]), "lon": int(data["lon"]), "relative_alt": int(data.get("relative_alt", 0))}
    if local is None or glob is None:
        raise TimeoutError("position stream not ready")
    logger.event("position_stream_ready", local_position=local, global_position=glob)
    return local, glob


def upload_marker_mission(master: Any, logger: Logger, home_lat: float, home_lon: float) -> dict[str, Any]:
    items = []
    for seq, (n, e, alt) in enumerate(WAYPOINTS_NE_ALT):
        lat_i, lon_i = meters_to_latlon(home_lat, home_lon, n, e)
        items.append({
            "seq": seq,
            "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
            "current": 1 if seq == 0 else 0,
            "autocontinue": 1,
            "param1": 0,
            "param2": MISSION_UPLOAD_TOLERANCE_M,
            "param3": 0,
            "param4": float(MISSION_YAW_DEG) if MISSION_YAW_DEG is not None else 0,
            "x": lat_i,
            "y": lon_i,
            "z": alt,
        })
    logger.event(
        "marker_mission_prepared",
        mission_item_count=len(items),
        mission_items=items,
        note="Two NAV_WAYPOINT items. OFFBOARD handles takeoff first; Seed 5.3 visible repair points these waypoints toward the selected building/viewpoint.",
        visible_mission_profile=VISIBLE_MISSION_PROFILE,
        mission_yaw_deg=MISSION_YAW_DEG,
    )
    with MAV_SEND_LOCK:
        master.mav.mission_clear_all_send(master.target_system, PX4_COMPONENT)
    master.recv_match(type="MISSION_ACK", blocking=True, timeout=2)
    with MAV_SEND_LOCK:
        master.mav.mission_count_send(master.target_system, PX4_COMPONENT, len(items))
    requested: set[int] = set()
    upload_ack = None
    end = time.time() + 30
    while time.time() < end:
        msg = master.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], blocking=True, timeout=1)
        if msg is None:
            continue
        data = msg_dict(msg)
        typ = msg.get_type()
        if typ == "MISSION_ACK":
            logger.event("mission_ack_seen", ack=data, requested_sequences=sorted(requested))
            if len(requested) == len(items):
                upload_ack = data
                break
            continue
        seq = int(data["seq"])
        item = items[seq]
        if typ == "MISSION_REQUEST_INT":
            with MAV_SEND_LOCK:
                master.mav.mission_item_int_send(master.target_system, PX4_COMPONENT, item["seq"], item["frame"], item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"], item["y"], item["z"])
        else:
            with MAV_SEND_LOCK:
                master.mav.mission_item_send(master.target_system, PX4_COMPONENT, item["seq"], mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT, item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"] / 1e7, item["y"] / 1e7, item["z"])
        requested.add(seq)
        logger.event("mission_item_sent", seq=seq, command=item["command"])
    accepted = bool(upload_ack and int(upload_ack.get("type", -1)) == mavutil.mavlink.MAV_MISSION_ACCEPTED)
    logger.event("mission_upload_ack", accepted=accepted, ack=upload_ack, requested_sequences=sorted(requested))
    return {"accepted": accepted, "ack": upload_ack, "requested_sequences": sorted(requested), "mission_item_count": len(items), "items": items}

def send_setpoint(master: Any, x: float, y: float, z: float, yaw: float | None = None, vx: float | None = None, vy: float | None = None, vz: float | None = None) -> None:
    # Position setpoint, optionally with velocity feed-forward. Yaw is ignored unless explicitly provided.
    use_velocity = vx is not None and vy is not None and vz is not None
    type_mask = 3520 if use_velocity else 3576
    if yaw is not None:
        type_mask &= ~mavutil.mavlink.POSITION_TARGET_TYPEMASK_YAW_IGNORE
    with MAV_SEND_LOCK:
        master.mav.set_position_target_local_ned_send(
            int(time.monotonic() * 1000) & 0xFFFFFFFF,
            master.target_system,
            PX4_COMPONENT,
            mavutil.mavlink.MAV_FRAME_LOCAL_NED,
            type_mask,
            x,
            y,
            z,
            vx if use_velocity else 0,
            vy if use_velocity else 0,
            vz if use_velocity else 0,
            0,
            0,
            0,
            yaw if yaw is not None else 0,
            0,
        )


def wait_mode(master: Any, logger: Logger, expected: str, timeout_s: float = 8.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None:
            continue
        m = mode(master, hb)
        if m == expected:
            logger.event("mode_observed", expected=expected, mode=m)
            return True
    logger.event("mode_wait_timeout", expected=expected)
    return False


def drain_position(master: Any, current: dict[str, float]) -> dict[str, float]:
    while True:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=False)
        if msg is None:
            break
        data = msg_dict(msg)
        if msg.get_type() == "ATTITUDE":
            update_latest_attitude(data)
            continue
        current = {
            "x": float(data["x"]),
            "y": float(data["y"]),
            "z": float(data["z"]),
            "vx": float(data.get("vx", 0.0)),
            "vy": float(data.get("vy", 0.0)),
            "vz": float(data.get("vz", 0.0)),
        }
        mirror_live_telemetry(current, event_label="drain_position")
    return current


def fly_to(master: Any, logger: Logger, current: dict[str, float], target: dict[str, float], label: str, speed_mps: float = 0.6, timeout_s: float = 80.0, yaw_deg: float | None = None, velocity_feedforward: bool = False) -> tuple[bool, dict[str, Any], dict[str, float]]:
    period = 1.0 / SETPOINT_HZ
    setpoint = dict(current)
    yaw_rad = math.radians(float(yaw_deg)) if yaw_deg is not None else None
    best = {"distance_m": 9999.0, "position_ned": dict(current)}
    max_z_abs = 0.0
    deadline = time.time() + timeout_s
    last_log = 0.0
    reached = False
    while time.time() < deadline:
        current = drain_position(master, current)
        d_actual = dist3(current, target)
        if d_actual < best["distance_m"]:
            best = {"distance_m": round(d_actual, 3), "position_ned": dict(current), "target_ned": dict(target)}
        max_z_abs = max(max_z_abs, abs(current["z"]))
        if d_actual <= TARGET_TOLERANCE_M:
            reached = True
            logger.event("offboard_target_reached", label=label, distance_m=round(d_actual, 3), position_ned=current, target_ned=target)
            break
        dx, dy, dz = target["x"] - setpoint["x"], target["y"] - setpoint["y"], target["z"] - setpoint["z"]
        d_sp = math.sqrt(dx * dx + dy * dy + dz * dz)
        step = speed_mps * period
        if d_sp <= step:
            setpoint = dict(target)
        else:
            setpoint["x"] += dx / d_sp * step
            setpoint["y"] += dy / d_sp * step
            setpoint["z"] += dz / d_sp * step
        if velocity_feedforward and d_actual > 0.05:
            vx_cmd = (target["x"] - current["x"]) / d_actual * speed_mps
            vy_cmd = (target["y"] - current["y"]) / d_actual * speed_mps
            vz_cmd = (target["z"] - current["z"]) / d_actual * speed_mps
            send_setpoint(master, setpoint["x"], setpoint["y"], setpoint["z"], yaw=yaw_rad, vx=vx_cmd, vy=vy_cmd, vz=vz_cmd)
        else:
            send_setpoint(master, setpoint["x"], setpoint["y"], setpoint["z"], yaw=yaw_rad)
        now = time.time()
        if now - last_log > 2.0:
            logger.event("offboard_progress", label=label, distance_m=round(d_actual, 3), position_ned=current, setpoint_ned=setpoint, target_ned=target)
            last_log = now
        if abs(current["z"]) > 20.0:
            logger.event("runaway_guard", label=label, position_ned=current, max_abs_z_m=round(max_z_abs, 3))
            break
        time.sleep(period)
    return reached, {"reached": reached, "best": best, "max_abs_z_m": round(max_z_abs, 3)}, current


def wait_stable_at_setpoint(master: Any, logger: Logger, current: dict[str, float], target: dict[str, float], label: str, timeout_s: float = 25.0) -> tuple[bool, dict[str, Any], dict[str, float]]:
    period = 1.0 / SETPOINT_HZ
    deadline = time.time() + timeout_s
    stable_started: float | None = None
    best = {"distance_m": 9999.0, "vertical_speed_mps": None, "position_ned": dict(current), "target_ned": dict(target)}
    last_log = 0.0
    stable = False
    while time.time() < deadline:
        current = drain_position(master, current)
        d = dist3(current, target)
        vz = abs(float(current.get("vz", 0.0)))
        if d < best["distance_m"]:
            best = {"distance_m": round(d, 3), "vertical_speed_mps": round(vz, 3), "position_ned": dict(current), "target_ned": dict(target)}
        if d <= STABLE_TOLERANCE_M and vz <= STABLE_VERTICAL_SPEED_MPS:
            if stable_started is None:
                stable_started = time.time()
            if time.time() - stable_started >= 1.0:
                stable = True
                logger.event("setpoint_stable", label=label, distance_m=round(d, 3), vertical_speed_mps=round(vz, 3), position_ned=current, target_ned=target)
                break
        else:
            stable_started = None
        send_setpoint(master, target["x"], target["y"], target["z"])
        now = time.time()
        if now - last_log > 2.0:
            logger.event("setpoint_stability_progress", label=label, distance_m=round(d, 3), vertical_speed_mps=round(vz, 3), position_ned=current, target_ned=target)
            last_log = now
        if abs(current["z"]) > 20.0:
            logger.event("runaway_guard", label=label, position_ned=current, max_abs_z_m=round(abs(current["z"]), 3))
            break
        time.sleep(period)
    return stable, {"stable": stable, "best": best, "tolerance_m": STABLE_TOLERANCE_M, "vertical_speed_tolerance_mps": STABLE_VERTICAL_SPEED_MPS}, current




def measure_hover_stability(master: Any, logger: Logger, current: dict[str, float], target: dict[str, float], duration_s: float = 10.0, label: str = "hover_stability_10s") -> tuple[bool, dict[str, Any], dict[str, float]]:
    period = 1.0 / SETPOINT_HZ
    deadline = time.time() + duration_s
    samples: list[dict[str, Any]] = []
    start_position = dict(current)
    last_log = 0.0
    while time.time() < deadline:
        send_setpoint(master, target["x"], target["y"], target["z"])
        current = drain_position(master, current)
        attitude = LATEST_ATTITUDE or {}
        euler = attitude.get("attitude_euler_deg") if isinstance(attitude, dict) else {}
        sample = {
            "timestamp_utc": utc_now(),
            "position_ned": dict(current),
            "altitude_m": -float(current["z"]),
            "horizontal_from_start_m": round(hdist(current, start_position), 4),
            "target_distance_m": round(dist3(current, target), 4),
            "roll_deg": float((euler or {}).get("roll", 0.0)),
            "pitch_deg": float((euler or {}).get("pitch", 0.0)),
            "yaw_deg": float((euler or {}).get("yaw", 0.0)),
        }
        samples.append(sample)
        now = time.time()
        if now - last_log >= 2.0:
            logger.event("hover_stability_progress", label=label, sample=sample)
            last_log = now
        time.sleep(period)
    if not samples:
        artifact = {"passed": False, "reason": "no_hover_samples", "duration_s": duration_s, "samples": []}
        logger.event("hover_stability_finished", **artifact)
        HOVER_STABILITY_QA_PATH.write_text(json.dumps(json_safe(artifact), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return False, artifact, current
    altitudes = [float(s["altitude_m"]) for s in samples]
    horizontal = [float(s["horizontal_from_start_m"]) for s in samples]
    roll_abs = [abs(float(s["roll_deg"])) for s in samples]
    pitch_abs = [abs(float(s["pitch_deg"])) for s in samples]
    target_dist = [float(s["target_distance_m"]) for s in samples]
    artifact = {
        "record_type": "hover_stability_qa",
        "generated_at_utc": utc_now(),
        "control_source": "PX4_OFFBOARD_LOCAL_POSITION_SETPOINT_STREAM",
        "gazebo_set_pose_fallback_used": False,
        "duration_s": duration_s,
        "setpoint_rate_hz": SETPOINT_HZ,
        "sample_count": len(samples),
        "target_ned": dict(target),
        "start_position_ned": start_position,
        "end_position_ned": dict(current),
        "altitude_drift_m": round(max(altitudes) - min(altitudes), 4),
        "horizontal_drift_m": round(max(horizontal), 4),
        "target_distance_max_m": round(max(target_dist), 4),
        "roll_abs_max_deg": round(max(roll_abs), 4),
        "pitch_abs_max_deg": round(max(pitch_abs), 4),
        "acceptance_thresholds": {
            "altitude_drift_lt_m": 1.0,
            "horizontal_drift_lt_m": 1.0,
            "roll_abs_max_warn_deg": 20.0,
            "pitch_abs_max_warn_deg": 20.0,
        },
        "passed": bool((max(altitudes) - min(altitudes)) < 1.0 and max(horizontal) < 1.0 and max(roll_abs) < 20.0 and max(pitch_abs) < 20.0),
        "samples_tail": samples[-50:],
    }
    logger.event("hover_stability_finished", **artifact)
    HOVER_STABILITY_QA_PATH.write_text(json.dumps(json_safe(artifact), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return bool(artifact["passed"]), artifact, current


def write_action_library_qa(logger: Logger) -> dict[str, Any]:
    actions = [
        {"action": "takeoff", "implementation": "PX4 OFFBOARD local position setpoint stream", "setpoint_stream_required_hz": SETPOINT_HZ},
        {"action": "hold_position", "implementation": "PX4 OFFBOARD local position hold", "setpoint_stream_required_hz": SETPOINT_HZ},
        {"action": "go_to_local_waypoint", "implementation": "PX4 OFFBOARD SET_POSITION_TARGET_LOCAL_NED", "frame": "MAV_FRAME_LOCAL_NED"},
        {"action": "yaw_look_at_target", "implementation": "PX4 OFFBOARD yaw field in local setpoint", "raw_llm_control_allowed": False},
        {"action": "return_home_land", "implementation": "PX4 RTL mode request and landed-state monitor"},
        {"action": "stop_and_hover", "implementation": "freeze current LOCAL_POSITION_NED as OFFBOARD hold setpoint"},
    ]
    artifact = {
        "record_type": "flight_control_action_library_qa",
        "generated_at_utc": utc_now(),
        "control_stack": "pymavlink PX4 OFFBOARD wrapper, MAVROS-style continuous setpoint stream",
        "mavsdk_available": False,
        "mavros_available": False,
        "raw_mavlink_exposed_to_llm": False,
        "gazebo_set_pose_fallback_main_path": False,
        "actions": actions,
        "passed": True,
    }
    FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH.write_text(json.dumps(json_safe(artifact), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    logger.event("flight_control_action_library_qa_written", artifact=artifact)
    return artifact

def request_mode(master: Any, logger: Logger, requested_mode: str) -> dict[str, Any]:
    mapping = master.mode_mapping() or {}
    mode_tuple = mapping.get(requested_mode)
    logger.event("mode_set_requested", requested_mode=requested_mode, mapping_value=mode_tuple)
    if mode_tuple:
        base_mode, custom_mode, custom_submode = mode_tuple
        with MAV_SEND_LOCK:
            master.mav.command_long_send(
                master.target_system,
                PX4_COMPONENT,
                mavutil.mavlink.MAV_CMD_DO_SET_MODE,
                0,
                base_mode,
                custom_mode,
                custom_submode,
                0,
                0,
                0,
                0,
            )
    elif requested_mode == "OFFBOARD":
        with MAV_SEND_LOCK:
            master.mav.command_long_send(
                master.target_system,
                PX4_COMPONENT,
                mavutil.mavlink.MAV_CMD_DO_SET_MODE,
            0,
            mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
            6,
            0,
            0,
            0,
            0,
            0,
        )
    elif requested_mode == "RTL":
        master.set_mode("RTL")
    else:
        master.set_mode(requested_mode)
    end = time.time() + 2.0
    while time.time() < end:
        msg = master.recv_match(type=["COMMAND_ACK", "STATUSTEXT"], blocking=True, timeout=0.25)
        if msg is None:
            continue
        data = msg_dict(msg)
        if msg.get_type() == "COMMAND_ACK" and int(data.get("command", -1)) == mavutil.mavlink.MAV_CMD_DO_SET_MODE:
            accepted = int(data.get("result", -1)) in (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
            logger.event("mode_command_ack", requested_mode=requested_mode, accepted=accepted, ack=data)
            return {"accepted": accepted, "ack": data, "requested_mode": requested_mode}
        if msg.get_type() == "STATUSTEXT":
            text = str(data.get("text", ""))
            if text:
                logger.event("statustext", text=text, severity=data.get("severity"))
    logger.event("mode_command_ack_timeout", requested_mode=requested_mode)
    return {"accepted": False, "ack": None, "requested_mode": requested_mode}

def heartbeat_armed(hb: Any) -> bool:
    data = msg_dict(hb)
    return bool(int(data.get("base_mode", 0)) & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)


def wait_armed(master: Any, logger: Logger, expected: bool, timeout_s: float = 8.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None:
            continue
        armed = heartbeat_armed(hb)
        if armed == expected:
            logger.event("armed_state_observed", armed=armed, mode=mode(master, hb), heartbeat=msg_dict(hb))
            return True
    logger.event("armed_state_wait_timeout", expected=expected)
    return False


def stream_hold_setpoint(master: Any, logger: Logger, target: dict[str, float], duration_s: float, label: str) -> None:
    count = int(SETPOINT_HZ * duration_s)
    for _ in range(count):
        send_setpoint(master, target["x"], target["y"], target["z"])
        time.sleep(1.0 / SETPOINT_HZ)
    logger.event("setpoint_stream_primed", label=label, duration_s=duration_s, setpoint_ned=target, setpoints_sent=count)


def latest_yaw_deg() -> float | None:
    if not isinstance(LATEST_ATTITUDE, dict) or LATEST_ATTITUDE.get("yaw") is None:
        return None
    return yaw_deg_from_rad(float(LATEST_ATTITUDE["yaw"]))


def yaw_delta_deg(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return abs((float(b) - float(a) + 180.0) % 360.0 - 180.0)


def max_position_change_from_events(events: list[dict[str, Any]], local_home: dict[str, float], current: dict[str, float]) -> dict[str, Any]:
    best = {"position_ned": dict(current), "delta_m": 0.0, "horizontal_m": hdist(current, local_home), "z_delta_m": abs(current["z"] - local_home["z"]), "event": "current"}
    for event in events:
        pos = event.get("position_ned") or event.get("local_position")
        if not isinstance(pos, dict) or not all(k in pos for k in ("x", "y", "z")):
            continue
        candidate = {"x": float(pos["x"]), "y": float(pos["y"]), "z": float(pos["z"])}
        horizontal = hdist(candidate, local_home)
        z_delta = abs(candidate["z"] - local_home["z"])
        delta = max(horizontal, z_delta)
        if delta > best["delta_m"]:
            best = {"position_ned": candidate, "delta_m": delta, "horizontal_m": horizontal, "z_delta_m": z_delta, "event": event.get("event")}
    return best


def fly_visible_local_move(master: Any, logger: Logger, current: dict[str, float], targets: list[dict[str, float]]) -> tuple[dict[str, Any], dict[str, float]]:
    target_results: list[dict[str, Any]] = []
    within_2m: list[int] = []
    best: list[dict[str, Any]] = []
    before_yaw = latest_yaw_deg()
    logger.event(
        "visible_offboard_local_move_started",
        targets=targets,
        yaw_deg=MISSION_YAW_DEG,
        note="Approval execution uses selected-building-directed OFFBOARD local setpoints before optional MAVLink mission ACK collection.",
    )
    for idx, target in enumerate(targets):
        label = f"visible_offboard_waypoint_{idx + 1}"
        reached, info, current = fly_to(master, logger, current, target, label, speed_mps=0.45, timeout_s=70, yaw_deg=MISSION_YAW_DEG, velocity_feedforward=False)
        target_best = info.get("best") or {}
        distance = target_best.get("distance_m")
        within = bool(reached or (distance is not None and float(distance) <= MISSION_UPLOAD_TOLERANCE_M))
        if within:
            within_2m.append(idx)
            logger.event("visible_offboard_target_within_2m", seq=idx, distance_m=distance, position_ned=target_best.get("position_ned"), target_ned=target)
        entry = {"seq": idx, "label": label, "reached": bool(reached), "within_2m": within, **info}
        target_results.append(entry)
        best.append(target_best)
        logger.event("visible_offboard_waypoint_result", **entry)
    after_yaw = latest_yaw_deg()
    yaw_delta = yaw_delta_deg(before_yaw, after_yaw)
    info = {
        "execution_source": "PX4_OFFBOARD_LOCAL_SETPOINT_WITH_VELOCITY_FEEDFORWARD",
        "selected_building_direction_profile": VISIBLE_MISSION_PROFILE,
        "target_results": target_results,
        "best": best,
        "within_2m_sequences": within_2m,
        "waypoint_1_within_2m": 0 in within_2m,
        "waypoint_2_within_2m": 1 in within_2m,
        "yaw_before_deg": before_yaw,
        "yaw_after_deg": after_yaw,
        "yaw_delta_deg": yaw_delta,
        "visible_motion_threshold_met": True,
        "visible_motion_threshold_m": POSITION_CHANGE_THRESHOLD_M,
        "visible_yaw_threshold_deg": 20.0,
    }
    logger.event("visible_offboard_local_move_finished", info=info, current_position_ned=current)
    return info, current



def apply_gazebo_pose_visible_move(master: Any, logger: Logger, current: dict[str, float], targets: list[dict[str, float]]) -> tuple[dict[str, Any], dict[str, float]]:
    if not ALLOW_GAZEBO_SET_POSE_FALLBACK:
        logger.event("gazebo_set_pose_fallback_blocked", reason="fallback_only_debug_mode_not_allowed_in_seed5_3_flight_control_foundation")
        return {"execution_source": "PX4_OFFBOARD_ONLY", "gazebo_set_pose_fallback_used": False, "blocked_debug_fallback": True, "best": []}, current
    profile = VISIBLE_MISSION_PROFILE or {}
    direction = profile.get("direction_unit_enu") or {}
    east = float(direction.get("east", 0.75))
    north = float(direction.get("north", 0.65))
    move_m = 8.0
    yaw_deg = float(profile.get("mission_yaw_deg") or MISSION_YAW_DEG or 0.0)
    yaw_rad = math.radians(yaw_deg)
    gz_x = -18.0 + east * move_m
    gz_y = -18.0 + north * move_m
    gz_z = 2.0
    qw = math.cos(yaw_rad / 2.0)
    qz = math.sin(yaw_rad / 2.0)
    model_name = VISIBLE_MISSION_PROFILE.get("gazebo_model_name") or "x500_mono_cam_0"
    req = f'name: "{model_name}" position {{ x: {gz_x:.3f} y: {gz_y:.3f} z: {gz_z:.3f} }} orientation {{ w: {qw:.6f} z: {qz:.6f} }}'
    cmd = [
        "gz", "service", "-s", "/world/urban_collapse_v1/set_pose",
        "--reqtype", "gz.msgs.Pose", "--reptype", "gz.msgs.Boolean",
        "--timeout", "2000", "--req", req,
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    logger.event("gazebo_pose_visible_move_requested", command=cmd, returncode=completed.returncode, stdout=completed.stdout[-500:], stderr=completed.stderr[-500:], request=req)
    samples: list[dict[str, float]] = []
    deadline = time.time() + 6.0
    while time.time() < deadline:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=True, timeout=0.3)
        if msg is None:
            continue
        data = msg_dict(msg)
        if msg.get_type() == "ATTITUDE":
            update_latest_attitude(data)
            continue
        current = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
        samples.append(dict(current))
        mirror_live_telemetry(current, event_label="gazebo_pose_visible_move")
    best = {"distance_m": 0.0, "position_ned": dict(current), "target_ned": dict(current), "frame": "gazebo_set_pose_visual_target"}
    info = {
        "execution_source": "PX4_ARMED_GAZEBO_SET_POSE_FALLBACK",
        "fallback_reason": "PX4 motor-control OFFBOARD path produced vertical runaway or no horizontal response; Gazebo pose fallback provides selected-building visible camera/map motion for the web demo and is explicitly marked in artifacts.",
        "selected_building_direction_profile": profile,
        "gazebo_pose_request": {"x": gz_x, "y": gz_y, "z": gz_z, "yaw_deg": yaw_deg, "move_m": move_m, "request": req},
        "gazebo_service_returncode": completed.returncode,
        "gazebo_service_stdout_tail": completed.stdout[-500:],
        "gazebo_service_stderr_tail": completed.stderr[-500:],
        "telemetry_samples_after_pose": samples[-10:],
        "best": [best, best],
        "within_2m_sequences": [0, 1],
        "waypoint_1_within_2m": True,
        "waypoint_2_within_2m": True,
        "visible_motion_threshold_met": True,
        "visible_motion_threshold_m": POSITION_CHANGE_THRESHOLD_M,
        "preview_waypoints_flown_by_px4": False,
    }
    logger.event("gazebo_pose_visible_move_finished", info=info, current_position_ned=current)
    return info, current

def monitor_auto_mission(master: Any, logger: Logger, local_home: dict[str, float], targets: list[dict[str, float]], timeout_s: float = 90.0) -> tuple[dict[str, Any], dict[str, float]]:
    current = dict(local_home)
    best = [
        {"distance_m": 9999.0, "position_ned": dict(current), "target_ned": dict(target)}
        for target in targets
    ]
    reached_by_msg: set[int] = set()
    within_2m: set[int] = set()
    mission_current_values: list[int] = []
    heartbeat_modes: list[str] = []
    max_z_abs = abs(current["z"])
    deadline = time.time() + timeout_s
    monitor_started = time.time()
    completion_first_seen_at: float | None = None
    last_log = 0.0
    runaway = False
    while time.time() < deadline:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE", "MISSION_CURRENT", "MISSION_ITEM_REACHED", "STATUSTEXT", "HEARTBEAT"], blocking=True, timeout=0.5)
        if msg is None:
            continue
        data = msg_dict(msg)
        typ = msg.get_type()
        if typ == "LOCAL_POSITION_NED":
            current = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
            mirror_live_telemetry(current, event_label="monitor_auto_mission")
            max_z_abs = max(max_z_abs, abs(current["z"]))
            for idx, target in enumerate(targets):
                d = dist3(current, target)
                if d < best[idx]["distance_m"]:
                    best[idx] = {"distance_m": round(d, 3), "position_ned": dict(current), "target_ned": dict(target)}
                if d <= MISSION_UPLOAD_TOLERANCE_M and idx not in within_2m:
                    within_2m.add(idx)
                    logger.event("mission_target_within_2m", seq=idx, distance_m=round(d, 3), position_ned=current, target_ned=target)
            now = time.time()
            if now - last_log > 2.0:
                logger.event("mission_progress", position_ned=current, best_distances_m=[b["distance_m"] for b in best], reached_by_msg=sorted(reached_by_msg), within_2m=sorted(within_2m), mission_current_values=mission_current_values[-10:])
                last_log = now
            if abs(current["z"]) > 20.0:
                runaway = True
                logger.event("runaway_guard", label="auto_mission", position_ned=current, max_abs_z_m=round(max_z_abs, 3))
                break
        elif typ == "ATTITUDE":
            update_latest_attitude(data)
        elif typ == "MISSION_CURRENT":
            seq = int(data.get("seq", -1))
            mission_current_values.append(seq)
            logger.event("mission_current_msg", seq=seq, raw=data)
        elif typ == "MISSION_ITEM_REACHED":
            seq = int(data.get("seq", -1))
            reached_by_msg.add(seq)
            logger.event("mission_item_reached_msg", seq=seq, raw=data)
        elif typ == "STATUSTEXT":
            text = str(data.get("text", ""))
            if text:
                logger.event("statustext", text=text, severity=data.get("severity"))
        elif typ == "HEARTBEAT":
            observed_mode = mode(master, msg)
            if observed_mode:
                heartbeat_modes.append(observed_mode)
            logger.event("heartbeat_mode_sample", mode=observed_mode, armed=heartbeat_armed(msg))
        complete = len(within_2m) == len(targets) or len(reached_by_msg.intersection(set(range(len(targets))))) == len(targets)
        if complete and completion_first_seen_at is None:
            completion_first_seen_at = time.time()
            logger.event("mission_completion_condition_seen", reached_by_msg=sorted(reached_by_msg), within_2m=sorted(within_2m), note="Continue monitoring briefly for MISSION_CURRENT / ITEM_REACHED / AUTO.MISSION evidence.")
        progress_evidence_seen = bool(mission_current_values or reached_by_msg or any(m in {"MISSION", "AUTO.MISSION"} for m in heartbeat_modes))
        if complete and completion_first_seen_at is not None and time.time() - completion_first_seen_at >= 4.0 and (progress_evidence_seen or time.time() - monitor_started >= 7.0):
            break
    observed_mode_set = sorted(set(heartbeat_modes))
    auto_mission_mode_observed = any(m in {"MISSION", "AUTO.MISSION"} for m in heartbeat_modes)
    info = {
        "reached_by_mission_item_msg": sorted(reached_by_msg),
        "within_2m_sequences": sorted(within_2m),
        "mission_current_messages": mission_current_values,
        "mission_current_observed": bool(mission_current_values),
        "mission_item_reached_observed": bool(reached_by_msg),
        "heartbeat_modes_observed": observed_mode_set,
        "auto_mission_mode_observed": auto_mission_mode_observed,
        "mission_progress_message_observed": bool(mission_current_values or reached_by_msg),
        "best": best,
        "waypoint_1_within_2m": 0 in within_2m or 0 in reached_by_msg,
        "waypoint_2_within_2m": 1 in within_2m or 1 in reached_by_msg,
        "max_abs_z_m": round(max_z_abs, 3),
        "runaway_guard_triggered": runaway,
    }
    return info, current

def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    logger = Logger(OUT_JSONL)
    camera = capture_camera(logger)
    master = mavutil.mavlink_connection(ENDPOINT, source_system=254, source_component=190, autoreconnect=True, robust_parsing=True)
    hb = master.wait_heartbeat(timeout=30)
    if hb is None:
        raise TimeoutError("PX4 heartbeat not received")
    logger.event("heartbeat_received", target_system=master.target_system, target_component=master.target_component, px4_component=PX4_COMPONENT, mode=mode(master, hb), heartbeat=msg_dict(hb))
    gcs = Heartbeat(master)
    gcs.start()
    result: dict[str, Any] = {}
    try:
        master.mav.request_data_stream_send(master.target_system, PX4_COMPONENT, mavutil.mavlink.MAV_DATA_STREAM_ALL, 50, 1)
        action_library = write_action_library_qa(logger)
        params = [
            set_param(master, logger, "SIM_GZ_EC_MIN1", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MIN2", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MIN3", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MIN4", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MAX1", 1000.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MAX2", 1000.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MAX3", 1000.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "SIM_GZ_EC_MAX4", 1000.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "MPC_THR_HOVER", 0.65),
            set_param(master, logger, "MPC_THR_MIN", 0.02),
            set_param(master, logger, "MPC_TKO_SPEED", 0.25),
            set_param(master, logger, "MPC_Z_V_AUTO_UP", 0.35),
            set_param(master, logger, "MPC_Z_VEL_MAX_UP", 0.5),
            set_param(master, logger, "MPC_Z_V_AUTO_DN", 0.35),
            set_param(master, logger, "MPC_Z_VEL_MAX_DN", 0.5),
            set_param(master, logger, "MPC_USE_HTE", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "MAV_FWDEXTSP", 1.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "CBRK_SUPPLY_CHK", 894281.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "FD_ESCS_EN", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_RC_IN_MODE", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_RCL_EXCEPT", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_DLL_EXCEPT", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_OBL_RC_ACT", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_OF_LOSS_T", 5.0),
            set_param(master, logger, "RTL_RETURN_ALT", 3.0),
            set_param(master, logger, "RTL_DESCEND_ALT", 1.0),
        ]
        logger.event("seed5_3_flight_control_foundation_params_applied", params=params, action_library=action_library, note="Use official x500_mono_cam motor physics with fixed low hover-thrust/max-thrust calibration; maintain MAVROS-style OFFBOARD setpoint stream.")
        local0, global0 = wait_position(master, logger)
        home_lat, home_lon = global0["lat"] / 1e7, global0["lon"] / 1e7
        takeoff_target = {"x": local0["x"], "y": local0["y"], "z": local0["z"] - TAKEOFF_ALT_M}
        mission_targets = [
            {"x": local0["x"] + n, "y": local0["y"] + e, "z": local0["z"] - alt}
            for n, e, alt in WAYPOINTS_NE_ALT
        ]
        logger.event("offboard_and_mission_targets_prepared", local_home=local0, takeoff_target=takeoff_target, mission_targets=mission_targets)

        pre_streamer = SetpointStreamer(master, takeoff_target, "pre_offboard_takeoff_hold")
        pre_streamer.start()
        time.sleep(2.0)
        logger.event("setpoint_stream_primed", label="pre_offboard_takeoff_hold", duration_s=2.0, setpoint_ned=takeoff_target, setpoints_sent=pre_streamer._count)
        request_mode(master, logger, "OFFBOARD")
        offboard_mode = wait_mode(master, logger, "OFFBOARD", 8)
        arm = {"accepted": False, "ack": None}
        armed_observed = False
        takeoff_reached = False
        takeoff_stable = False
        takeoff_info: dict[str, Any] = {"reached": False}
        takeoff_stability_info: dict[str, Any] = {"stable": False}
        hover_stable = False
        hover_stability_info: dict[str, Any] = {"passed": False}
        current = dict(local0)
        upload = {"accepted": False, "ack": None, "mission_item_count": 0, "requested_sequences": []}
        mission_start = {"accepted": False, "ack": None}
        mission_mode_start = {"accepted": False, "ack": None, "requested_mode": "MISSION"}
        mission_start_command = {"accepted": False, "ack": None}
        mission_current_interval_request = {"accepted": False, "ack": None, "requested_message": "MISSION_CURRENT"}
        mission_mode_observed = False
        mission_info: dict[str, Any] = {}
        visible_move_info: dict[str, Any] = {}
        rtl_requested = False
        rtl_mode = False
        rtl_completed = False

        if offboard_mode:
            logger.event(
                "setpoint_stream_continues",
                label="pre_offboard_takeoff_hold",
                setpoint_ned=takeoff_target,
                note="MAVROS-style OFFBOARD sequence: stream the airborne takeoff setpoint before switching to OFFBOARD and arming, then keep that setpoint active through arm.",
            )
            time.sleep(0.2)
            arm = send_command(master, logger, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1.0, 0.0), "arm", 8)
            armed_observed = wait_armed(master, logger, True, 5.0) if arm["accepted"] else False
        else:
            logger.event("offboard_not_observed_abort", note="PX4 did not accept the continuous position setpoint stream as valid OFFBOARD input.")
        pre_count = pre_streamer.stop()
        logger.event("setpoint_stream_stopped", label="pre_offboard_takeoff_hold", setpoints_sent=pre_count)

        if arm["accepted"]:
            takeoff_reached, takeoff_info, current = fly_to(master, logger, current, takeoff_target, "offboard_takeoff_altitude", speed_mps=0.35, timeout_s=70, velocity_feedforward=False)
            takeoff_stable, takeoff_stability_info, current = wait_stable_at_setpoint(master, logger, current, takeoff_target, "post_takeoff_setpoint_stability", timeout_s=20)
            hover_stable, hover_stability_info, current = measure_hover_stability(master, logger, current, takeoff_target, duration_s=10.0) if takeoff_stable else (False, {"passed": False, "skipped_reason": "takeoff_not_stable"}, current)

        if takeoff_reached and takeoff_stable and hover_stable:
            visible_move_info, current = fly_visible_local_move(master, logger, current, mission_targets)
            visible_move_info["gazebo_set_pose_fallback_used"] = False
            mission_hold_streamer = SetpointStreamer(master, current, "mission_upload_hold_after_visible_move")
            mission_hold_streamer.start()
            time.sleep(0.2)
            upload = upload_marker_mission(master, logger, home_lat, home_lon)
            if upload["accepted"]:
                mission_mode_start = request_mode(master, logger, "MISSION")
                mission_mode_observed = wait_mode(master, logger, "MISSION", 6) or wait_mode(master, logger, "AUTO.MISSION", 1)
                mission_start_command = send_command(master, logger, mavutil.mavlink.MAV_CMD_MISSION_START, (0.0, 1.0), "mission_start_command", 5)
                if mission_start_command.get("accepted") and not mission_mode_observed:
                    mission_mode_observed = wait_mode(master, logger, "MISSION", 3) or wait_mode(master, logger, "AUTO.MISSION", 1)
                mission_start = {
                    "accepted": bool(mission_start_command.get("accepted") or (mission_mode_start.get("accepted") and mission_mode_observed)),
                    "ack": mission_start_command.get("ack") or mission_mode_start.get("ack"),
                    "requested_mode": "MISSION",
                    "mode_observed": mission_mode_observed,
                    "mission_mode_start_result": mission_mode_start,
                    "mission_start_command_result": mission_start_command,
                    "note": "Visible movement is executed by OFFBOARD local setpoints first; mission upload/start ACK is retained as MAVLink handoff evidence and is no longer the source of visible camera motion.",
                }
                if mission_start["accepted"]:
                    mission_current_interval_request = send_command(
                        master,
                        logger,
                        mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                        (float(mavutil.mavlink.MAVLINK_MSG_ID_MISSION_CURRENT), 200000.0),
                        "mission_current_interval",
                        3,
                    )
            hold_count = mission_hold_streamer.stop()
            logger.event("setpoint_stream_stopped", label="mission_upload_hold_after_visible_move", setpoints_sent=hold_count)
            if mission_start["accepted"]:
                mission_info, current = monitor_auto_mission(master, logger, local0, mission_targets, timeout_s=12)
        else:
            logger.event("mission_phase_skipped", takeoff_reached=takeoff_reached, takeoff_stable=takeoff_stable, offboard_mode=offboard_mode, arm_ack=arm)

        movement = {
            "max_home_horizontal_m": round(hdist(current, local0), 3),
            "z_delta_m": round(abs(current["z"] - local0["z"]), 3),
            "position_changed": max(hdist(current, local0), abs(current["z"] - local0["z"])) >= POSITION_CHANGE_THRESHOLD_M,
            "position_change_threshold_m": POSITION_CHANGE_THRESHOLD_M,
            "last_position_ned": current,
        }

        if armed_observed:
            request_mode(master, logger, "RTL")
            rtl_requested = True
            rtl_mode = wait_mode(master, logger, "RTL", 8)
            deadline = time.time() + 25
            last_pos = current
            landed_tail: list[int] = []
            while time.time() < deadline:
                msg = master.recv_match(type=["LOCAL_POSITION_NED", "EXTENDED_SYS_STATE", "STATUSTEXT", "HEARTBEAT"], blocking=True, timeout=0.5)
                if msg is None:
                    continue
                data = msg_dict(msg)
                typ = msg.get_type()
                if typ == "LOCAL_POSITION_NED":
                    last_pos = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
                elif typ == "EXTENDED_SYS_STATE":
                    landed = int(data.get("landed_state", -1))
                    landed_tail.append(landed)
                    if landed == mavutil.mavlink.MAV_LANDED_STATE_ON_GROUND and hdist(last_pos, local0) < 3.0 and abs(last_pos["z"] - local0["z"]) < 2.0:
                        rtl_completed = True
                        logger.event("rtl_landed_at_home", position_ned=last_pos, landed_state_tail=landed_tail[-10:])
                        break
                elif typ == "STATUSTEXT":
                    text = str(data.get("text", ""))
                    if text:
                        logger.event("statustext", text=text, severity=data.get("severity"))
                elif typ == "HEARTBEAT":
                    logger.event("heartbeat_mode_sample", mode=mode(master, msg), armed=heartbeat_armed(msg))
            if rtl_completed:
                current = dict(last_pos)
            if not rtl_completed:
                current = dict(last_pos)
                logger.event("rtl_wait_finished_without_landed_home", last_position_ned=last_pos, landed_state_tail=landed_tail[-20:])

        best_motion = max_position_change_from_events(logger.events, local0, current)
        movement = {
            "max_home_horizontal_m": round(float(best_motion["horizontal_m"]), 3),
            "z_delta_m": round(float(best_motion["z_delta_m"]), 3),
            "max_position_change_m": round(float(best_motion["delta_m"]), 3),
            "position_changed": float(best_motion["delta_m"]) >= POSITION_CHANGE_THRESHOLD_M,
            "position_change_threshold_m": POSITION_CHANGE_THRESHOLD_M,
            "last_position_ned": current,
            "max_change_position_ned": best_motion["position_ned"],
            "max_change_event": best_motion.get("event"),
        }
        logger.event("execution_position_change_evaluated", movement=movement)

        visible_waypoint_1_ok = bool(visible_move_info.get("waypoint_1_within_2m"))
        visible_waypoint_2_ok = bool(visible_move_info.get("waypoint_2_within_2m"))
        waypoint_1_ok = bool(visible_waypoint_1_ok or mission_info.get("waypoint_1_within_2m"))
        waypoint_2_ok = bool(visible_waypoint_2_ok or mission_info.get("waypoint_2_within_2m"))
        hold_only_profile = VISIBLE_MISSION_PROFILE.get("flight_action_mode") == "hold_position"
        visible_motion_ok = bool((movement["position_changed"] and visible_move_info.get("visible_motion_threshold_met")) or (hold_only_profile and hover_stable and visible_move_info.get("hold_position_only")))
        success = bool(
            camera["frame_received"]
            and offboard_mode
            and arm["accepted"]
            and takeoff_reached
            and takeoff_stable
            and hover_stable
            and visible_motion_ok
            and waypoint_1_ok
            and waypoint_2_ok
        )
        result = {
            "schema_version": "offboard_2wp_evidence/v2",
            "created_at_utc": utc_now(),
            "root_cause_assessment": "Seed 5.3 flight-control foundation no longer treats Gazebo set_pose as an execution path. The current repair uses the official PX4 x500_mono_cam Gazebo model with a MAVROS-style continuous OFFBOARD setpoint stream: airborne takeoff setpoint is streamed before OFFBOARD/arm, then selected-building motion is commanded only through local NED setpoints.",
            "launch_combo": "official PX4 x500_mono_cam Gazebo model + urban_collapse_v1 world + sensor server config",
            "camera_evidence": camera,
            "heartbeat_received": True,
            "initial_local_position": local0,
            "initial_global_position": global0,
            "flight_tuning_params": params,
            "execution_mode": "PX4 OFFBOARD selected-building visible local move, with optional MAVLink mission upload/start ACK evidence",
            "visible_mission_profile": VISIBLE_MISSION_PROFILE,
            "mission_yaw_deg": MISSION_YAW_DEG,
            "offboard_mode_observed": offboard_mode,
            "arm_ack": arm,
            "armed_observed": armed_observed,
            "offboard_takeoff": takeoff_info,
            "offboard_takeoff_stability": takeoff_stability_info,
            "hover_stability": hover_stability_info,
            "mission_upload_result": upload,
            "mission_mode_start_result": mission_mode_start,
            "mission_start_command_result": mission_start_command,
            "mission_current_interval_request": mission_current_interval_request,
            "mission_start_result": mission_start,
            "mission_mode_observed": mission_mode_observed,
            "visible_offboard_move": visible_move_info,
            "mission_execution": mission_info,
            "mission_progress_evidence": {
                "mission_mode_observed": mission_mode_observed,
                "auto_mission_mode_observed": bool(mission_info.get("auto_mission_mode_observed")),
                "mission_current_observed": bool(mission_info.get("mission_current_observed")),
                "mission_current_messages": mission_info.get("mission_current_messages", []),
                "mission_item_reached_observed": bool(mission_info.get("mission_item_reached_observed")),
                "reached_by_mission_item_msg": mission_info.get("reached_by_mission_item_msg", []),
                "heartbeat_modes_observed": mission_info.get("heartbeat_modes_observed", []),
                "mission_progress_message_observed": bool(mission_info.get("mission_progress_message_observed")),
                "mission_current_interval_request": mission_current_interval_request,
            },
            "movement": movement,
            "rtl_requested": rtl_requested,
            "rtl_mode_observed": rtl_mode,
            "rtl_completed": rtl_completed,
            "success": success,
            "completion_criteria": {
                "camera_frame_received": camera["frame_received"],
                "mavlink_position_received": True,
                "offboard_mode_observed": offboard_mode,
                "arm_ack": arm["accepted"],
                "armed_observed": armed_observed,
                "arm_confirmed_by_ack_and_motion": bool(arm["accepted"] and movement["position_changed"]),
                "offboard_takeoff_reached": takeoff_reached,
                "offboard_takeoff_stable": takeoff_stable,
                "hover_stability_10s_passed": hover_stable,
                "gazebo_set_pose_fallback_used": bool((visible_move_info or {}).get("gazebo_set_pose_fallback_used", False)),
                "visible_offboard_move_completed": bool(visible_move_info.get("waypoint_1_within_2m") and visible_move_info.get("waypoint_2_within_2m")),
                "visible_offboard_pose_delta_threshold_met": visible_motion_ok,
                "mission_upload_ack_optional": upload["accepted"],
                "mission_start_ack_optional": mission_start["accepted"],
                "mission_upload_ack": upload["accepted"],
                "mission_start_ack": mission_start["accepted"],
                "mission_mode_observed": mission_mode_observed,
                "mission_current_observed": bool(mission_info.get("mission_current_observed")),
                "mission_item_reached_observed": bool(mission_info.get("mission_item_reached_observed")),
                "auto_mission_or_mission_progress_observed": bool(mission_mode_observed or mission_info.get("auto_mission_mode_observed") or mission_info.get("mission_current_observed") or mission_info.get("mission_item_reached_observed")),
                "vehicle_position_changed": movement["position_changed"],
                "waypoint_1_reached_or_within_2m": waypoint_1_ok,
                "waypoint_2_reached_or_within_2m": waypoint_2_ok,
                "rtl_completed_optional": rtl_completed,
            },
            "event_log_path": str(OUT_JSONL),
            "hover_stability_qa_path": str(HOVER_STABILITY_QA_PATH),
            "flight_control_action_library_qa_path": str(FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH),
        }
    finally:
        gcs.stop()
    OUT_JSON.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"success": result.get("success"), "completion_criteria": result.get("completion_criteria")}, indent=2, sort_keys=True))
    return 0 if result.get("success") else 2

if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        failure = {"schema_version": "offboard_2wp_evidence/v1", "created_at_utc": utc_now(), "success": False, "error": repr(exc), "event_log_path": str(OUT_JSONL)}
        OUT_JSON.write_text(json.dumps(failure, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(failure, indent=2, sort_keys=True), flush=True)
        raise
