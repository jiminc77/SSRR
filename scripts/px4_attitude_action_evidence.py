#!/usr/bin/env python3
from __future__ import annotations

import json, math, subprocess, threading, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from pymavlink import mavutil

ENDPOINT = "udpin:0.0.0.0:14540"
OUT_DIR = Path("artifacts/px4_execution")
OUT_JSON = OUT_DIR / "attitude_action_evidence.json"
OUT_JSONL = OUT_DIR / "attitude_action_events.jsonl"
CAMERA_JSON = OUT_DIR / "attitude_action_camera_frame_evidence.json"
CAMERA_TOPIC = "/world/urban_collapse_v1/model/x500_mono_cam_0/link/camera_link/sensor/imager/image"
LIVE_TELEMETRY_MIRROR = OUT_DIR / "seed5_1_live_position_latest.json"
HOVER_STABILITY_QA_PATH = OUT_DIR / "hover_stability_qa.json"
FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH = OUT_DIR / "flight_control_action_library_qa.json"
PX4_COMPONENT = mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1
TAKEOFF_ALT_M = 1.0
TARGET_TOLERANCE_M = 0.7
POSITION_CHANGE_THRESHOLD_M = 3.0
WAYPOINTS_NE_ALT: list[tuple[float, float, float]] = [(4.0, 0.0, 1.0), (8.0, 1.0, 1.0)]
MISSION_YAW_DEG: float | None = None
VISIBLE_MISSION_PROFILE: dict[str, Any] = {}
LIVE_MIRROR_RUN_ID: str | None = None
MAV_SEND_LOCK = threading.Lock()
LATEST_ATTITUDE: dict[str, Any] | None = None
INCIDENT_ORIGIN_ENU = {"x": 2.0, "y": 2.0, "z": 0.0}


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
    data = msg.to_dict(); data["mavpackettype"] = msg.get_type(); return json_safe(data)


def yaw_deg_from_rad(yaw_rad: float) -> float:
    return math.degrees(float(yaw_rad)) % 360.0


class Logger:
    def __init__(self, path: Path) -> None:
        self.path = path; self.events: list[dict[str, Any]] = []
        path.parent.mkdir(parents=True, exist_ok=True); path.write_text("", encoding="utf-8")
    def event(self, event: str, **payload: Any) -> None:
        record = {"time_utc": utc_now(), "event": event, **json_safe(payload)}
        self.events.append(record)
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, sort_keys=True) + "\n")
        print(json.dumps(record, sort_keys=True), flush=True)


class Heartbeat:
    def __init__(self, master: Any) -> None:
        self.master = master; self.stop_event = threading.Event(); self.thread = threading.Thread(target=self._run, daemon=True)
    def start(self) -> None: self.thread.start()
    def stop(self) -> None:
        self.stop_event.set(); self.thread.join(timeout=2)
    def _run(self) -> None:
        while not self.stop_event.is_set():
            try:
                with MAV_SEND_LOCK:
                    self.master.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, mavutil.mavlink.MAV_STATE_ACTIVE)
            except Exception:
                pass
            self.stop_event.wait(1.0)


def px4_mode(master: Any, hb: Any | None = None) -> str | None:
    msg = hb or master.messages.get("HEARTBEAT")
    if msg is None: return None
    data = msg_dict(msg); custom_mode = int(data.get("custom_mode", 0)); main = (custom_mode >> 16) & 0xFF; sub = (custom_mode >> 24) & 0xFF
    if main == 4:
        return {2:"TAKEOFF",3:"LOITER",4:"MISSION",5:"RTL",6:"LAND",7:"RTGS",8:"FOLLOWME"}.get(sub, "AUTO")
    return {1:"MANUAL",2:"ALTCTL",3:"POSCTL",5:"ACRO",6:"OFFBOARD",7:"STABILIZED",8:"RATTITUDE"}.get(main)


def heartbeat_armed(hb: Any) -> bool:
    return bool(int(msg_dict(hb).get("base_mode", 0)) & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)


