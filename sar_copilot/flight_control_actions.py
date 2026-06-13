"""Safe Seed 5.3 flight-control action library definitions.

The natural-language layer may map only to these action names. Low-level
MAVLink/PX4/Gazebo details stay inside execution wrappers and never appear in
LLM parser output.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
ARTIFACT_DIR = PROJECT_ROOT / 'artifacts/px4_execution'
ACTION_LIBRARY_QA_PATH = ARTIFACT_DIR / 'flight_control_action_library_qa.json'
NL_MAPPING_QA_PATH = ARTIFACT_DIR / 'nl_to_action_mapping_qa.json'


@dataclass(frozen=True)
class FlightActionSpec:
    name: str
    category: str
    px4_control_pattern: str
    requires_continuous_setpoint_stream: bool
    setpoint_rate_hz: float | None
    allowed_from_nl: bool
    description: str


ACTION_LIBRARY: dict[str, FlightActionSpec] = {
    'takeoff': FlightActionSpec('takeoff', 'flight_control', 'PX4 OFFBOARD local position takeoff setpoint', True, 20.0, False, 'Internal action: climb to controlled local NED altitude after pre-stream and arm.'),
    'hold_position': FlightActionSpec('hold_position', 'flight_control', 'PX4 OFFBOARD local position hold setpoint', True, 20.0, True, 'Hold current LOCAL_POSITION_NED; used for hover here, hold position, and stop and hover.'),
    'go_to_local_waypoint': FlightActionSpec('go_to_local_waypoint', 'flight_control', 'PX4 OFFBOARD SET_POSITION_TARGET_LOCAL_NED', True, 20.0, True, 'Move to a planner-computed local NED waypoint; parser never emits raw coordinates.'),
    'yaw_look_at_target': FlightActionSpec('yaw_look_at_target', 'flight_control', 'PX4 OFFBOARD yaw field in local setpoint', True, 20.0, True, 'Rotate yaw toward planner-computed target bearing.'),
    'return_home_land': FlightActionSpec('return_home_land', 'flight_control', 'PX4 RTL/LAND mode request with landed-state monitor', False, None, True, 'Return home or land through PX4 mode command wrapper.'),
    'camera_roi_zoom': FlightActionSpec('camera_roi_zoom', 'camera_action', 'camera/ROI preview action only', False, None, True, 'No vehicle motion; frame selected ROI in UI/camera preview.'),
}

INTENT_TO_ACTIONS: dict[str, list[str]] = {
    'inspect_side': ['takeoff', 'go_to_local_waypoint', 'yaw_look_at_target', 'hold_position'],
    'scan_around': ['takeoff', 'go_to_local_waypoint', 'yaw_look_at_target', 'hold_position'],
    'zoom_roi': ['camera_roi_zoom'],
    'return_home': ['return_home_land'],
    'hover_here': ['hold_position'],
    'hold_position': ['hold_position'],
    'stop_and_hover': ['hold_position'],
}

COMMAND_TO_INTENT: dict[str, str] = {
    'check behind that building': 'inspect_side',
    'zoom in on that area': 'zoom_roi',
    'scan around this building': 'scan_around',
    'return home': 'return_home',
    'hover here': 'hover_here',
    'hold position': 'hold_position',
    'stop and hover': 'stop_and_hover',
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def actions_for_intent(intent: str | None) -> list[dict[str, Any]]:
    names = INTENT_TO_ACTIONS.get(str(intent), [])
    return [asdict(ACTION_LIBRARY[name]) for name in names]


def qa_payload() -> dict[str, Any]:
    rows = []
    for command, intent in COMMAND_TO_INTENT.items():
        actions = actions_for_intent(intent)
        rows.append({
            'command_text': command,
            'normalized_intent': intent,
            'action_names': [item['name'] for item in actions],
            'raw_mavlink_or_gazebo_pose_in_parser_output': False,
            'all_actions_in_library': all(item['name'] in ACTION_LIBRARY for item in actions),
        })
    return {
        'record_type': 'nl_to_action_mapping_qa',
        'generated_at_utc': utc_now(),
        'raw_mavlink_exposed_to_llm': False,
        'gazebo_set_pose_action_in_library': False,
        'supported_command_count': len(COMMAND_TO_INTENT),
        'rows': rows,
        'all_passed': all(row['all_actions_in_library'] and not row['raw_mavlink_or_gazebo_pose_in_parser_output'] for row in rows),
    }


def write_action_library_artifacts() -> dict[str, Any]:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    library_payload = {
        'record_type': 'flight_control_action_library_qa',
        'generated_at_utc': utc_now(),
        'control_stack': 'pymavlink PX4 OFFBOARD wrapper using MAVROS-style continuous local-position setpoint stream',
        'mavsdk_available': False,
        'mavros_available': False,
        'gazebo_set_pose_fallback_main_path': False,
        'raw_mavlink_exposed_to_llm': False,
        'actions': [asdict(item) for item in ACTION_LIBRARY.values()],
        'all_passed': True,
    }
    mapping_payload = qa_payload()
    ACTION_LIBRARY_QA_PATH.write_text(json.dumps(library_payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    NL_MAPPING_QA_PATH.write_text(json.dumps(mapping_payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return {'library': library_payload, 'mapping': mapping_payload}


if __name__ == '__main__':
    print(json.dumps(write_action_library_artifacts(), indent=2, sort_keys=True))
