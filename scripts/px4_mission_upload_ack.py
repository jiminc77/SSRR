#!/usr/bin/env python3
"""Upload a minimal PX4 SITL mission and persist the MAVLink ACK evidence."""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymavlink import mavutil

ENDPOINT = "udpin:0.0.0.0:14540"
OUT_DIR = Path("artifacts/px4_sitl")
OUT_JSON = OUT_DIR / "mission_upload_ack.json"
OUT_LOG = OUT_DIR / "mission_upload_ack.log"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def serialise_message(msg: Any) -> dict[str, Any]:
    data = msg.to_dict()
    data["mavpackettype"] = msg.get_type()
    return data


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, Any]] = []

    def event(name: str, **fields: Any) -> None:
        row = {"time_utc": utc_now(), "event": name, **fields}
        events.append(row)
        with OUT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    OUT_LOG.write_text("", encoding="utf-8")
    event("connect_start", endpoint=ENDPOINT)
    master = mavutil.mavlink_connection(
        ENDPOINT,
        source_system=255,
        source_component=190,
        autoreconnect=True,
        robust_parsing=True,
    )

    heartbeat = master.wait_heartbeat(timeout=30)
    if heartbeat is None:
        raise TimeoutError("No MAVLink heartbeat received from PX4 SITL")
    target_system = master.target_system
    target_component = master.target_component
    event(
        "heartbeat_received",
        target_system=target_system,
        target_component=target_component,
        heartbeat=serialise_message(heartbeat),
    )

    try:
        master.mav.request_data_stream_send(
            target_system,
            target_component,
            mavutil.mavlink.MAV_DATA_STREAM_POSITION,
            2,
            1,
        )
        event("position_stream_requested")
    except Exception as exc:
        event("position_stream_request_failed", error=repr(exc))

    lat_i: int | None = None
    lon_i: int | None = None
    coord_source = "fallback_px4_sitl_default"
    deadline = time.time() + 25
    while time.time() < deadline:
        msg = master.recv_match(
            type=["GLOBAL_POSITION_INT", "HOME_POSITION"],
            blocking=True,
            timeout=2,
        )
        if msg is None:
            continue
        payload = serialise_message(msg)
        event("position_message", message=payload)
        if msg.get_type() == "GLOBAL_POSITION_INT" and payload.get("lat") and payload.get("lon"):
            lat_i = int(payload["lat"])
            lon_i = int(payload["lon"])
            coord_source = "GLOBAL_POSITION_INT"
            break
        if msg.get_type() == "HOME_POSITION" and payload.get("latitude") and payload.get("longitude"):
            lat_i = int(payload["latitude"])
            lon_i = int(payload["longitude"])
            coord_source = "HOME_POSITION"
            break

    if lat_i is None or lon_i is None:
        lat_i = int(47.397742 * 1e7)
        lon_i = int(8.545594 * 1e7)
        event("position_fallback_used", lat_i=lat_i, lon_i=lon_i)

    mission_items = [
        {
            "seq": 0,
            "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            "command": mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
            "current": 1,
            "autocontinue": 1,
            "param1": 0.0,
            "param2": 0.0,
            "param3": 0.0,
            "param4": math.nan,
            "x": lat_i,
            "y": lon_i,
            "z": 12.0,
        },
        {
            "seq": 1,
            "frame": mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
            "current": 0,
            "autocontinue": 1,
            "param1": 0.0,
            "param2": 2.0,
            "param3": 0.0,
            "param4": math.nan,
            "x": lat_i + 80,
            "y": lon_i + 80,
            "z": 12.0,
        },
    ]
    event("mission_prepared", coordinate_source=coord_source, item_count=len(mission_items), items=mission_items)

    master.mav.mission_clear_all_send(target_system, target_component)
    event("mission_clear_all_sent")
    clear_deadline = time.time() + 5
    while time.time() < clear_deadline:
        msg = master.recv_match(type=["MISSION_ACK"], blocking=True, timeout=1)
        if msg is not None:
            event("mission_clear_ack_received", ack=serialise_message(msg))
            break

    master.mav.mission_count_send(target_system, target_component, len(mission_items))
    event("mission_count_sent", count=len(mission_items))

    requested: set[int] = set()
    upload_deadline = time.time() + 45
    while time.time() < upload_deadline and len(requested) < len(mission_items):
        msg = master.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST"], blocking=True, timeout=5)
        if msg is None:
            event("mission_request_wait_timeout", requested=sorted(requested))
            continue
        payload = serialise_message(msg)
        seq = int(payload["seq"])
        event("mission_request_received", request=payload)
        if seq < 0 or seq >= len(mission_items):
            raise RuntimeError(f"PX4 requested invalid mission seq {seq}")
        item = mission_items[seq]
        if msg.get_type() == "MISSION_REQUEST_INT":
            master.mav.mission_item_int_send(
                target_system,
                target_component,
                item["seq"],
                item["frame"],
                item["command"],
                item["current"],
                item["autocontinue"],
                item["param1"],
                item["param2"],
                item["param3"],
                item["param4"],
                item["x"],
                item["y"],
                item["z"],
            )
            event("mission_item_int_sent", seq=seq, item=item)
        else:
            master.mav.mission_item_send(
                target_system,
                target_component,
                item["seq"],
                mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT,
                item["command"],
                item["current"],
                item["autocontinue"],
                item["param1"],
                item["param2"],
                item["param3"],
                item["param4"],
                item["x"] / 1e7,
                item["y"] / 1e7,
                item["z"],
            )
            event("mission_item_sent", seq=seq, item=item)
        requested.add(seq)

    ack = master.recv_match(type=["MISSION_ACK"], blocking=True, timeout=20)
    if ack is None:
        raise TimeoutError("PX4 did not send MISSION_ACK after mission upload")
    ack_payload = serialise_message(ack)
    accepted = int(ack_payload.get("type", -1)) == mavutil.mavlink.MAV_MISSION_ACCEPTED
    event("mission_ack_received", ack=ack_payload, accepted=accepted)

    summary = {
        "schema_version": 1,
        "created_at_utc": utc_now(),
        "endpoint": ENDPOINT,
        "target_system": target_system,
        "target_component": target_component,
        "coordinate_source": coord_source,
        "mission_item_count": len(mission_items),
        "requested_sequences": sorted(requested),
        "ack_type": ack_payload.get("type"),
        "ack_name": "MAV_MISSION_ACCEPTED" if accepted else f"MAV_MISSION_{ack_payload.get('type')}",
        "accepted": accepted,
        "events": events,
    }
    OUT_JSON.write_text(json.dumps(summary, indent=2, sort_keys=True, allow_nan=True) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ["accepted", "ack_name", "requested_sequences", "mission_item_count", "coordinate_source"]}, indent=2))
    return 0 if accepted else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        failure = {"created_at_utc": utc_now(), "accepted": False, "error": repr(exc)}
        OUT_JSON.write_text(json.dumps(failure, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(failure, indent=2), file=sys.stderr)
        raise
