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
OUT_JSON = OUT_DIR / "minimal_2wp_mission_evidence.json"
OUT_JSONL = OUT_DIR / "minimal_2wp_mission_events.jsonl"
CAMERA_JSON = OUT_DIR / "gazebo_camera_frame_evidence.json"
EARTH_RADIUS_M = 6378137.0
TARGET_TOLERANCE_M = 2.0
RTL_HOME_TOLERANCE_M = 2.5
RTL_Z_TOLERANCE_M = 1.5
MISSION_ALT_M = 2.0
WAYPOINT_ACCEPTANCE_RADIUS_M = 0.8
WAYPOINTS_NE_ALT = ((1.5, 0.0, MISSION_ALT_M), (1.5, 1.5, MISSION_ALT_M))
CAMERA_TOPIC = "/world/default/model/x500_mono_cam_seed5_0/link/camera_link/sensor/imager/image"
INT_PARAMS = {
    "SIM_GZ_EC_MIN1", "SIM_GZ_EC_MIN2", "SIM_GZ_EC_MIN3", "SIM_GZ_EC_MIN4",
    "SIM_GZ_EC_MAX1", "SIM_GZ_EC_MAX2", "SIM_GZ_EC_MAX3", "SIM_GZ_EC_MAX4",
    "CBRK_SUPPLY_CHK", "FD_ESCS_EN", "COM_RC_IN_MODE", "COM_RCL_EXCEPT",
    "COM_DLL_EXCEPT", "COM_OBL_RC_ACT",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_safe(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def msg_dict(msg: Any) -> dict[str, Any]:
    data = msg.to_dict()
    data["mavpackettype"] = msg.get_type()
    return json_safe(data)


class Logger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.write_text("", encoding="utf-8")
        self.events: list[dict[str, Any]] = []

    def event(self, name: str, **fields: Any) -> dict[str, Any]:
        row = json_safe({"time_utc": utc_now(), "event": name, **fields})
        self.events.append(row)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        print(json.dumps(row, sort_keys=True, allow_nan=False), flush=True)
        return row


class GcsHeartbeat:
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


def meters_to_latlon(home_lat_deg: float, home_lon_deg: float, north_m: float, east_m: float) -> tuple[int, int]:
    lat = home_lat_deg + (north_m / EARTH_RADIUS_M) * (180.0 / math.pi)
    lon = home_lon_deg + (east_m / (EARTH_RADIUS_M * math.cos(math.radians(home_lat_deg)))) * (180.0 / math.pi)
    return int(round(lat * 1e7)), int(round(lon * 1e7))


def local_target(local0: dict[str, float], wp: tuple[float, float, float]) -> tuple[float, float, float]:
    north, east, alt = wp
    return (local0["x"] + north, local0["y"] + east, local0["z"] - alt)


def dist3(pos: dict[str, float], target: tuple[float, float, float]) -> float:
    return math.sqrt((pos["x"] - target[0]) ** 2 + (pos["y"] - target[1]) ** 2 + (pos["z"] - target[2]) ** 2)


def hdist(pos: dict[str, float], target: dict[str, float]) -> float:
    return math.hypot(pos["x"] - target["x"], pos["y"] - target["y"])


def mode(master: Any, hb: Any | None = None) -> str | None:
    msg = hb or master.messages.get("HEARTBEAT")
    if msg is None:
        return None
    try:
        return mavutil.mode_string_v10(msg)
    except Exception:
        return None


def wait_msg(master: Any, types: list[str], timeout_s: float) -> Any | None:
    end = time.time() + timeout_s
    while time.time() < end:
        msg = master.recv_match(type=types, blocking=True, timeout=0.5)
        if msg is not None:
            return msg
    return None


def set_param(master: Any, logger: Logger, name: str, value: float, timeout_s: float = 5.0) -> dict[str, Any]:
    param_type = mavutil.mavlink.MAV_PARAM_TYPE_INT32 if name in INT_PARAMS else mavutil.mavlink.MAV_PARAM_TYPE_REAL32
    param_value = float(int(value)) if param_type == mavutil.mavlink.MAV_PARAM_TYPE_INT32 else float(value)
    master.mav.param_set_send(
        master.target_system,
        master.target_component,
        name.encode("ascii"),
        param_value,
        param_type,
    )
    end = time.time() + timeout_s
    while time.time() < end:
        msg = master.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
        if msg is None:
            continue
        data = msg_dict(msg)
        param_id = data.get("param_id", "")
        if isinstance(param_id, bytes):
            param_id = param_id.decode("ascii", errors="ignore")
        param_id = str(param_id).rstrip("\x00")
        if param_id == name:
            logger.event("param_set_ack", param_name=name, requested_value=value, ack=data)
            return {"name": name, "requested_value": value, "ack": data, "accepted": True}
    logger.event("param_set_timeout", param_name=name, requested_value=value)
    return {"name": name, "requested_value": value, "ack": None, "accepted": False}


def apply_flight_tuning(master: Any, logger: Logger) -> list[dict[str, Any]]:
    params = [
        ("MPC_THR_HOVER", 0.60),
        ("MPC_TKO_SPEED", 0.25),
        ("MPC_Z_V_AUTO_UP", 0.35),
        ("MPC_Z_VEL_MAX_UP", 0.5),
        ("MPC_Z_V_AUTO_DN", 0.35),
        ("MPC_Z_VEL_MAX_DN", 0.5),
        ("SIM_GZ_EC_MIN1", 150.0),
        ("SIM_GZ_EC_MIN2", 150.0),
        ("SIM_GZ_EC_MIN3", 150.0),
        ("SIM_GZ_EC_MIN4", 150.0),
        ("SIM_GZ_EC_MAX1", 1000.0),
        ("SIM_GZ_EC_MAX2", 1000.0),
        ("SIM_GZ_EC_MAX3", 1000.0),
        ("SIM_GZ_EC_MAX4", 1000.0),
        ("CBRK_SUPPLY_CHK", 894281.0),
        ("FD_ESCS_EN", 0.0),
        ("COM_RC_IN_MODE", 4.0),
        ("COM_RCL_EXCEPT", 4.0),
        ("COM_DLL_EXCEPT", 4.0),
        ("COM_OBL_RC_ACT", 0.0),
        ("COM_OF_LOSS_T", 5.0),
        ("RTL_RETURN_ALT", 2.0),
        ("RTL_DESCEND_ALT", 1.0),
    ]
    results = [set_param(master, logger, name, value) for name, value in params]
    logger.event("flight_tuning_params_applied", params=results)
    return results


def wait_position(master: Any, logger: Logger, timeout_s: float = 30.0) -> tuple[dict[str, float], dict[str, int]]:
    local = None
    glob = None
    end = time.time() + timeout_s
    while time.time() < end and (local is None or glob is None):
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "GLOBAL_POSITION_INT"], blocking=True, timeout=0.5)
        if msg is None:
            continue
        d = msg_dict(msg)
        if msg.get_type() == "LOCAL_POSITION_NED":
            local = {"x": float(d["x"]), "y": float(d["y"]), "z": float(d["z"])}
        elif msg.get_type() == "GLOBAL_POSITION_INT":
            glob = {"lat": int(d["lat"]), "lon": int(d["lon"]), "relative_alt": int(d.get("relative_alt", 0))}
    if local is None or glob is None:
        raise TimeoutError("position stream not ready")
    logger.event("position_stream_ready", local_position=local, global_position=glob)
    return local, glob


