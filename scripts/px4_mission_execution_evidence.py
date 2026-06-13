#!/usr/bin/env python3
"""Execute five SAR scripted PX4 SITL tasks and persist mission/RTL evidence."""
from __future__ import annotations

import json
import math
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymavlink import mavutil

ENDPOINT = "udpin:0.0.0.0:14540"
OUT_DIR = Path("artifacts/px4_execution")
OUT_JSON = OUT_DIR / "mission_execution_evidence.json"
OUT_LOG = OUT_DIR / "mission_execution_events.jsonl"
EARTH_RADIUS_M = 6378137.0
TARGET_TOLERANCE_M = 2.0
RTL_HORIZONTAL_TOLERANCE_M = 2.0
RTL_ALTITUDE_TOLERANCE_M = 1.2
MISSION_ALT_M = 8.0


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    command_text: str
    task_type: str
    selected_entity_id: str | None
    waypoints_ne_m: tuple[tuple[float, float, float], ...]
    require_target_arrival: bool = True


TASKS: tuple[TaskSpec, ...] = (
    TaskSpec("task_01_inspect_market_row", "Check behind that building", "inspect_side", "bldg_market_row", ((6.0, 0.0, MISSION_ALT_M),)),
    TaskSpec("task_02_inspect_apartment_east", "Check behind that building", "inspect_side", "bldg_apartment_east", ((0.0, 6.0, MISSION_ALT_M),)),
    TaskSpec("task_03_inspect_school_wing", "Check behind that building", "inspect_side", "bldg_school_wing", ((-6.0, 0.0, MISSION_ALT_M),)),
    TaskSpec("task_04_show_surroundings_apartment_east", "Show surroundings from above that building", "show_surroundings", "bldg_apartment_east", ((5.0, 5.0, 9.0), (5.0, -5.0, 9.0), (-5.0, -5.0, 9.0), (-5.0, 5.0, 9.0))),
    TaskSpec("task_05_return_to_launch", "Return to launch", "return_to_launch", None, ((4.0, 0.0, 7.0),), False),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def serialise_message(msg: Any) -> dict[str, Any]:
    payload = msg.to_dict()
    payload["mavpackettype"] = msg.get_type()
    return payload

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



class EvidenceLogger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.events: list[dict[str, Any]] = []
        self.path.write_text("", encoding="utf-8")

    def event(self, name: str, **fields: Any) -> dict[str, Any]:
        row = json_safe({"time_utc": utc_now(), "event": name, **fields})
        self.events.append(row)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
        print(json.dumps(row, sort_keys=True, allow_nan=False), flush=True)
        return row


class HeartbeatThread:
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


def distance_3d_ned(position: dict[str, float], target: tuple[float, float, float]) -> float:
    north, east, alt = target
    return math.sqrt((position["x"] - north) ** 2 + (position["y"] - east) ** 2 + (position["z"] - (-alt)) ** 2)


def horizontal_distance_ned(position: dict[str, float], target_ne: tuple[float, float]) -> float:
    return math.hypot(position["x"] - target_ne[0], position["y"] - target_ne[1])


def current_mode(master: Any, heartbeat: Any | None = None) -> str | None:
    hb = heartbeat or master.messages.get("HEARTBEAT")
    if hb is None:
        return None
    try:
        return mavutil.mode_string_v10(hb)
    except Exception:
        return None


def wait_message(master: Any, types: list[str] | tuple[str, ...], timeout_s: float) -> Any | None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        msg = master.recv_match(type=list(types), blocking=True, timeout=0.5)
        if msg is not None:
            return msg
    return None


def wait_for_position(master: Any, logger: EvidenceLogger, timeout_s: float = 30.0) -> tuple[dict[str, float], dict[str, int]]:
    local = None
    global_pos = None
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "GLOBAL_POSITION_INT"], blocking=True, timeout=1)
        if msg is None:
            continue
        payload = serialise_message(msg)
        if msg.get_type() == "LOCAL_POSITION_NED":
            local = {"x": float(payload["x"]), "y": float(payload["y"]), "z": float(payload["z"])}
        elif msg.get_type() == "GLOBAL_POSITION_INT" and payload.get("lat") and payload.get("lon"):
            global_pos = {"lat": int(payload["lat"]), "lon": int(payload["lon"]), "relative_alt": int(payload.get("relative_alt", 0))}
        if local is not None and global_pos is not None:
            logger.event("initial_position_ready", local_position=local, global_position=global_pos)
            return local, global_pos
    raise TimeoutError("No valid LOCAL_POSITION_NED and GLOBAL_POSITION_INT received")


