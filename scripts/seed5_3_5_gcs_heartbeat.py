#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import time

from pymavlink import mavutil

ROOT = pathlib.Path('/home/jimin/Codex/Project-2')
ART = ROOT / 'artifacts' / 'px4_execution'


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def main() -> int:
    parser = argparse.ArgumentParser(description='Auxiliary GCS heartbeat for PX4 health check only.')
    parser.add_argument('--trial-id', type=int, required=True)
    parser.add_argument('--duration', type=float, default=260.0)
    parser.add_argument('--bind', default='udpin:0.0.0.0:14550')
    args = parser.parse_args()

    log_path = ART / f'seed5_3_5_trial_{args.trial_id}_gcs_heartbeat_events.jsonl'
    ART.mkdir(parents=True, exist_ok=True)
    sent = 0
    received = 0
    errors = []
    start = time.monotonic()
    conn = mavutil.mavlink_connection(
        args.bind,
        source_system=255,
        source_component=0,
        autoreconnect=True,
        input=False,
    )

    def emit(event: dict) -> None:
        event.setdefault('timestamp', now_iso())
        event.setdefault('trial_id', args.trial_id)
        event.setdefault('auxiliary_gcs_heartbeat_only', True)
        event.setdefault('control_messages_sent', False)
        with log_path.open('a', encoding='utf-8') as f:
            f.write(json.dumps(event, sort_keys=True) + '\n')

    emit({'event': 'started', 'bind': args.bind, 'duration_s': args.duration})
    while time.monotonic() - start < args.duration:
        try:
            msg = conn.recv_match(type='HEARTBEAT', blocking=False)
            if msg is not None:
                received += 1
        except Exception as exc:
            errors.append(repr(exc))
        try:
            conn.mav.heartbeat_send(
                mavutil.mavlink.MAV_TYPE_GCS,
                mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                0,
                0,
                mavutil.mavlink.MAV_STATE_ACTIVE,
            )
            sent += 1
        except Exception as exc:
            errors.append(repr(exc))
        if sent % 10 == 0:
            emit({'event': 'heartbeat_progress', 'sent_count': sent, 'received_px4_heartbeat_count': received, 'errors_tail': errors[-3:]})
        time.sleep(0.5)
    emit({'event': 'finished', 'sent_count': sent, 'received_px4_heartbeat_count': received, 'errors_tail': errors[-10:]})
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