def send_command(master: Any, logger: Logger, command: int, params: tuple[float, ...], label: str, timeout_s: float = 10.0) -> dict[str, Any]:
    values = list(params) + [0.0] * (7 - len(params))
    master.mav.command_long_send(master.target_system, master.target_component, command, 0, *values[:7])
    logger.event("command_long_sent", label=label, command=command, params=values[:7])
    end = time.time() + timeout_s
    while time.time() < end:
        ack = master.recv_match(type="COMMAND_ACK", blocking=True, timeout=0.5)
        if ack is None:
            continue
        data = msg_dict(ack)
        if int(data.get("command", -1)) == command:
            accepted = int(data.get("result", -1)) in (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
            logger.event("command_ack", label=label, ack=data, accepted=accepted)
            return {"ack": data, "accepted": accepted}
    logger.event("command_ack_timeout", label=label, command=command)
    return {"ack": None, "accepted": False}


def wait_mode(master: Any, logger: Logger, expected: str, timeout_s: float = 15.0) -> bool:
    seen = []
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None:
            continue
        m = mode(master, hb)
        seen.append(m)
        if m == expected:
            logger.event("mode_observed", expected=expected, mode=m)
            return True
    logger.event("mode_wait_timeout", expected=expected, observed_tail=seen[-10:])
    return False


def heartbeat_armed(hb: Any) -> bool:
    data = msg_dict(hb)
    return bool(int(data.get("base_mode", 0)) & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)


def wait_armed(master: Any, logger: Logger, timeout_s: float = 15.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is not None and heartbeat_armed(hb):
            logger.event("vehicle_armed", mode=mode(master, hb), heartbeat=msg_dict(hb))
            return True
    logger.event("vehicle_armed_timeout")
    return False


def upload_mission(master: Any, logger: Logger, home_lat: float, home_lon: float) -> dict[str, Any]:
    items = []
    home_lat_i, home_lon_i = meters_to_latlon(home_lat, home_lon, 0.0, 0.0)
    items.append({"seq": 0, "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, "command": mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, "current": 1, "autocontinue": 1, "param1": 0.0, "param2": 1.0, "param3": 0.0, "param4": 0.0, "x": home_lat_i, "y": home_lon_i, "z": MISSION_ALT_M})
    for idx, (n, e, alt) in enumerate(WAYPOINTS_NE_ALT, start=1):
        lat_i, lon_i = meters_to_latlon(home_lat, home_lon, n, e)
        items.append({"seq": idx, "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT, "current": 0, "autocontinue": 1, "param1": 0.0, "param2": WAYPOINT_ACCEPTANCE_RADIUS_M, "param3": 0.0, "param4": 0.0, "x": lat_i, "y": lon_i, "z": alt})
    logger.event("mission_prepared", mission_item_count=len(items), mission_items=items, waypoints_ne_alt_m=WAYPOINTS_NE_ALT)
    master.mav.mission_clear_all_send(master.target_system, master.target_component)
    clear_ack = wait_msg(master, ["MISSION_ACK"], 3)
    logger.event("mission_clear_all", ack=msg_dict(clear_ack) if clear_ack else None)
    master.mav.mission_count_send(master.target_system, master.target_component, len(items))
    requested: set[int] = set()
    upload_ack = None
    end = time.time() + 45
    while time.time() < end and (upload_ack is None or len(requested) < len(items)):
        msg = master.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], blocking=True, timeout=2)
        if msg is None:
            logger.event("mission_upload_wait", requested_sequences=sorted(requested))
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
        logger.event("mission_request", request=data)
        if typ == "MISSION_REQUEST_INT":
            master.mav.mission_item_int_send(master.target_system, master.target_component, item["seq"], item["frame"], item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"], item["y"], item["z"])
        else:
            master.mav.mission_item_send(master.target_system, master.target_component, item["seq"], mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT, item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"] / 1e7, item["y"] / 1e7, item["z"])
        requested.add(seq)
        logger.event("mission_item_sent", seq=seq, command=item["command"])
    if upload_ack is None:
        ack = wait_msg(master, ["MISSION_ACK"], 10)
        upload_ack = msg_dict(ack) if ack else None
    accepted = bool(upload_ack and int(upload_ack.get("type", -1)) == mavutil.mavlink.MAV_MISSION_ACCEPTED)
    logger.event("mission_upload_ack", accepted=accepted, ack=upload_ack, requested_sequences=sorted(requested))
    return {"accepted": accepted, "ack": upload_ack, "requested_sequences": sorted(requested), "mission_item_count": len(items)}


def capture_camera_evidence(logger: Logger) -> dict[str, Any]:
    raw_path = OUT_DIR / "gazebo_camera_frame_sample.json"
    err_path = OUT_DIR / "gazebo_camera_frame_sample.err"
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


def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    logger = Logger(OUT_JSONL)
    camera = capture_camera_evidence(logger)
    logger.event("connect_start", endpoint=ENDPOINT)
    master = mavutil.mavlink_connection(ENDPOINT, source_system=254, source_component=190, autoreconnect=True, robust_parsing=True)
    hb = master.wait_heartbeat(timeout=30)
    if hb is None:
        raise TimeoutError("No PX4 heartbeat")
    logger.event("heartbeat_received", target_system=master.target_system, target_component=master.target_component, mode=mode(master, hb), heartbeat=msg_dict(hb))
    gcs = GcsHeartbeat(master)
    gcs.start()
    results: dict[str, Any] = {}
    try:
        master.mav.request_data_stream_send(master.target_system, master.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 30, 1)
        tuning = apply_flight_tuning(master, logger)
        local0, global0 = wait_position(master, logger)
        home_lat = global0["lat"] / 1e7
        home_lon = global0["lon"] / 1e7
        targets = [local_target(local0, wp) for wp in WAYPOINTS_NE_ALT]
        logger.event("home_reference", home_lat_deg=home_lat, home_lon_deg=home_lon, local_home=local0, local_targets=[list(t) for t in targets])
        upload = upload_mission(master, logger, home_lat, home_lon)
        master.mav.mission_set_current_send(master.target_system, master.target_component, 0)
        logger.event("mission_set_current", seq=0)
        master.set_mode("MISSION")
        mode_ok = wait_mode(master, logger, "MISSION", 15)
        arm_ack = send_command(master, logger, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1.0,), "arm", 10)
        armed = wait_armed(master, logger, 15)
        start_ack = send_command(master, logger, mavutil.mavlink.MAV_CMD_MISSION_START, (0.0, 0.0), "mission_start", 10)
        reached_seqs: set[int] = set()
        target_arrivals: dict[int, Any] = {}
        best_dist = {1: 9999.0, 2: 9999.0}
        best_pos: dict[int, Any] = {}
        max_home_h = 0.0
        max_z_delta = 0.0
        last_pos = None
        rtl_requested = False
        rtl_mode_observed = False
        rtl_completed = False
        runaway_detected = False
        current_mission_seq = 0
        landed_tail: list[int] = []
        last_mission_current_seq: int | None = None
        last_mission_current_log_time = 0.0
        deadline = time.time() + 150
        while time.time() < deadline:
            msg = master.recv_match(type=["LOCAL_POSITION_NED", "MISSION_ITEM_REACHED", "MISSION_CURRENT", "HEARTBEAT", "EXTENDED_SYS_STATE", "STATUSTEXT"], blocking=True, timeout=0.5)
            if msg is None:
                continue
            data = msg_dict(msg)
            typ = msg.get_type()
            if typ == "LOCAL_POSITION_NED":
                pos = {"x": float(data["x"]), "y": float(data["y"]), "z": float(data["z"])}
                last_pos = pos
                max_home_h = max(max_home_h, hdist(pos, local0))
                max_z_delta = max(max_z_delta, abs(pos["z"] - local0["z"]))
                for idx, target in enumerate(targets, start=1):
                    d = dist3(pos, target)
                    if d < best_dist[idx]:
                        best_dist[idx] = d
                        best_pos[idx] = dict(pos)
                    if current_mission_seq >= idx and d <= TARGET_TOLERANCE_M and idx not in target_arrivals:
                        target_arrivals[idx] = {"distance_m": round(d, 3), "position_ned": dict(pos), "target_local_ned": list(target), "mission_current_seq": current_mission_seq}
                        logger.event("target_waypoint_within_2m", waypoint_index=idx, **target_arrivals[idx])
                if max_z_delta > 30.0 and not rtl_requested:
                    runaway_detected = True
                    master.set_mode("RTL")
                    rtl_requested = True
                    logger.event("rtl_mode_requested_after_runaway_guard", max_z_delta_m=round(max_z_delta, 3), position_ned=pos)
                if (2 in target_arrivals or 2 in reached_seqs) and not rtl_requested:
                    master.set_mode("RTL")
                    rtl_requested = True
                    logger.event("rtl_mode_requested_after_target", reached_sequences=sorted(reached_seqs), arrivals=sorted(target_arrivals))
            elif typ == "MISSION_ITEM_REACHED":
                seq = int(data.get("seq", -1))
                reached_seqs.add(seq)
                logger.event("mission_item_reached", seq=seq, message=data)
                if seq >= 2 and not rtl_requested:
                    master.set_mode("RTL")
                    rtl_requested = True
                    logger.event("rtl_mode_requested_after_mission_item", seq=seq)
            elif typ == "MISSION_CURRENT":
                seq = int(data.get("seq", -1))
                current_mission_seq = max(current_mission_seq, seq)
                now = time.time()
                if seq != last_mission_current_seq or now - last_mission_current_log_time >= 5.0:
                    last_mission_current_seq = seq
                    last_mission_current_log_time = now
                    logger.event("mission_current", seq=seq, message=data)
            elif typ == "HEARTBEAT":
                m = mode(master, msg)
                if m == "RTL" and not rtl_mode_observed:
                    rtl_mode_observed = True
                    logger.event("rtl_mode_observed", mode=m)
            elif typ == "EXTENDED_SYS_STATE":
                landed = int(data.get("landed_state", -1))
                landed_tail.append(landed)
                landed_tail = landed_tail[-20:]
                if rtl_mode_observed and landed == mavutil.mavlink.MAV_LANDED_STATE_ON_GROUND and last_pos:
                    home_h = hdist(last_pos, local0)
                    z_err = abs(last_pos["z"] - local0["z"])
                    if home_h <= RTL_HOME_TOLERANCE_M and z_err <= RTL_Z_TOLERANCE_M:
                        rtl_completed = True
                        logger.event("rtl_landed_at_home", position_ned=last_pos, home_horizontal_distance_m=round(home_h, 3), z_error_m=round(z_err, 3))
                        break
            elif typ == "STATUSTEXT":
                txt = str(data.get("text", ""))
                if txt:
                    logger.event("statustext", severity=data.get("severity"), text=txt)
        movement = {"max_home_horizontal_m": round(max_home_h, 3), "max_z_delta_m": round(max_z_delta, 3), "position_changed": max(max_home_h, max_z_delta) >= 0.5}
        execution = {
            "mode_observed_mission": mode_ok,
            "arm_ack": arm_ack,
            "armed": armed,
            "mission_start_ack": start_ack,
            "movement": movement,
            "mission_item_reached_sequences": sorted(reached_seqs),
            "target_arrivals": {str(k): v for k, v in target_arrivals.items()},
            "best_target_distances_m": {str(k): round(v, 3) for k, v in best_dist.items()},
            "best_target_positions_ned": {str(k): v for k, v in best_pos.items()},
            "rtl_requested": rtl_requested,
            "rtl_mode_observed": rtl_mode_observed,
            "rtl_completed": rtl_completed,
            "runaway_detected": runaway_detected,
            "landed_state_tail": landed_tail,
            "last_position_ned": last_pos,
        }
        success = bool(camera["frame_received"] and upload["accepted"] and arm_ack["accepted"] and armed and start_ack["accepted"] and movement["position_changed"] and (reached_seqs.intersection({1, 2}) or target_arrivals) and not runaway_detected)
        results = {
            "schema_version": "minimal_2wp_mission_evidence/v1",
            "created_at_utc": utc_now(),
            "launch_combo": "official default world + dynamic gz_x500_mono_cam + GZ_SIM_SERVER_CONFIG_PATH sensor plugins",
            "endpoint": ENDPOINT,
            "camera_evidence": camera,
            "heartbeat_received": True,
            "initial_local_position": local0,
            "initial_global_position": global0,
            "flight_tuning_params": tuning,
            "mission_upload_result": upload,
            "execution_result": execution,
            "success": success,
            "completion_criteria": {
                "camera_frame_received": camera["frame_received"],
                "mavlink_position_received": True,
                "arm_ack": arm_ack["accepted"],
                "mission_upload_ack": upload["accepted"],
                "mission_start_ack": start_ack["accepted"],
                "vehicle_position_changed": movement["position_changed"],
                "waypoint_reached_or_target_within_2m": bool(reached_seqs.intersection({1, 2}) or target_arrivals),
                "runaway_not_detected": not runaway_detected,
                "rtl_completed_optional": rtl_completed,
            },
            "event_log_path": str(OUT_JSONL),
        }
    finally:
        gcs.stop()
    OUT_JSON.write_text(json.dumps(results, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"success": results.get("success"), "completion_criteria": results.get("completion_criteria")}, indent=2, sort_keys=True))
    return 0 if results.get("success") else 2


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        failure = {"schema_version": "minimal_2wp_mission_evidence/v1", "created_at_utc": utc_now(), "success": False, "error": repr(exc), "event_log_path": str(OUT_JSONL)}
        OUT_JSON.write_text(json.dumps(failure, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(failure, indent=2, sort_keys=True), flush=True)
        raise