def send_command_long(master: Any, logger: EvidenceLogger, command: int, params: tuple[float, ...], label: str, timeout_s: float = 8.0) -> dict[str, Any]:
    padded = tuple(params) + (0.0,) * (7 - len(params))
    logger.event("command_long_send", label=label, command=command, params=list(padded))
    master.mav.command_long_send(master.target_system, master.target_component, command, 0, *padded[:7])
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        msg = master.recv_match(type=["COMMAND_ACK", "HEARTBEAT"], blocking=True, timeout=0.5)
        if msg is None or msg.get_type() != "COMMAND_ACK":
            continue
        ack = serialise_message(msg)
        if int(ack.get("command", -1)) == command:
            logger.event("command_ack", label=label, ack=ack)
            return ack
    logger.event("command_ack_timeout", label=label, command=command)
    return {"command": command, "result": None, "timeout": True}


def wait_mode(master: Any, logger: EvidenceLogger, expected: str, timeout_s: float = 10.0) -> bool:
    deadline = time.time() + timeout_s
    observed = []
    while time.time() < deadline:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is None:
            continue
        mode = current_mode(master, hb)
        if mode:
            observed.append(mode)
            if mode == expected:
                logger.event("mode_observed", expected=expected, mode=mode)
                return True
    logger.event("mode_wait_timeout", expected=expected, observed_tail=observed[-8:])
    return False


def arm_vehicle(master: Any, logger: EvidenceLogger) -> dict[str, Any]:
    ack = send_command_long(master, logger, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1.0,), "arm", timeout_s=10)
    deadline = time.time() + 15
    while time.time() < deadline:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
        if hb is not None and master.motors_armed():
            logger.event("vehicle_armed", mode=current_mode(master, hb), heartbeat=serialise_message(hb))
            return {"ack": ack, "armed": True}
    logger.event("vehicle_arm_wait_timeout", ack=ack)
    return {"ack": ack, "armed": False}


def disarm_if_needed(master: Any, logger: EvidenceLogger) -> None:
    if master.motors_armed():
        send_command_long(master, logger, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (0.0,), "disarm", timeout_s=8)


