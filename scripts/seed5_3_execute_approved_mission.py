#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from sar_copilot.seed5_3_flow import (
    ARTIFACT_DIR,
    LIVE_CAMERA_FRAME_PATH,
    LIVE_CAMERA_STATUS_PATH,
    LIVE_TELEMETRY_PATH,
    LATEST_EXECUTION_PATH,
    approve_for_execution,
    build_seed5_3_preview,
    execution_policy_for_preview,
    make_run_id,
    read_json,
    run_artifact_dir,
    write_job_record,
    write_json,
    write_run_json,
)

DEFAULT_COMMAND = 'check behind that building'
DEFAULT_CONTEXT = {'building_id': 'bldg_apartment_east', 'roi_id': None, 'source_view': 'map'}
LATEST_RAW_EVIDENCE_JSON = ARTIFACT_DIR / 'seed5_3_px4_raw_evidence.json'
LATEST_RAW_EVENTS_JSONL = ARTIFACT_DIR / 'seed5_3_px4_raw_events.jsonl'
LATEST_POSITION_TRACE_JSONL = ARTIFACT_DIR / 'seed5_3_position_trace.jsonl'
LATEST_CAMERA_EVIDENCE_JSON = ARTIFACT_DIR / 'seed5_3_camera_frame_evidence.json'
LATEST_CAMERA_FRAME_PNG = ARTIFACT_DIR / 'seed5_3_execution_camera_frame.png'


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def rel(path: Path) -> str:
    return str(path.relative_to(PROJECT_ROOT))


def load_or_build_preview(run_id: str, command_text: str, context: dict[str, Any]) -> dict[str, Any]:
    path = run_artifact_dir(run_id) / 'preview.json'
    if path.exists():
        return read_json(path)
    return build_seed5_3_preview(command_text, context, run_id=run_id)


def load_or_approve(run_id: str, preview_payload: dict[str, Any], operator_id: str) -> dict[str, Any]:
    path = run_artifact_dir(run_id) / 'approval.json'
    if path.exists():
        return read_json(path)
    return approve_for_execution(preview_payload, operator_id=operator_id)