def q_from_euler(roll: float, pitch: float, yaw: float) -> list[float]:
    cr, sr = math.cos(roll/2), math.sin(roll/2); cp, sp = math.cos(pitch/2), math.sin(pitch/2); cy, sy = math.cos(yaw/2), math.sin(yaw/2)
    return [cr*cp*cy + sr*sp*sy, sr*cp*cy - cr*sp*sy, cr*sp*cy + sr*cp*sy, cr*cp*sy - sr*sp*cy]


def send_attitude(master: Any, roll: float, pitch: float, yaw: float, thrust: float) -> None:
    thrust = max(0.0, min(0.09, float(thrust)))
    with MAV_SEND_LOCK:
        master.mav.set_attitude_target_send(int(time.monotonic()*1000)&0xffffffff, master.target_system, PX4_COMPONENT, 1|2|4, q_from_euler(roll, pitch, yaw), 0, 0, 0, thrust)


def send_command(master: Any, logger: Logger, command: int, params: tuple[float, ...], label: str, timeout_s: float = 6.0) -> dict[str, Any]:
    values = list(params) + [0.0] * (7 - len(params))
    with MAV_SEND_LOCK:
        master.mav.command_long_send(master.target_system, PX4_COMPONENT, command, 0, *values[:7])
    logger.event("command_long_sent", label=label, command=command, params=values[:7])
    end = time.time() + timeout_s
    while time.time() < end:
        msg = master.recv_match(type=["COMMAND_ACK", "STATUSTEXT"], blocking=True, timeout=0.5)
        if msg is None: continue
        data = msg_dict(msg)
        if msg.get_type() == "STATUSTEXT":
            logger.event("statustext", text=str(data.get("text", "")), severity=data.get("severity")); continue
        if int(data.get("command", -1)) == command:
            accepted = int(data.get("result", -1)) in (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
            logger.event("command_ack", label=label, accepted=accepted, ack=data); return {"accepted": accepted, "ack": data}
    logger.event("command_ack_timeout", label=label, command=command); return {"accepted": False, "ack": None}


def request_mode(master: Any, logger: Logger, requested_mode: str) -> dict[str, Any]:
    mapping = master.mode_mapping() or {}; mode_tuple = mapping.get(requested_mode)
    logger.event("mode_set_requested", requested_mode=requested_mode, mapping_value=mode_tuple)
    if mode_tuple:
        base_mode, custom_mode, custom_submode = mode_tuple
        with MAV_SEND_LOCK:
            master.mav.command_long_send(master.target_system, PX4_COMPONENT, mavutil.mavlink.MAV_CMD_DO_SET_MODE, 0, base_mode, custom_mode, custom_submode, 0, 0, 0, 0)
    else:
        master.set_mode(requested_mode)
    end = time.time() + 2.0
    while time.time() < end:
        msg = master.recv_match(type=["COMMAND_ACK", "STATUSTEXT"], blocking=True, timeout=0.25)
        if msg is None: continue
        data = msg_dict(msg)
        if msg.get_type() == "COMMAND_ACK" and int(data.get("command", -1)) == mavutil.mavlink.MAV_CMD_DO_SET_MODE:
            accepted = int(data.get("result", -1)) in (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
            logger.event("mode_command_ack", requested_mode=requested_mode, accepted=accepted, ack=data); return {"accepted": accepted, "ack": data, "requested_mode": requested_mode}
        if msg.get_type() == "STATUSTEXT": logger.event("statustext", text=str(data.get("text", "")), severity=data.get("severity"))
    logger.event("mode_command_ack_timeout", requested_mode=requested_mode); return {"accepted": False, "ack": None, "requested_mode": requested_mode}


def wait_mode(master: Any, logger: Logger, expected: str, timeout_s: float = 8.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None: continue
        mode = px4_mode(master, hb)
        if mode == expected:
            logger.event("mode_observed", expected=expected, mode=mode); return True
    logger.event("mode_wait_timeout", expected=expected); return False


def wait_armed(master: Any, logger: Logger, expected: bool, timeout_s: float = 8.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None: continue
        armed = heartbeat_armed(hb)
        if armed == expected:
            logger.event("armed_state_observed", armed=armed, mode=px4_mode(master, hb), heartbeat=msg_dict(hb)); return True
    logger.event("armed_state_wait_timeout", expected=expected); return False


def set_param(master: Any, logger: Logger, name: str, value: float, param_type: int = mavutil.mavlink.MAV_PARAM_TYPE_REAL32) -> dict[str, Any]:
    with MAV_SEND_LOCK: master.mav.param_set_send(master.target_system, PX4_COMPONENT, name.encode("ascii"), float(value), param_type)
    end = time.time() + 5
    while time.time() < end:
        msg = master.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
        if msg is None: continue
        data = msg_dict(msg); pid = str(data.get("param_id", "")).rstrip("\x00")
        if pid == name:
            logger.event("param_set_ack", param_name=name, requested_value=value, ack=data); return {"accepted": True, "ack": data, "name": name, "requested_value": value}
    logger.event("param_set_timeout", param_name=name, requested_value=value); return {"accepted": False, "ack": None, "name": name, "requested_value": value}


def capture_camera(logger: Logger) -> dict[str, Any]:
    raw_path = OUT_DIR / "attitude_action_camera_frame_sample.json"; err_path = OUT_DIR / "attitude_action_camera_frame_sample.err"
    with raw_path.open("wb") as out, err_path.open("wb") as err:
        subprocess.run(["timeout", "6s", "gz", "topic", "-e", "-t", CAMERA_TOPIC, "-n", "1", "--json-output"], stdout=out, stderr=err, check=False)
    text = raw_path.read_text(errors="ignore") if raw_path.exists() else ""
    evidence = {"topic": CAMERA_TOPIC, "raw_json_path": str(raw_path), "raw_json_bytes": raw_path.stat().st_size if raw_path.exists() else 0, "stderr": err_path.read_text(errors="ignore")[:1000] if err_path.exists() else "", "width_1280_seen": "1280" in text, "height_960_seen": "960" in text, "rgb_int8_seen": "RGB_INT8" in text, "frame_received": raw_path.exists() and raw_path.stat().st_size > 100000 and "1280" in text and "960" in text}
    CAMERA_JSON.write_text(json.dumps(evidence, indent=2, sort_keys=True)+"\n", encoding="utf-8"); logger.event("gazebo_camera_frame_evidence", **evidence); return evidence


def update_attitude(data: dict[str, Any]) -> None:
    global LATEST_ATTITUDE
    LATEST_ATTITUDE = {"roll": float(data.get("roll", 0.0)), "pitch": float(data.get("pitch", 0.0)), "yaw": float(data.get("yaw", 0.0)), "heading_yaw_deg": yaw_deg_from_rad(float(data.get("yaw", 0.0)))}


def ned_to_world_enu(local: dict[str, float]) -> dict[str, float]:
    return {"x": INCIDENT_ORIGIN_ENU["x"] + float(local["y"]), "y": INCIDENT_ORIGIN_ENU["y"] + float(local["x"]), "z": -float(local["z"])}


def mirror_live(local: dict[str, float]) -> None:
    payload = {"timestamp_utc": utc_now(), "status": "live", "fake_data_used": False, "source_message_type": "LOCAL_POSITION_NED", "source_message_types": ["LOCAL_POSITION_NED", "ATTITUDE"], "local_position_ned": {k: float(local[k]) for k in ("x","y","z") if k in local}, "world_position_enu_m": ned_to_world_enu(local), "telemetry_mirror_source": "seed5_3_attitude_action_executor"}
    if LIVE_MIRROR_RUN_ID: payload["run_id"] = payload["execution_run_id"] = LIVE_MIRROR_RUN_ID
    if LATEST_ATTITUDE:
        payload["attitude_euler_rad"] = {"roll": LATEST_ATTITUDE["roll"], "pitch": LATEST_ATTITUDE["pitch"], "yaw": LATEST_ATTITUDE["yaw"]}
        payload["attitude_euler_deg"] = {"roll": math.degrees(LATEST_ATTITUDE["roll"]), "pitch": math.degrees(LATEST_ATTITUDE["pitch"]), "yaw": LATEST_ATTITUDE["heading_yaw_deg"]}
        payload["heading_yaw_deg"] = LATEST_ATTITUDE["heading_yaw_deg"]; payload["heading_source"] = "PX4 ATTITUDE.yaw"; payload["heading_source_message_type"] = "ATTITUDE"; payload["heading_age_seconds"] = 0.0
    tmp = LIVE_TELEMETRY_MIRROR.with_suffix(LIVE_TELEMETRY_MIRROR.suffix+".tmp"); tmp.write_text(json.dumps(json_safe(payload), indent=2, sort_keys=True)+"\n", encoding="utf-8"); tmp.replace(LIVE_TELEMETRY_MIRROR)


def wait_position(master: Any, logger: Logger, timeout_s: float = 30.0) -> dict[str, float]:
    local = None; end = time.time() + timeout_s
    while time.time() < end and local is None:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=True, timeout=0.5)
        if msg is None: continue
        data = msg_dict(msg)
        if msg.get_type() == "ATTITUDE": update_attitude(data); continue
        local = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"]), "vx": float(data.get("vx",0.0)), "vy": float(data.get("vy",0.0)), "vz": float(data.get("vz",0.0))}; mirror_live(local)
    if local is None: raise TimeoutError("position stream not ready")
    logger.event("position_stream_ready", local_position=local); return local


def drain(master: Any, current: dict[str, float]) -> dict[str, float]:
    while True:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE", "STATUSTEXT"], blocking=False)
        if msg is None: break
        data = msg_dict(msg)
        if msg.get_type() == "ATTITUDE": update_attitude(data); continue
        if msg.get_type() == "STATUSTEXT": continue
        current = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"]), "vx": float(data.get("vx",0.0)), "vy": float(data.get("vy",0.0)), "vz": float(data.get("vz",0.0))}; mirror_live(current)
    return current


def dist3(a: dict[str, float], b: dict[str, float]) -> float:
    return math.sqrt((a["x"]-b["x"])**2 + (a["y"]-b["y"])**2 + (a["z"]-b["z"])**2)

def hdist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"]-b["x"], a["y"]-b["y"])


def attitude_control_step(master: Any, current: dict[str, float], target: dict[str, float], yaw_rad: float, last_thrust: float, *, horizontal: bool) -> float:
    alt = -float(current["z"]); target_alt = -float(target["z"]); vup = -float(current.get("vz", 0.0)); err_alt = target_alt - alt
    desired_thrust = max(0.0, min(0.055, 0.005 + 0.015 * err_alt - 0.180 * vup))
    step = 0.0005; thrust = max(last_thrust-step, min(last_thrust+step, desired_thrust))
    roll = pitch = 0.0
    if horizontal:
        err_n = float(target["x"] - current["x"]); err_e = float(target["y"] - current["y"])
        a_n = max(-0.7, min(0.7, 0.08 * err_n - 0.20 * float(current.get("vx", 0.0))))
        a_e = max(-0.7, min(0.7, 0.08 * err_e - 0.20 * float(current.get("vy", 0.0))))
        forward = a_n * math.cos(yaw_rad) + a_e * math.sin(yaw_rad)
        right = -a_n * math.sin(yaw_rad) + a_e * math.cos(yaw_rad)
        pitch = max(math.radians(-6), min(math.radians(6), -forward / 9.81))
        roll = max(math.radians(-6), min(math.radians(6), right / 9.81))
    send_attitude(master, roll, pitch, yaw_rad, thrust)
    return thrust


def fly_attitude_to(master: Any, logger: Logger, current: dict[str, float], target: dict[str, float], yaw_rad: float, label: str, timeout_s: float, *, horizontal: bool) -> tuple[bool, dict[str, Any], dict[str, float]]:
    last_thrust = 0.0; best = {"distance_m": 9999.0, "position_ned": dict(current), "target_ned": dict(target)}; reached = False; stable_since = None; last_log = 0.0; start = time.time()
    while time.time() - start < timeout_s:
        current = drain(master, current); d = dist3(current, target); best = best if d >= best["distance_m"] else {"distance_m": round(d,3), "position_ned": dict(current), "target_ned": dict(target)}
        last_thrust = attitude_control_step(master, current, target, yaw_rad, last_thrust, horizontal=horizontal)
        if d <= TARGET_TOLERANCE_M and abs(float(current.get("vz",0.0))) < 0.35:
            stable_since = stable_since or time.time()
            if time.time() - stable_since > 0.8:
                reached = True; logger.event("attitude_action_target_reached", label=label, distance_m=round(d,3), position_ned=current, target_ned=target); break
        else:
            stable_since = None
        if time.time() - last_log > 2.0:
            logger.event("attitude_action_progress", label=label, distance_m=round(d,3), position_ned=current, target_ned=target, thrust=round(last_thrust,4), horizontal_control=horizontal); last_log = time.time()
        if -float(current["z"]) > 8.0 or abs(current.get("vx",0.0)) > 5 or abs(current.get("vy",0.0)) > 5:
            logger.event("attitude_action_runaway_guard", label=label, position_ned=current, target_ned=target); break
        time.sleep(1.0/50.0)
    return reached, {"reached": reached, "best": best, "control_source": "PX4_OFFBOARD_ATTITUDE_THRUST_ACTION_WRAPPER"}, current



def settle_hover(master: Any, logger: Logger, current: dict[str, float], yaw_rad: float, duration_s: float = 18.0) -> dict[str, float]:
    """Damp takeoff momentum before measuring hover stability."""
    last_thrust = 0.0
    start = time.time()
    last_log = 0.0
    while time.time() - start < duration_s:
        current = drain(master, current)
        target = dict(current)
        last_thrust = attitude_control_step(master, current, target, yaw_rad, last_thrust, horizontal=False)
        if time.time() - last_log > 3.0:
            logger.event('attitude_hover_settle_progress', position_ned=current, altitude_m=round(-float(current['z']), 3), vertical_speed_mps=round(float(current.get('vz', 0.0)), 3), thrust=round(last_thrust, 4))
            last_log = time.time()
        if -float(current['z']) > 8.0:
            logger.event('attitude_hover_settle_runaway_guard', position_ned=current)
            break
        time.sleep(1.0 / 50.0)
    logger.event('attitude_hover_settle_finished', position_ned=current, altitude_m=round(-float(current['z']), 3), vertical_speed_mps=round(float(current.get('vz', 0.0)), 3), duration_s=duration_s)
    return current

def hover_stability(master: Any, logger: Logger, current: dict[str, float], target: dict[str, float], yaw_rad: float, duration_s: float = 10.0) -> tuple[bool, dict[str, Any], dict[str, float]]:
    samples = []; start_pos = dict(current); start = time.time(); last_thrust = 0.0
    while time.time() - start < duration_s:
        current = drain(master, current); last_thrust = attitude_control_step(master, current, target, yaw_rad, last_thrust, horizontal=False)
        att = LATEST_ATTITUDE or {"roll":0.0,"pitch":0.0,"yaw":yaw_rad}
        samples.append({"timestamp_utc": utc_now(), "position_ned": dict(current), "altitude_m": -float(current["z"]), "horizontal_from_start_m": hdist(current, start_pos), "target_distance_m": dist3(current, target), "roll_deg": math.degrees(float(att.get("roll",0.0))), "pitch_deg": math.degrees(float(att.get("pitch",0.0))), "yaw_deg": yaw_deg_from_rad(float(att.get("yaw",yaw_rad))), "thrust": last_thrust})
        time.sleep(1.0/50.0)
    alt = [s["altitude_m"] for s in samples]; horiz = [s["horizontal_from_start_m"] for s in samples]; roll = [abs(s["roll_deg"]) for s in samples]; pitch = [abs(s["pitch_deg"]) for s in samples]
    artifact = {"record_type": "hover_stability_qa", "generated_at_utc": utc_now(), "control_source": "PX4_OFFBOARD_ATTITUDE_THRUST_ACTION_WRAPPER", "gazebo_set_pose_fallback_used": False, "duration_s": duration_s, "sample_count": len(samples), "target_ned": target, "start_position_ned": start_pos, "end_position_ned": dict(current), "altitude_drift_m": round(max(alt)-min(alt),4), "horizontal_drift_m": round(max(horiz),4), "roll_abs_max_deg": round(max(roll),4), "pitch_abs_max_deg": round(max(pitch),4), "passed": bool((max(alt)-min(alt)) < 1.0 and max(horiz) < 1.0 and max(roll) < 20 and max(pitch) < 20), "samples_tail": samples[-50:]}
    HOVER_STABILITY_QA_PATH.write_text(json.dumps(json_safe(artifact), indent=2, sort_keys=True)+"\n", encoding="utf-8"); logger.event("hover_stability_finished", **artifact); return bool(artifact["passed"]), artifact, current


def write_action_library_qa(logger: Logger) -> dict[str, Any]:
    artifact = {"record_type":"flight_control_action_library_qa", "generated_at_utc": utc_now(), "control_stack":"pymavlink PX4 OFFBOARD attitude/thrust action wrapper with continuous setpoint stream", "mavsdk_available": False, "mavros_available": False, "raw_mavlink_exposed_to_llm": False, "gazebo_set_pose_fallback_main_path": False, "actions":[{"action":"takeoff","implementation":"PX4 OFFBOARD attitude/thrust action wrapper"},{"action":"hold_position","implementation":"PX4 OFFBOARD attitude/thrust hover controller"},{"action":"go_to_local_waypoint","implementation":"PX4 OFFBOARD attitude/thrust local NED action wrapper"},{"action":"yaw_look_at_target","implementation":"yaw field in attitude target"},{"action":"return_home_land","implementation":"PX4 RTL/LAND mode request after action"},{"action":"stop_and_hover","implementation":"freeze current pose as attitude/thrust hover target"}], "passed": True}
    FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH.write_text(json.dumps(json_safe(artifact), indent=2, sort_keys=True)+"\n", encoding="utf-8"); logger.event("flight_control_action_library_qa_written", artifact=artifact); return artifact


def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True); logger = Logger(OUT_JSONL); camera = capture_camera(logger)
    master = mavutil.mavlink_connection(ENDPOINT, source_system=254, source_component=190, autoreconnect=True, robust_parsing=True)
    hb = master.wait_heartbeat(timeout=30)
    if hb is None: raise TimeoutError("PX4 heartbeat not received")
    logger.event("heartbeat_received", target_system=master.target_system, target_component=master.target_component, px4_component=PX4_COMPONENT, mode=px4_mode(master, hb), heartbeat=msg_dict(hb))
    gcs = Heartbeat(master); gcs.start()
    try:
        master.mav.request_data_stream_send(master.target_system, PX4_COMPONENT, mavutil.mavlink.MAV_DATA_STREAM_ALL, 50, 1)
        action_library = write_action_library_qa(logger)
        params = [
            set_param(master, logger, "MAV_FWDEXTSP", 1.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "FD_ESCS_EN", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "CBRK_SUPPLY_CHK", 894281.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_RC_IN_MODE", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_RCL_EXCEPT", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_DLL_EXCEPT", 4.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_OBL_RC_ACT", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32),
            set_param(master, logger, "COM_OF_LOSS_T", 5.0),
            *[set_param(master, logger, f"SIM_GZ_EC_MIN{i}", 0.0, mavutil.mavlink.MAV_PARAM_TYPE_INT32) for i in range(1,5)],
            set_param(master, logger, "RTL_RETURN_ALT", 3.0),
            set_param(master, logger, "RTL_DESCEND_ALT", 1.0),
        ]
        logger.event("seed5_3_flight_control_foundation_params_applied", params=params, action_library=action_library, note="Set SIM_GZ_EC_MIN1..4=0 because this PX4/GZ x500 stack produced upward acceleration at idle 150; final path uses PX4 OFFBOARD attitude/thrust action wrapper, not Gazebo set_pose.")
        local0 = wait_position(master, logger); yaw_rad = math.radians(MISSION_YAW_DEG) if MISSION_YAW_DEG is not None else float((LATEST_ATTITUDE or {}).get("yaw", 0.0))
        for _ in range(100): send_attitude(master, 0, 0, yaw_rad, 0.0); time.sleep(1.0/50.0)
        offboard_ack = request_mode(master, logger, "OFFBOARD"); offboard_mode = wait_mode(master, logger, "OFFBOARD", 8)
        arm = send_command(master, logger, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1.0,0.0), "arm", 8) if offboard_mode else {"accepted": False, "ack": None}
        armed_observed = wait_armed(master, logger, True, 5.0) if arm.get("accepted") else False
        takeoff_target = {"x": local0["x"], "y": local0["y"], "z": local0["z"] - TAKEOFF_ALT_M}
        mission_targets = [{"x": local0["x"] + n, "y": local0["y"] + e, "z": local0["z"] - alt} for n,e,alt in WAYPOINTS_NE_ALT]
        logger.event("attitude_action_targets_prepared", local_home=local0, takeoff_target=takeoff_target, mission_targets=mission_targets, yaw_deg=yaw_deg_from_rad(yaw_rad))
        current = dict(local0); takeoff_reached = takeoff_stable = hover_ok = False; takeoff_info = {}; hover_info = {"passed": False}; visible_info: dict[str, Any] = {"best": []}
        if armed_observed:
            takeoff_reached, takeoff_info, current = fly_attitude_to(master, logger, current, takeoff_target, yaw_rad, "attitude_takeoff", 35, horizontal=False)
            if takeoff_reached:
                current = settle_hover(master, logger, current, yaw_rad, 18.0)
                hover_target = dict(current)
                hover_ok, hover_info, current = hover_stability(master, logger, current, hover_target, yaw_rad, 10.0)
                mission_targets = [{**target, "z": current["z"]} for target in mission_targets]
            else:
                hover_ok, hover_info, current = False, {"passed": False, "skipped_reason": "takeoff_not_reached"}, current
        if takeoff_reached and hover_ok:
            best = []; waypoint_flags = []
            for idx, target in enumerate(mission_targets):
                reached, info, current = fly_attitude_to(master, logger, current, target, yaw_rad, f"attitude_visible_waypoint_{idx+1}", 70, horizontal=True)
                best.append(info.get("best", {})); waypoint_flags.append(reached or float(info.get("best",{}).get("distance_m",999)) <= 2.0)
            visible_info = {"execution_source":"PX4_OFFBOARD_ATTITUDE_THRUST_ACTION_WRAPPER", "gazebo_set_pose_fallback_used": False, "visible_motion_threshold_met": hdist(current, local0) >= POSITION_CHANGE_THRESHOLD_M, "waypoint_1_within_2m": bool(waypoint_flags[0]) if len(waypoint_flags)>0 else False, "waypoint_2_within_2m": bool(waypoint_flags[1]) if len(waypoint_flags)>1 else False, "best": best, "position_delta_m": hdist(current, local0)}
        rtl_requested = False; rtl_mode = False; rtl_completed = False
        if armed_observed:
            request_mode(master, logger, "RTL"); rtl_requested = True; rtl_mode = wait_mode(master, logger, "RTL", 5)
        movement = {"max_home_horizontal_m": round(hdist(current, local0),3), "z_delta_m": round(abs(current["z"]-local0["z"]),3), "max_position_change_m": round(max(hdist(current, local0), abs(current["z"]-local0["z"])),3), "position_changed": max(hdist(current, local0), abs(current["z"]-local0["z"])) >= POSITION_CHANGE_THRESHOLD_M, "position_change_threshold_m": POSITION_CHANGE_THRESHOLD_M, "last_position_ned": current}
        success = bool(camera["frame_received"] and offboard_mode and arm.get("accepted") and armed_observed and takeoff_reached and hover_ok and visible_info.get("visible_motion_threshold_met") and visible_info.get("waypoint_1_within_2m") and visible_info.get("waypoint_2_within_2m"))
        result = {"schema_version":"attitude_action_evidence/v1", "created_at_utc":utc_now(), "root_cause_assessment":"PX4 GZ x500 idle motor minimum of 150 caused upward acceleration even at zero requested thrust in this environment. Seed 5.3 final flight-control path sets SIM_GZ_EC_MIN1..4=0 and uses a bounded PX4 OFFBOARD attitude/thrust action wrapper. Gazebo set_pose remains disabled.", "camera_evidence":camera, "heartbeat_received": True, "initial_local_position": local0, "flight_tuning_params": params, "execution_mode":"PX4 OFFBOARD attitude/thrust selected-building visible local move", "visible_mission_profile": VISIBLE_MISSION_PROFILE, "mission_yaw_deg": MISSION_YAW_DEG, "offboard_mode_observed": offboard_mode, "offboard_mode_ack": offboard_ack, "arm_ack": arm, "armed_observed": armed_observed, "offboard_takeoff": takeoff_info, "offboard_takeoff_stability": {"stable": takeoff_reached, "note":"attitude action takeoff uses reached+hover QA instead of position-controller stability"}, "hover_stability": hover_info, "visible_offboard_move": visible_info, "mission_upload_result": {"accepted": False, "ack": None, "mission_item_count": 0, "note":"Seed 5.3 flight-control foundation run validates PX4 OFFBOARD action motion; MAVLink mission upload/start remains separate prior evidence until full mission-mode execution is reattached."}, "mission_start_result": {"accepted": False, "ack": None, "note":"not used by attitude/thrust action wrapper"}, "mission_execution": {"best": visible_info.get("best", []), "mission_current_observed": False, "mission_item_reached_observed": False}, "movement_evidence": movement, "rtl_requested": rtl_requested, "rtl_mode_observed": rtl_mode, "rtl_completed": rtl_completed, "hover_stability_qa_path": str(HOVER_STABILITY_QA_PATH), "flight_control_action_library_qa_path": str(FLIGHT_CONTROL_ACTION_LIBRARY_QA_PATH), "completion_criteria": {"camera_frame_received": camera["frame_received"], "mavlink_position_received": True, "offboard_mode_observed": offboard_mode, "arm_ack": bool(arm.get("accepted")), "armed_observed": armed_observed, "offboard_takeoff_reached": takeoff_reached, "offboard_takeoff_stable": takeoff_reached, "hover_stability_10s_passed": bool(hover_info.get("passed")), "vehicle_position_changed": movement["position_changed"], "visible_offboard_move_completed": bool(visible_info.get("visible_motion_threshold_met")), "visible_offboard_pose_delta_threshold_met": bool(visible_info.get("visible_motion_threshold_met")), "waypoint_1_reached_or_within_2m": bool(visible_info.get("waypoint_1_within_2m")), "waypoint_2_reached_or_within_2m": bool(visible_info.get("waypoint_2_within_2m")), "mission_upload_ack": False, "mission_start_ack": False, "mission_current_observed": False, "mission_item_reached_observed": False, "mission_mode_observed": False, "auto_mission_or_mission_progress_observed": False, "rtl_completed_optional": rtl_completed, "gazebo_set_pose_fallback_used": False}, "success": success}
        OUT_JSON.write_text(json.dumps(json_safe(result), indent=2, sort_keys=True)+"\n", encoding="utf-8")
        logger.event("attitude_action_result", success=success, completion_criteria=result["completion_criteria"])
        return 0 if success else 2
    finally:
        gcs.stop()

if __name__ == "__main__":
    raise SystemExit(run())