def upload_mission(master: Any, logger: EvidenceLogger, task: TaskSpec, home_lat_deg: float, home_lon_deg: float) -> dict[str, Any]:
    mission_items = []
    first_alt = task.waypoints_ne_m[0][2]
    home_lat_i, home_lon_i = meters_to_latlon(home_lat_deg, home_lon_deg, 0.0, 0.0)
    mission_items.append({"seq": 0, "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, "command": mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, "current": 1, "autocontinue": 1, "param1": 0.0, "param2": 1.0, "param3": 0.0, "param4": 0.0, "x": home_lat_i, "y": home_lon_i, "z": first_alt})
    for idx, (north, east, alt) in enumerate(task.waypoints_ne_m, start=1):
        lat_i, lon_i = meters_to_latlon(home_lat_deg, home_lon_deg, north, east)
        mission_items.append({"seq": idx, "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT, "current": 0, "autocontinue": 1, "param1": 0.0, "param2": 1.5, "param3": 0.0, "param4": 0.0, "x": lat_i, "y": lon_i, "z": alt})
    rtl_seq = None
    logger.event("mission_prepared", task_id=task.task_id, mission_item_count=len(mission_items), mission_items=mission_items, target_waypoints_ne_m=[list(wp) for wp in task.waypoints_ne_m], rtl_trigger="explicit_after_target_arrival")
    master.mav.mission_clear_all_send(master.target_system, master.target_component)
    logger.event("mission_clear_all_sent", task_id=task.task_id)
    clear_ack_msg = wait_message(master, ["MISSION_ACK"], 3)
    if clear_ack_msg is not None:
        logger.event("mission_clear_all_ack", task_id=task.task_id, ack=serialise_message(clear_ack_msg))
    time.sleep(0.3)
    master.mav.mission_count_send(master.target_system, master.target_component, len(mission_items))
    logger.event("mission_count_sent", task_id=task.task_id, count=len(mission_items))
    requested = set()
    upload_ack_msg = None
    deadline = time.time() + 45
    while time.time() < deadline and len(requested) < len(mission_items):
        msg = master.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], blocking=True, timeout=3)
        if msg is None:
            logger.event("mission_request_wait_timeout", task_id=task.task_id, requested_sequences=sorted(requested))
            continue
        payload = serialise_message(msg)
        if msg.get_type() == "MISSION_ACK":
            logger.event("mission_ack_during_upload", task_id=task.task_id, ack=payload, requested_sequences=sorted(requested))
            if len(requested) == len(mission_items):
                upload_ack_msg = msg
                break
            continue
        seq = int(payload["seq"])
        item = mission_items[seq]
        logger.event("mission_request_received", task_id=task.task_id, request=payload)
        if msg.get_type() == "MISSION_REQUEST_INT":
            master.mav.mission_item_int_send(master.target_system, master.target_component, item["seq"], item["frame"], item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"], item["y"], item["z"])
            logger.event("mission_item_int_sent", task_id=task.task_id, seq=seq, command=item["command"])
        else:
            master.mav.mission_item_send(master.target_system, master.target_component, item["seq"], mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT, item["command"], item["current"], item["autocontinue"], item["param1"], item["param2"], item["param3"], item["param4"], item["x"] / 1e7, item["y"] / 1e7, item["z"])
            logger.event("mission_item_sent", task_id=task.task_id, seq=seq, command=item["command"])
        requested.add(seq)
    ack_msg = upload_ack_msg or wait_message(master, ["MISSION_ACK"], 20)
    if ack_msg is None:
        raise TimeoutError(f"{task.task_id}: no mission upload ACK")
    ack = serialise_message(ack_msg)
    accepted = int(ack.get("type", -1)) == mavutil.mavlink.MAV_MISSION_ACCEPTED
    logger.event("mission_upload_ack", task_id=task.task_id, ack=ack, accepted=accepted, requested_sequences=sorted(requested))
    return {"accepted": accepted, "ack": ack, "requested_sequences": sorted(requested), "mission_items": mission_items, "rtl_seq": rtl_seq}


def start_mission(master: Any, logger: EvidenceLogger, task_id: str) -> dict[str, Any]:
    master.mav.mission_set_current_send(master.target_system, master.target_component, 0)
    logger.event("mission_set_current_sent", task_id=task_id, seq=0)
    master.set_mode("MISSION")
    logger.event("mode_set_requested", task_id=task_id, mode="MISSION")
    mode_ok = wait_mode(master, logger, "MISSION", timeout_s=12)
    arm = arm_vehicle(master, logger)
    start_ack = send_command_long(master, logger, mavutil.mavlink.MAV_CMD_MISSION_START, (0.0, 0.0), "mission_start", timeout_s=8)
    return {"mode_observed": mode_ok, "arm": arm, "mission_start_ack": start_ack}


def monitor_task(master: Any, logger: EvidenceLogger, task: TaskSpec, timeout_s: float = 150.0) -> dict[str, Any]:
    reached_sequences = set()
    target_arrivals = {}
    best_distances = {idx: 9999.0 for idx in range(1, len(task.waypoints_ne_m) + 1)}
    best_positions = {}
    rtl_mode_observed = False
    rtl_requested = False
    rtl_landed = False
    rtl_home_distance_best = 9999.0
    landed_state_tail = []
    last_position = None
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        msg = master.recv_match(type=["MISSION_ITEM_REACHED", "MISSION_CURRENT", "LOCAL_POSITION_NED", "EXTENDED_SYS_STATE", "HEARTBEAT", "STATUSTEXT"], blocking=True, timeout=0.5)
        if msg is None:
            continue
        payload = serialise_message(msg)
        msg_type = msg.get_type()
        if msg_type == "MISSION_ITEM_REACHED":
            seq = int(payload.get("seq", -1))
            reached_sequences.add(seq)
            logger.event("mission_item_reached", task_id=task.task_id, seq=seq, message=payload)
        elif msg_type == "LOCAL_POSITION_NED":
            last_position = {"x": float(payload["x"]), "y": float(payload["y"]), "z": float(payload["z"])}
            for idx, target in enumerate(task.waypoints_ne_m, start=1):
                d = distance_3d_ned(last_position, target)
                if d < best_distances[idx]:
                    best_distances[idx] = d
                    best_positions[idx] = dict(last_position)
                if d <= TARGET_TOLERANCE_M and idx not in target_arrivals:
                    target_arrivals[idx] = {"distance_m": round(d, 3), "position_ned": dict(last_position), "target_ne_alt_m": list(target)}
                    logger.event("target_viewpoint_within_2m", task_id=task.task_id, waypoint_seq=idx, distance_m=round(d, 3), position_ned=last_position, target_ne_alt_m=list(target))
            if len(target_arrivals) == len(task.waypoints_ne_m) and not rtl_requested:
                master.set_mode("RTL")
                rtl_requested = True
                logger.event("rtl_mode_set_requested_after_target", task_id=task.task_id, target_arrival_count=len(target_arrivals))
            rtl_home_distance_best = min(rtl_home_distance_best, horizontal_distance_ned(last_position, (0.0, 0.0)))
        elif msg_type == "HEARTBEAT":
            mode = current_mode(master, msg)
            if mode == "RTL" and not rtl_mode_observed:
                rtl_mode_observed = True
                logger.event("rtl_mode_observed", task_id=task.task_id, mode=mode)
        elif msg_type == "EXTENDED_SYS_STATE":
            landed_state = int(payload.get("landed_state", -1))
            landed_state_tail.append(landed_state)
            landed_state_tail = landed_state_tail[-12:]
            if landed_state == mavutil.mavlink.MAV_LANDED_STATE_ON_GROUND and rtl_mode_observed:
                close_home = last_position is not None and horizontal_distance_ned(last_position, (0.0, 0.0)) <= RTL_HORIZONTAL_TOLERANCE_M and abs(last_position["z"]) <= RTL_ALTITUDE_TOLERANCE_M
                if close_home:
                    rtl_landed = True
                    logger.event("rtl_landed_at_launch", task_id=task.task_id, position_ned=last_position, horizontal_distance_m=round(horizontal_distance_ned(last_position, (0.0, 0.0)), 3), altitude_error_m=round(abs(last_position["z"]), 3))
                    break
        elif msg_type == "STATUSTEXT":
            text = str(payload.get("text", ""))
            if text:
                logger.event("statustext", task_id=task.task_id, severity=payload.get("severity"), text=text)
    target_success = True if not task.require_target_arrival else len(target_arrivals) == len(task.waypoints_ne_m)
    return {"reached_sequences": sorted(reached_sequences), "target_viewpoint_success": target_success, "target_arrivals": {str(k): v for k, v in target_arrivals.items()}, "best_target_distances_m": {str(k): round(v, 3) for k, v in best_distances.items()}, "best_target_positions_ned": {str(k): v for k, v in best_positions.items()}, "rtl_requested": rtl_requested, "rtl_mode_observed": rtl_mode_observed, "rtl_completed": rtl_landed, "rtl_best_home_horizontal_distance_m": round(rtl_home_distance_best, 3), "landed_state_tail": landed_state_tail}


def wait_until_landed_home(master: Any, logger: EvidenceLogger, timeout_s: float = 60.0) -> bool:
    deadline = time.time() + timeout_s
    last_position = None
    while time.time() < deadline:
        msg = master.recv_match(type=["LOCAL_POSITION_NED", "EXTENDED_SYS_STATE"], blocking=True, timeout=0.5)
        if msg is None:
            continue
        payload = serialise_message(msg)
        if msg.get_type() == "LOCAL_POSITION_NED":
            last_position = {"x": float(payload["x"]), "y": float(payload["y"]), "z": float(payload["z"])}
        if msg.get_type() == "EXTENDED_SYS_STATE" and int(payload.get("landed_state", -1)) == mavutil.mavlink.MAV_LANDED_STATE_ON_GROUND:
            if last_position is None or horizontal_distance_ned(last_position, (0.0, 0.0)) <= 3.0:
                logger.event("landed_home_ready", position_ned=last_position)
                return True
    logger.event("landed_home_wait_timeout", last_position_ned=last_position)
    return False


def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    logger = EvidenceLogger(OUT_LOG)
    logger.event("connect_start", endpoint=ENDPOINT)
    master = mavutil.mavlink_connection(ENDPOINT, source_system=254, source_component=190, autoreconnect=True, robust_parsing=True)
    heartbeat = master.wait_heartbeat(timeout=30)
    if heartbeat is None:
        raise TimeoutError("No MAVLink heartbeat from PX4 SITL")
    logger.event("heartbeat_received", target_system=master.target_system, target_component=master.target_component, heartbeat=serialise_message(heartbeat), mode=current_mode(master, heartbeat))
    hb_thread = HeartbeatThread(master)
    hb_thread.start()
    results = []
    try:
        master.mav.request_data_stream_send(master.target_system, master.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 20, 1)
        logger.event("data_stream_requested")
        local0, global0 = wait_for_position(master, logger)
        home_lat_deg = global0["lat"] / 1e7
        home_lon_deg = global0["lon"] / 1e7
        logger.event("home_reference_selected", home_lat_deg=home_lat_deg, home_lon_deg=home_lon_deg, initial_local_position=local0)
        for task in TASKS:
            logger.event("task_start", task_id=task.task_id, command_text=task.command_text, task_type=task.task_type, selected_entity_id=task.selected_entity_id)
            if results:
                wait_until_landed_home(master, logger, timeout_s=50)
            upload = upload_mission(master, logger, task, home_lat_deg, home_lon_deg)
            if not upload["accepted"]:
                result = {"task_id": task.task_id, "success": False, "failure_reason": "mission_upload_not_accepted", "upload": upload}
                results.append(result)
                logger.event("task_complete", **result)
                continue
            start = start_mission(master, logger, task.task_id)
            monitor = monitor_task(master, logger, task)
            success = bool(upload["accepted"] and start["arm"].get("armed") and start["mode_observed"] and monitor["target_viewpoint_success"] and monitor["rtl_mode_observed"] and monitor["rtl_completed"])
            result = {"task_id": task.task_id, "command_text": task.command_text, "task_type": task.task_type, "selected_entity_id": task.selected_entity_id, "success": success, "mission_upload_result": {"accepted": upload["accepted"], "ack": upload["ack"], "requested_sequences": upload["requested_sequences"], "mission_item_count": len(upload["mission_items"])}, "mission_start_result": start, "execution_result": monitor}
            results.append(result)
            logger.event("task_complete", task_id=task.task_id, success=success)
            disarm_if_needed(master, logger)
            time.sleep(1)
    finally:
        hb_thread.stop()
    all_success = all(result.get("success") for result in results) and len(results) == len(TASKS)
    summary = {"schema_version": "px4_execution_evidence/v1", "created_at_utc": utc_now(), "endpoint": ENDPOINT, "target_tolerance_m": TARGET_TOLERANCE_M, "rtl_horizontal_tolerance_m": RTL_HORIZONTAL_TOLERANCE_M, "rtl_altitude_tolerance_m": RTL_ALTITUDE_TOLERANCE_M, "scripted_task_count": len(TASKS), "tasks_run": results, "all_tasks_success": all_success, "mission_upload_ack_all_accepted": all(r.get("mission_upload_result", {}).get("accepted") for r in results), "mission_start_all_mode_observed": all(r.get("mission_start_result", {}).get("mode_observed") for r in results), "target_viewpoint_all_within_2m": all(r.get("execution_result", {}).get("target_viewpoint_success") for r in results), "rtl_all_completed": all(r.get("execution_result", {}).get("rtl_completed") for r in results), "event_log_path": str(OUT_LOG)}
    OUT_JSON.write_text(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"all_tasks_success": summary["all_tasks_success"], "scripted_task_count": summary["scripted_task_count"], "mission_upload_ack_all_accepted": summary["mission_upload_ack_all_accepted"], "target_viewpoint_all_within_2m": summary["target_viewpoint_all_within_2m"], "rtl_all_completed": summary["rtl_all_completed"]}, indent=2))
    return 0 if all_success else 2


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        failure = {"schema_version": "px4_execution_evidence/v1", "created_at_utc": utc_now(), "all_tasks_success": False, "error": repr(exc)}
        OUT_JSON.write_text(json.dumps(failure, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(failure, indent=2), file=sys.stderr)
        raise