def live_camera_topic() -> str:
    try:
        status = read_json(LIVE_CAMERA_STATUS_PATH)
        topic = status.get('topic')
        if topic:
            return str(topic)
    except Exception:
        pass
    candidates = [
        '/world/urban_collapse_v1/model/x500_mono_cam_0/link/camera_link/sensor/imager/image',
        '/world/urban_collapse_v1/model/x500_mono_cam_seed5_0/link/camera_link/sensor/imager/image',
    ]
    try:
        listed = subprocess.run(['gz', 'topic', '-l'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4, check=False).stdout.splitlines()
        listed = {line.strip() for line in listed}
        for topic in candidates:
            if topic in listed:
                return topic
    except Exception:
        pass
    return candidates[0]


def selected_visible_mission_profile(preview_payload: dict[str, Any]) -> dict[str, Any]:
    preview = preview_payload.get('mission_preview') or {}
    waypoints = preview.get('waypoints') or []
    current = preview_payload.get('current_pose') or {}
    task_type = (preview_payload.get('observation_contract') or {}).get('task_type')
    first = waypoints[0] if waypoints else {}
    if task_type == 'hold_position':
        return {
            'schema_version': 'seed5_3_visible_local_mission_profile/v1',
            'execution_class': 'actual_px4_hold_position',
            'flight_action_mode': 'hold_position',
            'selected_context': preview_payload.get('selected_context'),
            'current_pose_world_enu_m': {'x': current.get('x'), 'y': current.get('y'), 'z': current.get('z')},
            'preview_target_world_enu_m': {'x': first.get('x'), 'y': first.get('y'), 'z': first.get('altitude_m')},
            'preview_waypoint_id': first.get('id'),
            'direction_unit_enu': {'east': 0.0, 'north': 0.0},
            'uploaded_waypoints_local_ne_alt': [{'north_m': 0.0, 'east_m': 0.0, 'altitude_m': 1.0}],
            'expected_horizontal_motion_m': 0.0,
            'lateral_offset_m': 0.0,
            'mission_yaw_deg': None,
            'preview_waypoints_flown_by_px4': False,
            'gazebo_set_pose_fallback_main_path': False,
            'relation_to_preview': 'Hold/stop commands map to the PX4 OFFBOARD hold-position action wrapper. They do not upload disaster-world waypoints and do not use Gazebo set_pose.',
        }
    current_x = float(current.get('x', 2.0))
    current_y = float(current.get('y', 2.0))
    target_x = float(first.get('x', current_x + 8.0))
    target_y = float(first.get('y', current_y + 2.0))
    east = target_x - current_x
    north = target_y - current_y
    length = (east * east + north * north) ** 0.5
    if length < 1.0:
        computation = preview.get('viewpoint_computation') or {}
        center = ((computation.get('building_geometry') or {}).get('center') or {})
        east = float(center.get('x', current_x + 8.0)) - current_x
        north = float(center.get('y', current_y + 2.0)) - current_y
        length = (east * east + north * north) ** 0.5
    if length < 1.0:
        east, north, length = 8.0, 2.0, (8.0 * 8.0 + 2.0 * 2.0) ** 0.5
    unit_e = east / length
    unit_n = north / length
    perp_e = -unit_n
    perp_n = unit_e
    first_m = 5.0
    second_m = 9.0
    lateral_m = 1.5
    altitude_m = 1.0
    wp1 = {'north_m': unit_n * first_m, 'east_m': unit_e * first_m, 'altitude_m': altitude_m}
    wp2 = {'north_m': unit_n * second_m + perp_n * lateral_m, 'east_m': unit_e * second_m + perp_e * lateral_m, 'altitude_m': altitude_m}
    yaw_deg = (__import__('math').degrees(__import__('math').atan2(unit_e, unit_n)) + 360.0) % 360.0
    return {
        'schema_version': 'seed5_3_visible_local_mission_profile/v1',
        'execution_class': 'actual_px4_selected_viewpoint_local_move',
        'selected_context': preview_payload.get('selected_context'),
        'current_pose_world_enu_m': {'x': current_x, 'y': current_y, 'z': current.get('z')},
        'preview_target_world_enu_m': {'x': target_x, 'y': target_y, 'z': first.get('altitude_m')},
        'preview_waypoint_id': first.get('id'),
        'direction_unit_enu': {'east': round(unit_e, 6), 'north': round(unit_n, 6)},
        'uploaded_waypoints_local_ne_alt': [wp1, wp2],
        'expected_horizontal_motion_m': second_m,
        'lateral_offset_m': lateral_m,
        'mission_yaw_deg': round(yaw_deg, 3),
        'preview_waypoints_flown_by_px4': False,
        'relation_to_preview': 'PX4 approval execution is gated by PX4 arm/takeoff and optional MAVLink upload/start ACK, then uses PX4 OFFBOARD local-position setpoints for selected-building visible camera/map motion; the full disaster-world preview coordinate is not uploaded directly.',
        'gazebo_set_pose_fallback_main_path': False,
    }


def add_run_id_to_json(path: Path, run_id: str) -> None:
    if not path.exists():
        return
    try:
        payload = read_json(path)
    except Exception:
        return
    payload['run_id'] = run_id
    payload['execution_run_id'] = run_id
    write_json(path, payload)


def extract_position_trace(run_id: str, raw_events_path: Path, trace_path: Path) -> dict[str, Any]:
    samples = []
    if not raw_events_path.exists():
        trace_path.write_text('', encoding='utf-8')
        return {'trace_path': rel(trace_path), 'sample_count': 0, 'source_message_types': []}
    with raw_events_path.open(encoding='utf-8') as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except Exception:
                continue
            position = event.get('position_ned') or event.get('local_position')
            if not isinstance(position, dict):
                continue
            samples.append({
                'run_id': run_id,
                'execution_run_id': run_id,
                'timestamp_utc': event.get('time_utc'),
                'event': event.get('event'),
                'source_message_type': 'LOCAL_POSITION_NED',
                'local_position_ned': {k: float(position[k]) for k in ('x', 'y', 'z') if k in position},
            })
    with trace_path.open('w', encoding='utf-8') as out:
        for sample in samples:
            out.write(json.dumps(sample, sort_keys=True) + '\n')
    return {'trace_path': rel(trace_path), 'sample_count': len(samples), 'source_message_types': ['LOCAL_POSITION_NED'] if samples else []}


def min_target_distance(raw: dict[str, Any]) -> float | None:
    visible_best = raw.get('visible_offboard_move', {}).get('best') or []
    mission_best = raw.get('mission_execution', {}).get('best') or []
    distances = [float(item.get('distance_m')) for item in [*visible_best, *mission_best] if item.get('distance_m') is not None]
    if not distances:
        return None
    return min(distances)


def mission_progress_evidence(raw: dict[str, Any]) -> dict[str, Any]:
    mission = raw.get('mission_execution') or {}
    progress = raw.get('mission_progress_evidence') or {}
    return {
        'mission_mode_observed': bool(raw.get('mission_mode_observed') or progress.get('mission_mode_observed')),
        'auto_mission_mode_observed': bool(progress.get('auto_mission_mode_observed') or mission.get('auto_mission_mode_observed')),
        'mission_current_observed': bool(progress.get('mission_current_observed') or mission.get('mission_current_observed')),
        'mission_current_messages': progress.get('mission_current_messages') or mission.get('mission_current_messages') or [],
        'mission_item_reached_observed': bool(progress.get('mission_item_reached_observed') or mission.get('mission_item_reached_observed')),
        'reached_by_mission_item_msg': progress.get('reached_by_mission_item_msg') or mission.get('reached_by_mission_item_msg') or [],
        'heartbeat_modes_observed': progress.get('heartbeat_modes_observed') or mission.get('heartbeat_modes_observed') or [],
        'mission_progress_message_observed': bool(progress.get('mission_progress_message_observed') or mission.get('mission_progress_message_observed')),
        'best_distance_entries': mission.get('best') or [],
        'visible_offboard_best_distance_entries': (raw.get('visible_offboard_move') or {}).get('best') or [],
        'visible_offboard_move': raw.get('visible_offboard_move') or {},
    }


def mission_mode_evidence_summary(progress: dict[str, Any]) -> dict[str, Any]:
    heartbeat_modes = progress.get('heartbeat_modes_observed') or []
    if progress.get('mission_mode_observed') or progress.get('auto_mission_mode_observed'):
        return {
            'level': 'heartbeat_mission_mode',
            'summary': 'HEARTBEAT AUTO.MISSION/mission mode observed.',
            'downgraded': False,
            'heartbeat_modes_observed': heartbeat_modes,
        }
    if progress.get('mission_current_observed') or progress.get('mission_item_reached_observed'):
        return {
            'level': 'mission_progress_messages',
            'summary': 'MISSION_CURRENT or MISSION_ITEM_REACHED observed; heartbeat AUTO.MISSION was not captured during the visible local run.',
            'downgraded': True,
            'downgrade_reason': 'The visible local mission can complete before the heartbeat mode sample changes from LOITER/AUTO state in the evidence window, so mission progress messages are the primary execution-mode evidence for this run.',
            'heartbeat_modes_observed': heartbeat_modes,
            'mission_current_observed': bool(progress.get('mission_current_observed')),
            'mission_item_reached_observed': bool(progress.get('mission_item_reached_observed')),
        }
    return {
        'level': 'start_ack_only',
        'summary': 'Only mission upload/start ACK evidence is available; no mission progress message was captured.',
        'downgraded': True,
        'downgrade_reason': 'Neither HEARTBEAT AUTO.MISSION nor MISSION_CURRENT/ITEM_REACHED was observed in the evidence window.',
        'heartbeat_modes_observed': heartbeat_modes,
    }


def preview_uploaded_relation(preview_payload: dict[str, Any], raw: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    preview = preview_payload.get('mission_preview') or {}
    preview_waypoints = preview.get('waypoints') or []
    upload = raw.get('mission_upload_result') or {}
    uploaded_items = upload.get('items') or []
    actual_class = policy.get('execution_class')
    visible_move = actual_class == 'actual_px4_selected_viewpoint_local_move'
    if visible_move:
        summary = 'Preview waypoint is disaster-world intent; actual PX4 execution is a selected-building-directed PX4 OFFBOARD local move. Optional uploaded mission items are ACK evidence, not the full preview coordinate.'
    elif actual_class == 'camera_preview_action_only':
        summary = 'Preview is a camera/ROI action; no PX4 mission upload/start is expected.'
    else:
        summary = policy.get('reason') or 'Execution relation unspecified.'
    return {
        'schema_version': 'seed5_3_preview_uploaded_relation/v1',
        'created_at_utc': utc_now(),
        'execution_class': actual_class,
        'summary': summary,
        'preview_waypoints_flown_by_px4': False if visible_move else None,
        'preview_coordinate_frame': (preview.get('world_reference') or {}).get('coordinate_frame') or 'local_enu_meters',
        'preview_waypoints': preview_waypoints,
        'uploaded_mission_frame': 'MAV_FRAME_GLOBAL_RELATIVE_ALT_INT' if uploaded_items else None,
        'uploaded_mission_items': uploaded_items,
        'uploaded_mission_item_count': upload.get('mission_item_count') or len(uploaded_items),
        'mavlink_upload_ack_accepted': bool(upload.get('accepted')) if upload else False,
        'reason': policy.get('reason'),
        'future_repair_path': 'Replace selected-building local proxy mission with full disaster-world preview waypoint upload in a later seed only after stable local control is proven.',
    }


def run_px4_evidence(run_id: str, paths: dict[str, Path], preview_payload: dict[str, Any]) -> int:
    offboard = importlib.import_module('scripts.px4_offboard_2wp_evidence')
    offboard.OUT_JSON = paths['raw_evidence']
    offboard.OUT_JSONL = paths['raw_events']
    offboard.CAMERA_JSON = paths['camera_evidence']
    offboard.CAMERA_TOPIC = live_camera_topic()
    offboard.LIVE_MIRROR_RUN_ID = run_id
    profile = selected_visible_mission_profile(preview_payload)
    offboard.TAKEOFF_ALT_M = 1.0
    offboard.MISSION_ALT_M = 1.0
    offboard.WAYPOINTS_NE_ALT = [(wp['north_m'], wp['east_m'], wp['altitude_m']) for wp in profile['uploaded_waypoints_local_ne_alt']]
    offboard.MISSION_YAW_DEG = profile['mission_yaw_deg']
    offboard.VISIBLE_MISSION_PROFILE = profile
    offboard.TARGET_TOLERANCE_M = 0.3
    offboard.STABLE_TOLERANCE_M = 0.5
    offboard.POSITION_CHANGE_THRESHOLD_M = 3.0
    return int(offboard.run())


def copy_latest(paths: dict[str, Path], execution: dict[str, Any]) -> None:
    latest_pairs = [
        (paths['raw_evidence'], LATEST_RAW_EVIDENCE_JSON),
        (paths['raw_events'], LATEST_RAW_EVENTS_JSONL),
        (paths['position_trace'], LATEST_POSITION_TRACE_JSONL),
        (paths['camera_evidence'], LATEST_CAMERA_EVIDENCE_JSON),
        (paths['camera_frame'], LATEST_CAMERA_FRAME_PNG),
    ]
    for src, dst in latest_pairs:
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    write_json(LATEST_EXECUTION_PATH, execution)
    write_json(ARTIFACT_DIR / 'px4_real_motion_execution_run.json', execution)


def snapshot_live_artifacts(run_id: str, run_dir: Path) -> dict[str, Any]:
    snapshots: dict[str, Any] = {}
    for source, name in ((LIVE_CAMERA_STATUS_PATH, 'camera_status.json'), (LIVE_TELEMETRY_PATH, 'live_position_latest.json')):
        if source.exists():
            try:
                payload = read_json(source)
                payload['run_id'] = run_id
                payload['execution_run_id'] = run_id
                target = run_dir / name
                write_json(target, payload)
                snapshots[name] = rel(target)
            except Exception:
                pass
    if LIVE_CAMERA_FRAME_PATH.exists():
        target = run_dir / 'live_camera_frame.png'
        shutil.copy2(LIVE_CAMERA_FRAME_PATH, target)
        snapshots['live_camera_frame.png'] = rel(target)
    return snapshots


def build_execution_artifact(run_id: str, preview_payload: dict[str, Any], approval_record: dict[str, Any], raw: dict[str, Any], exit_code: int, paths: dict[str, Path]) -> dict[str, Any]:
    trace = extract_position_trace(run_id, paths['raw_events'], paths['position_trace'])
    if LIVE_CAMERA_FRAME_PATH.exists():
        shutil.copy2(LIVE_CAMERA_FRAME_PATH, paths['camera_frame'])
    add_run_id_to_json(paths['camera_evidence'], run_id)
    add_run_id_to_json(paths['raw_evidence'], run_id)
    live_snapshots = snapshot_live_artifacts(run_id, paths['run_dir'])
    min_distance = min_target_distance(raw)
    reached = bool(min_distance is not None and min_distance <= 2.0)
    completion = raw.get('completion_criteria', {})
    policy = preview_payload.get('execution_policy') or execution_policy_for_preview(preview_payload)
    task_type = (preview_payload.get('observation_contract') or {}).get('task_type')
    progress = mission_progress_evidence(raw)
    relation = preview_uploaded_relation(preview_payload, raw, policy)
    mode_evidence = mission_mode_evidence_summary(progress)
    relation_path = paths['run_dir'] / 'preview_uploaded_mission_relation.json'
    write_json(relation_path, {'run_id': run_id, 'execution_run_id': run_id, **relation})
    return {
        'record_type': 'seed5_3_execution_run',
        'schema_version': 'seed5_3_execution_run/v2',
        'run_id': run_id,
        'execution_run_id': run_id,
        'run_artifact_dir': rel(paths['run_dir']),
        'created_at_utc': utc_now(),
        'success': bool(exit_code == 0 and raw.get('success') and reached),
        'execution_status': 'succeeded' if bool(exit_code == 0 and raw.get('success') and reached) else 'failed',
        'actual_px4_execution': True,
        'execution_policy': policy,
        'natural_language_input': preview_payload.get('command_text'),
        'parsed_command': preview_payload.get('structured_command'),
        'observation_contract': preview_payload.get('observation_contract'),
        'mission_preview': preview_payload.get('mission_preview'),
        'safety_report': preview_payload.get('safety_report'),
        'approval_status': approval_record.get('approval_status'),
        'approval_record': approval_record,
        'dry_run': False,
        'mock_ack': False,
        'heartbeat_received': bool(raw.get('heartbeat_received')),
        'arm_ack': raw.get('arm_ack'),
        'mavlink_upload_ack': raw.get('mission_upload_result'),
        'mission_start_ack': raw.get('mission_start_result'),
        'mission_mode_start_result': raw.get('mission_mode_start_result'),
        'mission_progress_evidence': progress,
        'mission_mode_evidence': mode_evidence,
        'mission_progress_requirement_satisfied': bool(progress.get('mission_mode_observed') or progress.get('auto_mission_mode_observed') or progress.get('mission_current_observed') or progress.get('mission_item_reached_observed')),
        'position_trace_path': rel(paths['position_trace']),
        'position_sample_count': trace['sample_count'],
        'position_source_message_types': trace['source_message_types'],
        'raw_event_log_path': rel(paths['raw_events']),
        'raw_px4_evidence_path': rel(paths['raw_evidence']),
        'min_distance_to_target_m': min_distance,
        'target_distance_frame': 'px4_selected_building_visible_offboard_local_move',
        'reached_target_within_2m': reached,
        'waypoint_1_reached_or_within_2m': bool(completion.get('waypoint_1_reached_or_within_2m')),
        'waypoint_2_reached_or_within_2m': bool(completion.get('waypoint_2_reached_or_within_2m')),
        'camera_frame_evidence_path': rel(paths['camera_evidence']) if paths['camera_evidence'].exists() else None,
        'camera_png_path': rel(paths['camera_frame']) if paths['camera_frame'].exists() else None,
        'camera_evidence': raw.get('camera_evidence'),
        'live_artifact_snapshots': live_snapshots,
        'preview_uploaded_mission_relation': relation,
        'preview_uploaded_mission_relation_path': rel(relation_path),
        'rtl_requested': raw.get('rtl_requested'),
        'rtl_completed': raw.get('rtl_completed'),
        'return_home_execution_status': 'rtl_completed_after_visible_local_move' if task_type == 'return_to_launch' and raw.get('rtl_completed') else 'not_return_home_task' if task_type != 'return_to_launch' else 'rtl_not_completed',
        'visible_execution_mapping': {
            'approved_task_type': task_type,
            'execution_mode': raw.get('execution_mode'),
            'visible_mission_profile': raw.get('visible_mission_profile'),
            'preview_waypoints': (preview_payload.get('mission_preview') or {}).get('waypoints'),
            'uploaded_mission_items': (raw.get('mission_upload_result') or {}).get('items'),
            'preview_waypoints_flown_by_px4': False,
            'gazebo_set_pose_fallback_used': bool(raw.get('completion_criteria', {}).get('gazebo_set_pose_fallback_used')),
            'note': 'Seed 5.3 flight-control foundation uses selected-building-directed PX4 OFFBOARD local setpoints after approval/arm gate. Gazebo set_pose fallback is isolated to debug-only mode and is not used on the main execution path.',
        },
        'completion_criteria': completion,
        'gazebo_set_pose_fallback_used': bool(completion.get('gazebo_set_pose_fallback_used')),
        'hover_stability': raw.get('hover_stability'),
        'hover_stability_qa_path': raw.get('hover_stability_qa_path'),
        'flight_control_action_library_qa_path': raw.get('flight_control_action_library_qa_path'),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-id', default='')
    parser.add_argument('--command-text', default=DEFAULT_COMMAND)
    parser.add_argument('--selected-building-id', default='bldg_apartment_east')
    parser.add_argument('--selected-roi-id', default='')
    parser.add_argument('--source-view', default='map')
    parser.add_argument('--operator-id', default='operator_seed5_3_executor')
    args = parser.parse_args()
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    context = {
        'building_id': args.selected_building_id or None,
        'roi_id': args.selected_roi_id or None,
        'source_view': args.source_view or 'none',
    }
    run_id = args.run_id or make_run_id(args.command_text, context)
    run_dir = run_artifact_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        'run_dir': run_dir,
        'raw_evidence': run_dir / 'px4_raw_evidence.json',
        'raw_events': run_dir / 'px4_raw_events.jsonl',
        'position_trace': run_dir / 'position_trace.jsonl',
        'camera_evidence': run_dir / 'camera_frame_evidence.json',
        'camera_frame': run_dir / 'execution_camera_frame.png',
    }
    try:
        preview_payload = load_or_build_preview(run_id, args.command_text, context)
        approval = load_or_approve(run_id, preview_payload, args.operator_id)
        policy = preview_payload.get('execution_policy') or execution_policy_for_preview(preview_payload)
        if not policy.get('actual_px4_execution'):
            from sar_copilot.seed5_3_flow import write_preview_only_execution
            execution = write_preview_only_execution(preview_payload, approval)
            write_job_record({
                'record_type': 'seed5_3_execution_job',
                'run_id': run_id,
                'status': 'succeeded_camera_roi_action',
                'job_state': 'succeeded',
                'updated_at_utc': utc_now(),
                'operator_id': args.operator_id,
                'execution_policy': policy,
                'actual_px4_execution': False,
                'execution_artifact_path': execution.get('execution_artifact_path'),
            })
            print(json.dumps({'run_id': run_id, 'status': 'succeeded_camera_roi_action'}, indent=2, sort_keys=True))
            return 0
        write_job_record({
            'record_type': 'seed5_3_execution_job',
            'run_id': run_id,
            'status': 'running',
            'job_state': 'running',
            'updated_at_utc': utc_now(),
            'operator_id': args.operator_id,
            'execution_policy': policy,
            'actual_px4_execution': True,
            'command_text': args.command_text,
            'selected_context': context,
            'executor_log_path': rel(run_dir / 'executor.log'),
        })
    except Exception as exc:
        blocked = {
            'record_type': 'seed5_3_blocked_readiness',
            'run_id': run_id,
            'execution_run_id': run_id,
            'generated_at_utc': utc_now(),
            'reason': type(exc).__name__,
            'execution_blocked': True,
            'no_vehicle_command': True,
        }
        write_run_json(run_id, 'blocked_readiness.json', blocked)
        write_json(ARTIFACT_DIR / 'seed5_3_blocked_readiness.json', blocked)
        write_job_record({**blocked, 'record_type': 'seed5_3_execution_job', 'status': 'failed', 'job_state': 'failed'})
        print(json.dumps(blocked, indent=2, sort_keys=True))
        return 2
    try:
        exit_code = run_px4_evidence(run_id, paths, preview_payload)
        raw = read_json(paths['raw_evidence'])
        artifact = build_execution_artifact(run_id, preview_payload, approval, raw, exit_code, paths)
        execution_path = write_run_json(run_id, 'execution_run.json', artifact)
        copy_latest(paths, artifact)
        job = {
            'record_type': 'seed5_3_execution_job',
            'run_id': run_id,
            'status': 'succeeded' if artifact['success'] else 'failed',
            'job_state': 'succeeded' if artifact['success'] else 'failed',
            'updated_at_utc': utc_now(),
            'operator_id': args.operator_id,
            'execution_policy': preview_payload.get('execution_policy'),
            'actual_px4_execution': True,
            'execution_artifact_path': rel(execution_path),
            'success': artifact['success'],
            'mavlink_upload_ack': artifact['mavlink_upload_ack'],
            'mission_start_ack': artifact['mission_start_ack'],
            'mission_progress_evidence': artifact['mission_progress_evidence'],
            'mission_mode_evidence': artifact['mission_mode_evidence'],
            'mission_progress_requirement_satisfied': artifact['mission_progress_requirement_satisfied'],
            'min_distance_to_target_m': artifact['min_distance_to_target_m'],
            'reached_target_within_2m': artifact['reached_target_within_2m'],
            'rtl_completed': artifact['rtl_completed'],
        }
        write_job_record(job)
        print(json.dumps({'run_id': run_id, 'success': artifact['success'], 'min_distance_to_target_m': artifact['min_distance_to_target_m'], 'position_sample_count': artifact['position_sample_count']}, indent=2, sort_keys=True))
        return 0 if artifact['success'] else 2
    except Exception as exc:
        blocked = {
            'record_type': 'seed5_3_blocked_readiness',
            'run_id': run_id,
            'execution_run_id': run_id,
            'generated_at_utc': utc_now(),
            'reason': type(exc).__name__,
            'error': repr(exc),
            'execution_blocked': True,
            'no_vehicle_command': False,
            'approval_record_path': rel(run_dir / 'approval.json'),
        }
        write_run_json(run_id, 'blocked_readiness.json', blocked)
        write_json(ARTIFACT_DIR / 'seed5_3_blocked_readiness.json', blocked)
        write_job_record({**blocked, 'record_type': 'seed5_3_execution_job', 'status': 'failed', 'job_state': 'failed'})
        print(json.dumps(blocked, indent=2, sort_keys=True))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
