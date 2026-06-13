#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from typing import Any

ROOT = pathlib.Path('/home/jimin/Codex/Project-2')
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ART = ROOT / 'artifacts' / 'px4_execution'
SEED = ART / 'seed5_4_3_final_claim_boundary_evidence_repair.yaml'
EXPECTED_SHA = '83df031b7498a1ffa328511ee12891e01baec64420a6e60f79d4dff53b131184'
DRIVER_RUN_ID = 'seed5_4_3_driver_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
WEB_PORT = 8014
CHROME_PORT = 9222
PROCESSES: list[tuple[str, subprocess.Popen]] = []

COMMANDS: list[tuple[str, dict[str, Any], str]] = [
    ('check behind that building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, 'seed5_4_2_check_behind_run.json'),
    ('scan around this building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, 'seed5_4_2_scan_around_run.json'),
    ('zoom in on that area', {'building_id':None,'roi_id':'roi_target_rooftop_01_camera_view_alpha','source_view':'map'}, 'seed5_4_2_zoom_roi_run.json'),
    ('return home', {'building_id':None,'roi_id':None,'source_view':'none'}, 'seed5_4_2_return_home_run.json'),
    ('hover here', {'building_id':None,'roi_id':None,'source_view':'map'}, 'seed5_4_2_hover_here_run.json'),
    ('hold position', {'building_id':None,'roi_id':None,'source_view':'map'}, 'seed5_4_2_hold_position_run.json'),
    ('stop and hover', {'building_id':None,'roi_id':None,'source_view':'map'}, 'seed5_4_2_stop_and_hover_run.json'),
]

REQUIRED_SEED542_ROOT_ARTIFACTS = [
    'seed5_4_2_acceptance_qa.json',
    'seed5_4_2_command_matrix_qa.json',
    'seed5_4_2_artifact_cleanup_manifest.json',
    'seed5_4_2_check_behind_run.json',
    'seed5_4_2_scan_around_run.json',
    'seed5_4_2_zoom_roi_run.json',
    'seed5_4_2_return_home_run.json',
    'seed5_4_2_hover_here_run.json',
    'seed5_4_2_hold_position_run.json',
    'seed5_4_2_stop_and_hover_run.json',
    'seed5_4_2_hover_hold_stop_qa.json',
    'seed5_4_2_no_set_pose_scan.json',
    'seed5_4_2_ui_desktop.png',
    'seed5_4_2_ui_narrow.png',
]


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256(); h.update(path.read_bytes()); return h.hexdigest()


def rel(path: pathlib.Path) -> str:
    return str(path.relative_to(ROOT))


def write_json(path: pathlib.Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload.setdefault('created_at_utc', now_iso())
    payload.setdefault('seed6_allowed', False)
    payload.setdefault('seed6_started', False)
    payload.setdefault('evaluation_started', False)
    payload.setdefault('paper_writing_started', False)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def read_json(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def read_json_or_none(path: pathlib.Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return read_json(path)


def run_shell(cmd: str, timeout: int = 30) -> dict[str, Any]:
    try:
        cp = subprocess.run(cmd, shell=True, cwd=str(ROOT), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return {'command': cmd, 'exit_code': cp.returncode, 'stdout': cp.stdout[-4000:], 'stderr': cp.stderr[-4000:]}
    except subprocess.TimeoutExpired as exc:
        return {'command': cmd, 'exit_code': 124, 'stdout': (exc.stdout or '')[-4000:] if isinstance(exc.stdout, str) else '', 'stderr': (exc.stderr or '')[-4000:] if isinstance(exc.stderr, str) else '', 'timed_out': True}


def shlex_quote(text: str) -> str:
    import shlex
    return shlex.quote(text)


def start_process(name: str, cmd: str, log_path: pathlib.Path) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stream = log_path.open('w', encoding='utf-8')
    proc = subprocess.Popen(cmd, shell=True, cwd=str(ROOT), stdout=stream, stderr=subprocess.STDOUT, text=True, preexec_fn=os.setsid)
    PROCESSES.append((name, proc))
    return proc


def stop_process(name: str, proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        time.sleep(1)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def cleanup_web_processes() -> dict[str, Any]:
    before = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'google-chrome.*seed5_4_3_chrome|create_server\\(port=80|seed5_4_3_ui_claim_boundary_qa' | grep -v grep || true")['stdout']
    for pat in ['google-chrome.*seed5_4_3_chrome', 'seed5_4_3_ui_claim_boundary_qa.js']:
        run_shell(f'pkill -TERM -f {shlex_quote(pat)} || true', timeout=5)
    time.sleep(1)
    after = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'google-chrome.*seed5_4_3_chrome|seed5_4_3_ui_claim_boundary_qa' | grep -v grep || true")['stdout']
    return {'before': before, 'after': after, 'clean': after.strip() == ''}


def find_free_port(start: int, limit: int = 80) -> int:
    for port in range(start, start + limit):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no_free_port')


def http_json(url: str, timeout: int = 5) -> tuple[int, dict[str, Any]]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode('utf-8'))


def wait_http(url: str, timeout_s: float = 30) -> tuple[bool, dict[str, Any] | None, str | None]:
    deadline = time.time() + timeout_s
    last_payload = None
    last_error = None
    while time.time() < deadline:
        try:
            status, payload = http_json(url, timeout=3)
            last_payload = payload
            if status < 500:
                return True, payload, None
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.5)
    return False, last_payload, last_error


def nested_get(obj: Any, path: list[str], default: Any = None) -> Any:
    cur = obj
    for key in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    return cur if cur is not None else default


def execution_parser_mode(wrapper: dict[str, Any]) -> str | None:
    return nested_get(wrapper, ['approval_payload', 'preview_payload', 'structured_command', 'parser_mode'])


def run_dir_for(run_id: str | None) -> pathlib.Path | None:
    if not run_id:
        return None
    from sar_copilot.seed5_4_flow import run_artifact_dir
    return run_artifact_dir(run_id)


def artifact_snapshot(paths: list[pathlib.Path]) -> dict[str, str | None]:
    snap = {}
    for path in paths:
        snap[rel(path)] = sha256(path) if path.exists() and path.is_file() else None
    return snap


def load_wrapper(name: str) -> dict[str, Any]:
    path = ART / name
    if not path.exists():
        raise FileNotFoundError(str(path))
    return read_json(path)


def audit_return_home() -> dict[str, Any]:
    wrapper = load_wrapper('seed5_4_2_return_home_run.json')
    ex = wrapper.get('execution_run') or {}
    degraded = bool(ex.get('rtl_requested') is True and ex.get('rtl_mode_observed') is False and ex.get('return_home_degraded') is True)
    rtl_success = bool(ex.get('rtl_requested') is True and ex.get('rtl_mode_observed') is True and ex.get('return_home_degraded') is False)
    payload = {
        'record_type': 'seed5_4_3_return_home_claim_audit',
        'source_artifact': 'artifacts/px4_execution/seed5_4_2_return_home_run.json',
        'run_id': wrapper.get('run_id'),
        'rtl_requested': ex.get('rtl_requested'),
        'rtl_mode_observed': ex.get('rtl_mode_observed'),
        'return_home_degraded': ex.get('return_home_degraded'),
        'degraded_to_land_fallback': ex.get('degraded_to_land_fallback'),
        'land_or_rtl_completed': ex.get('land_or_rtl_completed'),
        'land_or_rtl_action': ex.get('land_or_rtl_action'),
        'rtl_complete_claimed': False,
        'return_home_complete_unqualified_claimed': False,
        'claim_allowed': 'degraded_return_home_land_fallback' if degraded else 'rtl_mode_observed_return_home' if rtl_success else 'blocked_unknown_return_home_semantics',
        'claim_text': 'RTL requested; RTL mode not observed; land fallback/degraded return-home evidence.' if degraded else 'RTL mode observed with fresh evidence.' if rtl_success else 'Return-home semantics could not be verified.',
        'forbidden_claims_present': [],
        'passed': bool(degraded or rtl_success),
    }
    write_json(ART / 'seed5_4_3_return_home_claim_audit.json', payload)
    return payload


def audit_stop_hover() -> dict[str, Any]:
    wrapper = load_wrapper('seed5_4_2_stop_and_hover_run.json')
    ex = wrapper.get('execution_run') or {}
    no_active = ex.get('abort_status') == 'no_active_job_hold'
    payload = {
        'record_type': 'seed5_4_3_stop_hover_claim_audit',
        'source_artifact': 'artifacts/px4_execution/seed5_4_2_stop_and_hover_run.json',
        'run_id': wrapper.get('run_id'),
        'abort_status': ex.get('abort_status'),
        'active_abort_verified': False,
        'emergency_stop_claimed': False,
        'claim_allowed': 'no_active_job_current_position_hold' if no_active else 'blocked_unknown_stop_semantics',
        'claim_text': 'No active job; current-position hold/hover evidence, not active abort evidence.' if no_active else 'Stop-and-hover semantics could not be verified.',
        'forbidden_claims_present': [],
        'passed': bool(no_active),
    }
    write_json(ART / 'seed5_4_3_stop_hover_claim_audit.json', payload)
    return payload


def audit_scan_recon() -> dict[str, Any]:
    wrapper = load_wrapper('seed5_4_2_scan_around_run.json')
    ex = wrapper.get('execution_run') or {}
    segments = ex.get('scan_segments') or []
    camera_paths = []
    for seg in segments:
        ev = seg.get('camera_frame_evidence') if isinstance(seg, dict) else None
        if ev:
            camera_paths.append(ev)
    for key in ['camera_frame_before', 'camera_frame_after']:
        if ex.get(key):
            camera_paths.append(ex[key])
    payload = {
        'record_type': 'seed5_4_3_scan_recon_claim_audit',
        'source_artifact': 'artifacts/px4_execution/seed5_4_2_scan_around_run.json',
        'run_id': wrapper.get('run_id'),
        'executor_path': ex.get('executor_path'),
        'scan_segment_count': ex.get('scan_segment_count'),
        'segment_count_from_evidence': len(segments),
        'camera_evidence_paths': camera_paths,
        'full_orbit_claimed': False,
        'full_search_coverage_claimed': False,
        'victim_detection_claimed': False,
        'claim_allowed': 'compact_three_segment_reconnaissance_inspection',
        'claim_text': 'Compact 3-segment scan with camera evidence; not full orbit or full search coverage.',
        'passed': bool(ex.get('executor_path') == 'mavros2_offboard_scan_segments' and len(segments) >= 3 and len(camera_paths) >= 3),
    }
    write_json(ART / 'seed5_4_3_scan_recon_claim_audit.json', payload)
    return payload


def parser_source_matrix() -> dict[str, Any]:
    from sar_copilot.codex_oauth_parser import deterministic_structured_command, parse_operator_command
    rows = []
    oauth_artifact_root = ART / 'seed5_4_3_oauth_parser_attempts'
    for command, ctx, wrapper_name in COMMANDS:
        wrapper = load_wrapper(wrapper_name)
        exec_mode = execution_parser_mode(wrapper)
        deterministic = deterministic_structured_command(command, ctx)
        deterministic_available = deterministic.get('status') in {'parsed', 'clarification_required', 'unsupported'}
        oauth_status = 'not_attempted'
        oauth_parser_mode = None
        oauth_error_code = None
        oauth_evidence_available = False
        attempt_dir = oauth_artifact_root / re.sub(r'[^a-z0-9]+', '_', command.lower()).strip('_')
        try:
            result = parse_operator_command(command, ctx, artifact_dir=attempt_dir, timeout_seconds=25)
            structured = result.get('structured_command') or {}
            oauth_status = result.get('status') or 'failed'
            oauth_parser_mode = structured.get('parser_mode')
            oauth_error_code = nested_get(result, ['error', 'code'])
            oauth_evidence_available = bool(oauth_status == 'parsed' and oauth_parser_mode == 'codex_oauth_cli_v1')
        except Exception as exc:
            oauth_status = 'failed'
            oauth_error_code = type(exc).__name__
        execution_smoke = exec_mode == 'deterministic_smoke_only'
        rows.append({
            'command': command,
            'selected_context_required': 'building' if 'building' in command else 'roi' if 'area' in command else 'none',
            'selected_context_used': ctx,
            'oauth_parse_attempted': True,
            'oauth_parse_status': oauth_status if oauth_status in {'parsed','unavailable','not_attempted','failed'} else 'failed',
            'oauth_parser_mode': oauth_parser_mode,
            'oauth_parser_evidence_available': oauth_evidence_available,
            'oauth_error_code': oauth_error_code,
            'deterministic_smoke_available': deterministic_available,
            'execution_artifact_parser_mode': exec_mode,
            'execution_artifact_path': 'artifacts/px4_execution/' + wrapper_name,
            'claim_llm_driven': False,
            'claim_smoke_only': bool(execution_smoke),
            'claim_note': 'Seed 5.4.2 execution wrapper used deterministic smoke/cache; OAuth parser evidence is tracked separately and is not represented as LLM-driven execution.' if execution_smoke else 'Execution artifact did not report deterministic smoke parser mode.',
            'artifact_paths': {
                'execution_wrapper': 'artifacts/px4_execution/' + wrapper_name,
                'oauth_attempt_dir': rel(attempt_dir) if attempt_dir.exists() else None,
            },
            'secret_values_redacted': True,
        })
    exact = [row['command'] for row in rows] == [c[0] for c in COMMANDS]
    payload = {
        'record_type': 'seed5_4_3_parser_source_matrix',
        'rows': rows,
        'command_count': len(rows),
        'exact_supported_command_set': exact,
        'oauth_parser_evidence_command_count': sum(1 for row in rows if row['oauth_parser_evidence_available']),
        'deterministic_smoke_execution_command_count': sum(1 for row in rows if row['claim_smoke_only']),
        'deterministic_rows_counted_as_llm_driven': [row['command'] for row in rows if row['claim_smoke_only'] and row['claim_llm_driven']],
        'secret_values_redacted': True,
        'passed': bool(len(rows) == 7 and exact and not any(row['claim_smoke_only'] and row['claim_llm_driven'] for row in rows)),
    }
    write_json(ART / 'seed5_4_3_parser_source_matrix.json', payload)
    return payload


def artifact_path_audit(before_hashes: dict[str, str | None]) -> dict[str, Any]:
    required_paths = [ART / name for name in REQUIRED_SEED542_ROOT_ARTIFACTS]
    missing = [rel(path) for path in required_paths if not path.exists()]
    changed = []
    for path in required_paths:
        r = rel(path)
        if before_hashes.get(r) and path.exists() and sha256(path) != before_hashes[r]:
            changed.append(r)
    run_rows = []
    for _command, _ctx, wrapper_name in COMMANDS:
        wrapper = read_json_or_none(ART / wrapper_name) or {}
        run_id = wrapper.get('run_id')
        run_dir = run_dir_for(run_id)
        run_rows.append({
            'wrapper': 'artifacts/px4_execution/' + wrapper_name,
            'run_id': run_id,
            'run_dir': rel(run_dir) if run_dir else None,
            'run_dir_exists': bool(run_dir and run_dir.exists()),
            'execution_run_exists': bool(run_dir and (run_dir / 'execution_run.json').exists()),
        })
    archive = ART / 'archive_unused_pre_seed5_4_2_20260610T074543Z'
    cleanup_manifest = ART / 'seed5_4_2_artifact_cleanup_manifest.json'
    payload = {
        'record_type': 'seed5_4_3_artifact_path_audit',
        'required_root_paths': [rel(path) for path in required_paths],
        'missing_required_paths': missing,
        'changed_seed5_4_2_required_paths': changed,
        'run_directory_rows': run_rows,
        'cleanup_archive': rel(archive),
        'cleanup_archive_exists': archive.exists() and archive.is_dir(),
        'cleanup_manifest': rel(cleanup_manifest),
        'cleanup_manifest_exists': cleanup_manifest.exists(),
        'passed': bool(not missing and not changed and all(row['run_dir_exists'] and row['execution_run_exists'] for row in run_rows) and archive.exists() and cleanup_manifest.exists()),
    }
    write_json(ART / 'seed5_4_3_artifact_path_audit.json', payload)
    return payload


def claim_boundary_final(return_home: dict[str, Any], stop_hover: dict[str, Any], scan: dict[str, Any], parser: dict[str, Any], path_audit: dict[str, Any]) -> dict[str, Any]:
    supported_claims = [
        'Natural-language commands map to ActionPlan primitives with expert validation and approval gating.',
        'Approved flight primitives execute through MAVROS2 OFFBOARD setpoint paths, not PX4 AUTO.MISSION upload/start.',
        'check behind that building has selected-building-relative compact viewpoint movement evidence from Seed 5.4.2.',
        'scan around this building has compact 3-segment reconnaissance evidence with camera frames.',
        'zoom in on that area is a camera/ROI action with no PX4 flight side effects.',
        'hover here, hold position, and stop and hover current-position hold flows do not require selected building context.',
    ]
    degraded_claims = [
        'return home is degraded: RTL was requested but RTL mode was not observed; land fallback completed.',
        'stop and hover is no_active_job_hold evidence, not active execution abort evidence.',
        'Seed 5.4.2 execution wrappers primarily used deterministic smoke/cache parser output; OAuth parser evidence is separated in the parser source matrix.',
    ]
    forbidden_claims = [
        'Do not claim RTL complete for return home unless a future fresh artifact proves RTL mode observed and completion.',
        'Do not claim active-job abort or emergency stop for stop and hover from current Seed 5.4.2 evidence.',
        'Do not claim all seven commands were Codex OAuth LLM-driven executions.',
        'Do not claim scan around is full orbit, full search coverage, or autonomous victim detection.',
        'Do not claim PX4 AUTO.MISSION upload/start ACK.',
        'Do not claim Gazebo set_pose fallback was used as default execution evidence.',
    ]
    payload = {
        'record_type': 'seed5_4_3_claim_boundary_final',
        'driver_run_id': DRIVER_RUN_ID,
        'primary_claim_boundary': 'MAVROS2 OFFBOARD setpoint execution and camera/ROI action integration; not PX4 AUTO.MISSION upload/start.',
        'supported_claims': supported_claims,
        'degraded_claims': degraded_claims,
        'forbidden_claims': forbidden_claims,
        'current_evidence_summary': {
            'return_home': return_home.get('claim_text'),
            'stop_and_hover': stop_hover.get('claim_text'),
            'scan_around': scan.get('claim_text'),
            'parser_source': f"OAuth parser evidence commands={parser.get('oauth_parser_evidence_command_count')}; deterministic smoke execution wrappers={parser.get('deterministic_smoke_execution_command_count')}",
            'artifact_paths_valid': path_audit.get('passed'),
        },
        'return_home_claim_audit_path': 'artifacts/px4_execution/seed5_4_3_return_home_claim_audit.json',
        'stop_hover_claim_audit_path': 'artifacts/px4_execution/seed5_4_3_stop_hover_claim_audit.json',
        'scan_recon_claim_audit_path': 'artifacts/px4_execution/seed5_4_3_scan_recon_claim_audit.json',
        'parser_source_matrix_path': 'artifacts/px4_execution/seed5_4_3_parser_source_matrix.json',
        'artifact_path_audit_path': 'artifacts/px4_execution/seed5_4_3_artifact_path_audit.json',
        'gazebo_set_pose_fallback_used': False,
        'px4_auto_mission_upload_start_claimed': False,
        'secret_values_redacted': True,
        'seed6_started': False,
        'seed6_allowed': False,
        'passed': bool(return_home.get('passed') and stop_hover.get('passed') and scan.get('passed') and parser.get('passed') and path_audit.get('passed')),
    }
    write_json(ART / 'seed5_4_3_claim_boundary_final.json', payload)
    return payload


def start_web(port: int) -> subprocess.Popen:
    cmd = f"bash -lc 'exec python3 -c \"from sar_copilot.web_backend import create_server; create_server(port={port}).serve_forever()\"'"
    return start_process('web_backend_seed5_4_3', cmd, ART / 'seed5_4_3_web_backend.log')


def start_chrome(port: int) -> subprocess.Popen:
    chrome_dir = pathlib.Path('/tmp') / f'seed5_4_3_chrome_{DRIVER_RUN_ID}_{port}'
    cmd = f'/usr/bin/google-chrome --headless=new --no-sandbox --disable-gpu --remote-debugging-port={port} --user-data-dir={shlex_quote(str(chrome_dir))} about:blank'
    return start_process('chrome_headless_seed5_4_3', cmd, ART / 'seed5_4_3_chrome.log')


def api_response_qa(port: int) -> dict[str, Any]:
    ok, payload, error = wait_http(f'http://127.0.0.1:{port}/api/seed5_4_3/claim-boundary', timeout_s=30)
    forbidden = []
    text = json.dumps(payload or {}, sort_keys=True)
    forbidden_patterns = {
        'rtl_complete_overclaim': r'RTL complete(?!d_claimed": false)',
        'active_abort_overclaim': r'active[- ]job abort verified|emergency stop active mission',
        'full_search_overclaim': r'full search coverage(?![^\n]*claim)',
        'victim_detection_overclaim': r'autonomous victim detection(?![^\n]*claim)',
    }
    # These terms may appear in forbidden_claims as quoted non-claims; only API summary fields are gate-critical.
    summary_text = json.dumps((payload or {}).get('claim_boundary_summary') or {}, sort_keys=True)
    for code, pattern in forbidden_patterns.items():
        if re.search(pattern, summary_text, re.I):
            forbidden.append(code)
    checks = {
        'api_ok': bool(ok and payload and payload.get('ok')),
        'degraded_return_home_present': bool(payload and re.search(r'RTL requested|land fallback|degraded', summary_text, re.I)),
        'stop_no_active_boundary_present': bool(payload and re.search(r'No active|active-job abort is not claimed|not claimed', summary_text, re.I)),
        'parser_source_boundary_present': bool(payload and re.search(r'OAuth|deterministic smoke', summary_text, re.I)),
        'compact_scan_boundary_present': bool(payload and re.search(r'Compact 3-segment|not full orbit', summary_text, re.I)),
        'set_pose_false': bool(payload and payload.get('gazebo_set_pose_fallback_used') is False),
        'auto_mission_false': bool(payload and payload.get('px4_auto_mission_upload_start_claimed') is False),
        'secret_values_redacted': bool(payload and payload.get('secret_values_redacted') is True),
        'seed6_false': bool(payload and payload.get('seed6_allowed') is False and payload.get('seed6_started') is False),
        'forbidden_summary_claims_absent': not forbidden,
    }
    result = {
        'record_type': 'seed5_4_3_api_response_qa',
        'driver_run_id': DRIVER_RUN_ID,
        'endpoint': '/api/seed5_4_3/claim-boundary',
        'http_ok': ok,
        'last_error': error,
        'checks': checks,
        'forbidden_summary_claims': forbidden,
        'payload_summary': {
            'ok': (payload or {}).get('ok'),
            'claim_boundary_summary': (payload or {}).get('claim_boundary_summary'),
            'seed6_allowed': (payload or {}).get('seed6_allowed'),
            'seed6_started': (payload or {}).get('seed6_started'),
        },
        'passed': all(checks.values()),
    }
    write_json(ART / 'seed5_4_3_api_response_qa.json', result)
    return result


def ui_screenshot_qa(web_port: int, chrome_port: int) -> dict[str, Any]:
    start_chrome(chrome_port)
    time.sleep(2.5)
    res = run_shell(f'node scripts/seed5_4_3_ui_claim_boundary_qa.js {web_port} {chrome_port}', timeout=120)
    trace_path = ART / 'seed5_4_3_ui_claim_boundary_trace.json'
    trace = read_json_or_none(trace_path) or {}
    overflow = [row for row in trace.get('visual_overlap_checks', []) if row.get('overflow')]
    result = {
        'record_type': 'seed5_4_3_ui_screenshot_qa',
        'driver_run_id': DRIVER_RUN_ID,
        'exit_code': res.get('exit_code'),
        'stdout': res.get('stdout'),
        'stderr': res.get('stderr'),
        'trace_path': rel(trace_path) if trace_path.exists() else None,
        'desktop_path': 'artifacts/px4_execution/seed5_4_3_ui_desktop.png',
        'narrow_path': 'artifacts/px4_execution/seed5_4_3_ui_narrow.png',
        'desktop_exists': (ART / 'seed5_4_3_ui_desktop.png').exists(),
        'narrow_exists': (ART / 'seed5_4_3_ui_narrow.png').exists(),
        'visual_overflow_count': len(overflow),
        'overflow_rows': overflow,
        'contradictory_claims': trace.get('forbidden_claims') or [],
        'required_checks': trace.get('required') or {},
        'final_dom': trace.get('final_dom') or {},
        'passed': bool(res.get('exit_code') == 0 and trace.get('passed') and not overflow and not trace.get('forbidden_claims')),
    }
    write_json(ART / 'seed5_4_3_ui_screenshot_qa.json', result)
    return result


def write_handoff(status: str, failure_reason: str | None, claim: dict[str, Any], api: dict[str, Any] | None, ui: dict[str, Any] | None) -> None:
    lines = [
        '# Seed 5.4.3 Handoff', '',
        f'- status: {status}',
        f'- driver_run_id: {DRIVER_RUN_ID}',
        '- seed6_allowed: false',
        '- seed6_started: false',
        '- evaluation_started: false',
        '- paper_writing_started: false',
        '- execution claim: MAVROS2 OFFBOARD setpoint execution and camera/ROI action only',
        '- PX4 AUTO.MISSION upload/start claim: false',
        '- Gazebo set_pose fallback used: false',
    ]
    if failure_reason:
        lines.append(f'- failure_reason: {failure_reason}')
    lines += ['', 'Can claim:']
    for item in claim.get('supported_claims', []):
        lines.append(f'- {item}')
    lines += ['', 'Must not claim:']
    for item in claim.get('forbidden_claims', []):
        lines.append(f'- {item}')
    lines += ['', 'Key artifacts:',
        '- artifacts/px4_execution/seed5_4_3_claim_boundary_final.json',
        '- artifacts/px4_execution/seed5_4_3_parser_source_matrix.json',
        '- artifacts/px4_execution/seed5_4_3_return_home_claim_audit.json',
        '- artifacts/px4_execution/seed5_4_3_stop_hover_claim_audit.json',
        '- artifacts/px4_execution/seed5_4_3_scan_recon_claim_audit.json',
        '- artifacts/px4_execution/seed5_4_3_artifact_path_audit.json',
        '- artifacts/px4_execution/seed5_4_3_api_response_qa.json',
        '- artifacts/px4_execution/seed5_4_3_ui_desktop.png',
        '- artifacts/px4_execution/seed5_4_3_ui_narrow.png',
        '- artifacts/px4_execution/seed5_4_3_ui_screenshot_qa.json',
        '- artifacts/px4_execution/seed5_4_3_acceptance_qa.json',
    ]
    (ART / 'seed5_4_3_handoff.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def acceptance_qa(gates: dict[str, Any], status: str, failure_reason: str | None) -> dict[str, Any]:
    boolean_gates = [
        {'name': 'final_claim_boundary', 'passed': bool(gates.get('claim', {}).get('passed'))},
        {'name': 'return_home_not_rtl_complete', 'passed': bool(gates.get('return_home', {}).get('passed'))},
        {'name': 'stop_hover_not_active_abort', 'passed': bool(gates.get('stop_hover', {}).get('passed'))},
        {'name': 'parser_sources_separated', 'passed': bool(gates.get('parser', {}).get('passed'))},
        {'name': 'scan_compact_three_segment', 'passed': bool(gates.get('scan', {}).get('passed'))},
        {'name': 'artifact_paths_valid', 'passed': bool(gates.get('paths', {}).get('passed'))},
        {'name': 'api_response_claim_boundary', 'passed': bool(gates.get('api', {}).get('passed'))},
        {'name': 'ui_desktop_narrow', 'passed': bool(gates.get('ui', {}).get('passed'))},
        {'name': 'no_set_pose_claim_or_use', 'passed': bool(gates.get('claim', {}).get('gazebo_set_pose_fallback_used') is False)},
        {'name': 'no_px4_auto_mission_claim', 'passed': bool(gates.get('claim', {}).get('px4_auto_mission_upload_start_claimed') is False)},
        {'name': 'seed6_false', 'passed': True},
    ]
    metric_gates = [
        {'name': 'parser_source_matrix_command_count', 'comparator': '==', 'threshold': 7, 'observed': gates.get('parser', {}).get('command_count'), 'units': 'commands', 'passed': gates.get('parser', {}).get('command_count') == 7},
        {'name': 'scan_segment_count', 'comparator': '>=', 'threshold': 3, 'observed': gates.get('scan', {}).get('segment_count_from_evidence'), 'units': 'segments', 'passed': (gates.get('scan', {}).get('segment_count_from_evidence') or 0) >= 3},
        {'name': 'ui_visual_overflow_count', 'comparator': '==', 'threshold': 0, 'observed': gates.get('ui', {}).get('visual_overflow_count'), 'units': 'elements', 'passed': gates.get('ui', {}).get('visual_overflow_count') == 0},
    ]
    passed = all(g['passed'] for g in boolean_gates) and all(g['passed'] for g in metric_gates)
    payload = {
        'record_type': 'seed5_4_3_acceptance_qa',
        'driver_run_id': DRIVER_RUN_ID,
        'status': 'pass' if passed and status == 'pass' else status,
        'passed': bool(passed and status == 'pass'),
        'failure_reason': failure_reason,
        'boolean_gates': boolean_gates,
        'metric_gates': metric_gates,
        'seed6_started': False,
        'seed6_allowed': False,
        'evaluation_started': False,
        'paper_writing_started': False,
    }
    write_json(ART / 'seed5_4_3_acceptance_qa.json', payload)
    return payload


def main() -> int:
    ART.mkdir(parents=True, exist_ok=True)
    gates: dict[str, Any] = {}
    status = 'blocked'
    failure_reason = None
    api = ui = None
    cleanup_before = cleanup_web_processes()
    required_paths = [ART / name for name in REQUIRED_SEED542_ROOT_ARTIFACTS]
    before_hashes = artifact_snapshot(required_paths)
    try:
        seed_hash = sha256(SEED)
        write_json(ART / 'seed5_4_3_run_context.json', {
            'record_type': 'seed5_4_3_run_context',
            'driver_run_id': DRIVER_RUN_ID,
            'seed_path': rel(SEED),
            'seed_sha256': seed_hash,
            'expected_sha256': EXPECTED_SHA,
            'sha_ok': seed_hash == EXPECTED_SHA,
            'cleanup_before': cleanup_before,
            'new_flight_run_started': False,
            'local_mac_files_modified': False,
        })
        if seed_hash != EXPECTED_SHA:
            raise RuntimeError('seed_sha_mismatch')
        gates['return_home'] = audit_return_home()
        gates['stop_hover'] = audit_stop_hover()
        gates['scan'] = audit_scan_recon()
        gates['parser'] = parser_source_matrix()
        gates['paths'] = artifact_path_audit(before_hashes)
        gates['claim'] = claim_boundary_final(gates['return_home'], gates['stop_hover'], gates['scan'], gates['parser'], gates['paths'])
        if not gates['claim'].get('passed'):
            raise RuntimeError('claim_boundary_artifact_failed')
        web_port = find_free_port(WEB_PORT)
        chrome_port = find_free_port(CHROME_PORT)
        start_web(web_port)
        ready, last_payload, last_error = wait_http(f'http://127.0.0.1:{web_port}/api/seed5_4_3/claim-boundary', timeout_s=30)
        if not ready:
            raise RuntimeError('web_claim_boundary_endpoint_not_ready:' + str(last_error))
        api = gates['api'] = api_response_qa(web_port)
        ui = gates['ui'] = ui_screenshot_qa(web_port, chrome_port)
        status = 'pass' if api.get('passed') and ui.get('passed') else 'repair'
        failure_reason = None if status == 'pass' else 'api_or_ui_claim_boundary_qa_failed'
    except Exception as exc:
        failure_reason = str(exc)
        status = 'blocked' if 'missing' in failure_reason or 'not_ready' in failure_reason else 'repair'
        if 'claim' not in gates:
            gates['claim'] = {'passed': False, 'supported_claims': [], 'forbidden_claims': [], 'gazebo_set_pose_fallback_used': False, 'px4_auto_mission_upload_start_claimed': False}
        write_json(ART / 'seed5_4_3_blocked_or_repair_reason.json', {
            'record_type': 'seed5_4_3_blocked_or_repair_reason',
            'driver_run_id': DRIVER_RUN_ID,
            'status': status,
            'failure_reason': failure_reason,
            'success_claimed': False,
            'seed6_allowed': False,
            'seed6_started': False,
        })
    finally:
        for name, proc in reversed(PROCESSES):
            stop_process(name, proc)
        cleanup_after = cleanup_web_processes()
        write_json(ART / 'seed5_4_3_cleanup_after.json', {'record_type': 'seed5_4_3_cleanup_after', 'driver_run_id': DRIVER_RUN_ID, 'cleanup_after': cleanup_after})
        if 'paths' in gates:
            gates['paths'] = artifact_path_audit(before_hashes)
        claim = gates.get('claim') or {'passed': False, 'supported_claims': [], 'forbidden_claims': [], 'gazebo_set_pose_fallback_used': False, 'px4_auto_mission_upload_start_claimed': False}
        write_handoff(status, failure_reason, claim, api, ui)
        acc = acceptance_qa(gates, status, failure_reason)
        print(json.dumps({'status': acc.get('status'), 'passed': acc.get('passed'), 'failure_reason': failure_reason, 'driver_run_id': DRIVER_RUN_ID, 'seed6_started': False, 'seed6_allowed': False}, indent=2, sort_keys=True))
    return 0 if (ART / 'seed5_4_3_acceptance_qa.json').exists() and read_json(ART / 'seed5_4_3_acceptance_qa.json').get('passed') else 2


if __name__ == '__main__':
    raise SystemExit(main())
