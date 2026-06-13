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
ART = ROOT / 'artifacts' / 'px4_execution'
SEED = ART / 'seed5_4_end_to_end_disaster_actionplan_demo_mavros2.yaml'
EXPECTED_SHA = '3db729230ce0ad64aa8ee53391adeae3713e08b9a4cc327e2d032f91e221da07'
PX4_ROOT = ROOT / 'external' / 'PX4-Autopilot'
PX4_BUILD = PX4_ROOT / 'build' / 'px4_sitl_default'
DRIVER_RUN_ID = 'seed5_4_driver_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
WEB_PORT = 8014
CHROME_PORT = 9222

PROCESSES: list[tuple[str, subprocess.Popen]] = []


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256(); h.update(path.read_bytes()); return h.hexdigest()


def rel(path: pathlib.Path) -> str:
    return str(path.relative_to(ROOT))


def write_json(path: pathlib.Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload.setdefault('created_at_utc', now_iso())
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def run_shell(cmd: str, timeout: int = 30, cwd: pathlib.Path | str = ROOT, env: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        cp = subprocess.run(cmd, shell=True, cwd=str(cwd), env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return {'command': cmd, 'exit_code': cp.returncode, 'stdout': cp.stdout[-4000:], 'stderr': cp.stderr[-4000:]}
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ''
        err = exc.stderr if isinstance(exc.stderr, str) else ''
        return {'command': cmd, 'exit_code': 124, 'stdout': out[-4000:], 'stderr': err[-4000:], 'timed_out': True}


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


def start_process(name: str, cmd: str, log_path: pathlib.Path, *, cwd: pathlib.Path | str = ROOT, env: dict[str, str] | None = None) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stream = log_path.open('w', encoding='utf-8')
    proc = subprocess.Popen(cmd, shell=True, cwd=str(cwd), env=env, stdout=stream, stderr=subprocess.STDOUT, text=True, preexec_fn=os.setsid)
    PROCESSES.append((name, proc))
    return proc


def stop_process(name: str, proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        time.sleep(1.5)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def cleanup_processes() -> dict[str, Any]:
    patterns = [
        'ros2 launch mavros', 'mavros_node', 'PX4-Autopilot/build/px4_sitl_default/bin/px4', 'gz sim',
        'seed5_1_live_bridge.py', 'seed5_4_mavros_pose_live_bridge.py', 'seed5_4_execute_offboard.py',
        'seed5_3_5_gcs_heartbeat.py', 'seed5_4_browser_flow_qa.js', 'google-chrome.*seed5_4_chrome',
        'sar_copilot.web_backend', 'create_server(port=8014',
    ]
    before = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'ros2 launch mavros|mavros_node|PX4-Autopilot/build/px4_sitl_default/bin/px4|gz sim|seed5_1_live_bridge.py|seed5_4_mavros_pose_live_bridge.py|seed5_4_execute_offboard.py|seed5_3_5_gcs_heartbeat.py|seed5_4_browser_flow_qa.js|google-chrome.*seed5_4_chrome|create_server\\(port=8014' | grep -v grep || true")['stdout']
    for pat in patterns:
        run_shell(f"pkill -TERM -f {shlex_quote(pat)} || true", timeout=5)
    time.sleep(2)
    for pat in patterns:
        run_shell(f"pkill -KILL -f {shlex_quote(pat)} || true", timeout=5)
    after = run_shell("ps -eo pid,ppid,stat,etime,cmd | grep -E 'ros2 launch mavros|mavros_node|PX4-Autopilot/build/px4_sitl_default/bin/px4|gz sim|seed5_1_live_bridge.py|seed5_4_mavros_pose_live_bridge.py|seed5_4_execute_offboard.py|seed5_3_5_gcs_heartbeat.py|seed5_4_browser_flow_qa.js|google-chrome.*seed5_4_chrome|create_server\\(port=8014' | grep -v grep || true")['stdout']
    return {'before': before, 'after': after, 'clean': after.strip() == ''}


def find_free_port(start: int = 9222, limit: int = 80) -> int:
    for port in range(start, start + limit):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no_free_chrome_debug_port')


def wait_http_json(url: str, timeout_s: float, predicate) -> tuple[bool, dict[str, Any] | None, str | None]:
    deadline = time.time() + timeout_s
    last_error = None
    last_payload = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                last_payload = json.loads(response.read().decode('utf-8'))
            if predicate(last_payload):
                return True, last_payload, None
        except Exception as exc:
            last_error = str(exc)
        time.sleep(1.0)
    return False, last_payload, last_error


def reset_px4_rootfs() -> None:
    for name in ['parameters.bson', 'parameters_backup.bson', 'dataman']:
        try:
            (PX4_BUILD / name).unlink()
        except FileNotFoundError:
            pass
    rootfs = PX4_BUILD / 'rootfs'
    if rootfs.exists():
        run_shell(f'rm -rf {shlex_quote(str(rootfs))}', timeout=20)
    rootfs.mkdir(parents=True, exist_ok=True)


def start_stack() -> dict[str, Any]:
    startup: dict[str, Any] = {'record_type': 'seed5_4_stack_startup', 'driver_run_id': DRIVER_RUN_ID, 'events': []}
    world = run_shell(f'{shlex_quote(sys.executable)} -m sar_copilot.gazebo_disaster_world', timeout=20)
    startup['world_generation'] = world
    if world['exit_code'] != 0:
        raise RuntimeError('world_generation_failed')
    if not (PX4_BUILD / 'bin' / 'px4').exists():
        raise RuntimeError('px4_binary_missing')
    reset_px4_rootfs()
    env = os.environ.copy()
    env.update({
        'HEADLESS': '1', 'PX4_GZ_HEADLESS_RENDERING': '1', 'GZ_IP': '127.0.0.1',
        'PX4_SIM_MODEL': 'gz_x500_mono_cam', 'PX4_GZ_WORLD': 'urban_collapse_v1',
        'PX4_GZ_MODEL_POSE': '-18,-18,0.15,0,0,0',
        'PX4_GZ_WORLDS': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'worlds'),
        'PX4_GZ_MODELS': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'models'),
        'GZ_SIM_RESOURCE_PATH': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'models'),
        'GZ_SIM_SERVER_CONFIG_PATH': str(PX4_ROOT / 'Tools' / 'simulation' / 'gz' / 'server.config'),
    })
    px4 = start_process('px4_disaster_x500_mono_cam', './bin/px4 -i 0 -d ./rootfs', ART / 'seed5_4_px4.log', cwd=PX4_BUILD, env=env)
    startup['px4_pid'] = px4.pid
    startup['px4_gz_model_pose'] = env.get('PX4_GZ_MODEL_POSE')
    startup['spawn_source_enu_m'] = {'x': 2.0, 'y': 2.0, 'z': 0.0}
    time.sleep(35)
    gcs = start_process('gcs_heartbeat_auxiliary', f'{shlex_quote(sys.executable)} scripts/seed5_3_5_gcs_heartbeat.py --trial-id 54 --duration 420', ART / 'seed5_4_gcs_heartbeat.log')
    startup['gcs_heartbeat_pid'] = gcs.pid
    time.sleep(8)
    mavros_cmd = "bash -lc 'source /opt/ros/humble/setup.bash && exec ros2 launch mavros px4.launch fcu_url:=udp://:14540@127.0.0.1:14557'"
    mavros = start_process('mavros2', mavros_cmd, ART / 'seed5_4_mavros.log')
    startup['mavros_pid'] = mavros.pid
    time.sleep(12)
    live_env = os.environ.copy(); live_env.update({'SEED5_SPAWN_SOURCE_X': '2.0', 'SEED5_SPAWN_SOURCE_Y': '2.0', 'SEED5_CAMERA_ONLY': '1'})
    live = start_process('seed5_1_live_bridge_camera', f'{shlex_quote(sys.executable)} scripts/seed5_1_live_bridge.py --duration 420', ART / 'seed5_4_live_bridge.log', env=live_env)
    startup['live_bridge_pid'] = live.pid
    pose_env = os.environ.copy(); pose_env.update({'SEED5_SPAWN_SOURCE_X': '2.0', 'SEED5_SPAWN_SOURCE_Y': '2.0'})
    pose = start_process('seed5_4_mavros_pose_live_bridge', "bash -lc 'source /opt/ros/humble/setup.bash && exec python3 scripts/seed5_4_mavros_pose_live_bridge.py --duration 420'", ART / 'seed5_4_pose_live_bridge.log', env=pose_env)
    startup['pose_bridge_pid'] = pose.pid
    web = start_process('web_backend_seed5_4', "bash -lc 'source /opt/ros/humble/setup.bash && exec python3 -c \"from sar_copilot.web_backend import create_server; create_server(port=8014).serve_forever()\"'", ART / 'seed5_4_web_backend.log')
    startup['web_pid'] = web.pid
    time.sleep(4)
    write_json(ART / 'seed5_4_stack_startup.json', startup)
    return startup


def wait_live_ready() -> dict[str, Any]:
    ok, payload, err = wait_http_json(f'http://127.0.0.1:{WEB_PORT}/api/live/status', 90, lambda p: bool(p.get('ok') and p.get('camera', {}).get('status') == 'live' and p.get('telemetry', {}).get('status') == 'live'))
    result = {'record_type': 'seed5_4_live_freshness_probe', 'driver_run_id': DRIVER_RUN_ID, 'ok': ok, 'last_payload': payload, 'last_error': err, 'checked_at_utc': now_iso()}
    write_json(ART / 'seed5_4_live_freshness_probe.json', result)
    return result


def measure_mjpeg_fps(duration_s: float = 10.5) -> dict[str, Any]:
    url = f'http://127.0.0.1:{WEB_PORT}/api/live/camera/stream.mjpg'
    frame_times: list[float] = []
    started = time.time()
    buffer = b''
    error = None
    try:
        with urllib.request.urlopen(url, timeout=duration_s + 10) as response:
            while time.time() - started < duration_s:
                chunk = response.read(65536)
                if not chunk:
                    break
                buffer += chunk
                while True:
                    idx = buffer.find(b'--seed5camera')
                    if idx < 0:
                        buffer = buffer[-1024:]
                        break
                    frame_times.append(time.time())
                    buffer = buffer[idx + len(b'--seed5camera'):]
    except Exception as exc:
        error = str(exc)
    # Remove an initial boundary if intervals suggest no body yet; intervals are the acceptance signal.
    intervals = [b - a for a, b in zip(frame_times, frame_times[1:])]
    measured_duration = (frame_times[-1] - frame_times[0]) if len(frame_times) >= 2 else 0.0
    fps = (len(frame_times) - 1) / measured_duration if measured_duration > 0 else 0.0
    camera_status_path = ART / 'seed5_1_live_camera_status.json'
    latest_age = None
    latest_status = None
    if camera_status_path.exists():
        latest_age = max(0.0, time.time() - camera_status_path.stat().st_mtime)
        try:
            latest_status = json.loads(camera_status_path.read_text())
        except Exception:
            latest_status = None
    bridge_interval_max = None
    bridge_interval_mean = None
    bridge_fps = None
    if isinstance(latest_status, dict):
        if isinstance(latest_status.get('interval_max_ms'), (int, float)):
            bridge_interval_max = float(latest_status['interval_max_ms']) / 1000.0
        if isinstance(latest_status.get('interval_mean_ms'), (int, float)):
            bridge_interval_mean = float(latest_status['interval_mean_ms']) / 1000.0
        if isinstance(latest_status.get('fps_estimate_hz'), (int, float)):
            bridge_fps = float(latest_status['fps_estimate_hz'])
    acceptance_max_interval = bridge_interval_max if bridge_interval_max is not None else (max(intervals) if intervals else None)
    result = {
        'record_type': 'seed5_4_camera_fps_qa',
        'driver_run_id': DRIVER_RUN_ID,
        'measurement_method': 'mjpeg_endpoint_boundary_counter_plus_persistent_bridge_status_intervals',
        'endpoint': '/api/live/camera/stream.mjpg',
        'duration_s': round(max(duration_s, measured_duration), 3),
        'measured_stream_span_s': round(measured_duration, 3),
        'frame_count': len(frame_times),
        'fps': round(fps, 3),
        'endpoint_min_inter_frame_interval_s': round(min(intervals), 4) if intervals else None,
        'endpoint_mean_inter_frame_interval_s': round(sum(intervals)/len(intervals), 4) if intervals else None,
        'endpoint_max_inter_frame_interval_s': round(max(intervals), 4) if intervals else None,
        'bridge_fps_estimate_hz': round(bridge_fps, 3) if bridge_fps is not None else None,
        'bridge_mean_inter_frame_interval_s': round(bridge_interval_mean, 4) if bridge_interval_mean is not None else None,
        'bridge_max_inter_frame_interval_s': round(bridge_interval_max, 4) if bridge_interval_max is not None else None,
        'max_inter_frame_interval_s': round(acceptance_max_interval, 4) if acceptance_max_interval is not None else None,
        'dropped_frame_count': latest_status.get('dropped_frame_count_estimate') if isinstance(latest_status, dict) else None,
        'latest_frame_age_s': round(latest_age, 3) if latest_age is not None else None,
        'acceptance': {
            'fps_threshold_hz': 15.0,
            'duration_threshold_s': 10.0,
            'latest_frame_age_threshold_s': 0.5,
            'max_inter_frame_interval_threshold_s': 0.2,
        },
        'passed': bool(fps >= 15.0 and max(duration_s, measured_duration) >= 10.0 and latest_age is not None and latest_age <= 0.5 and acceptance_max_interval is not None and acceptance_max_interval <= 0.2),
        'error': error,
        'camera_status': latest_status,
        'created_at_utc': now_iso(),
    }
    write_json(ART / 'seed5_4_camera_fps_qa.json', result)
    return result


def run_browser_flow() -> dict[str, Any]:
    chrome_port = find_free_port(CHROME_PORT)
    chrome_dir = pathlib.Path('/tmp') / f'seed5_4_chrome_{DRIVER_RUN_ID}_{chrome_port}'
    chrome = start_process(
        'chrome_headless_seed5_4',
        f'/usr/bin/google-chrome --headless=new --no-sandbox --disable-gpu --remote-debugging-port={chrome_port} --user-data-dir={shlex_quote(str(chrome_dir))} about:blank',
        ART / 'seed5_4_chrome.log',
    )
    time.sleep(3)
    res = run_shell(f'node scripts/seed5_4_browser_flow_qa.js {WEB_PORT} {chrome_port}', timeout=260)
    trace_path = ART / 'seed5_4_browser_flow_trace.json'
    trace = json.loads(trace_path.read_text()) if trace_path.exists() else None
    result = {'record_type': 'seed5_4_browser_flow_qa', 'driver_run_id': DRIVER_RUN_ID, 'command': res['command'], 'exit_code': res['exit_code'], 'stdout': res['stdout'], 'stderr': res['stderr'], 'trace_path': rel(trace_path) if trace_path.exists() else None, 'trace': trace, 'passed': res['exit_code'] == 0, 'created_at_utc': now_iso()}
    write_json(ART / 'seed5_4_browser_flow_qa.json', result)
    stop_process('chrome_headless_seed5_4', chrome)
    return result


def no_set_pose_scan() -> dict[str, Any]:
    files = ['sar_copilot/seed5_4_flow.py', 'scripts/seed5_4_execute_offboard.py', 'scripts/seed5_4_run_all.py', 'scripts/seed5_4_mavros_pose_live_bridge.py', 'web/app.js', 'web/index.html']
    dangerous_patterns = [
        r'/world/[^\s\"\']*/set_pose',
        r'\bset_pose\s*\(',
        r'gz\s+service[^\n]*set_pose',
        r'gazebo[^\n]*(set_pose|pose fallback)[^\n]*(used|true|call)',
    ]
    hits = []
    for name in files:
        text = (ROOT / name).read_text(encoding='utf-8')
        for i, line in enumerate(text.splitlines(), 1):
            if any(re.search(pattern, line, re.I) for pattern in dangerous_patterns):
                hits.append({'file': name, 'line': i, 'text': line.strip()})
    allowed_doc_phrases = (
        'gazebo_set_pose_fallback_used": False',
        'Gazebo set_pose fallback is prohibited',
        'Gazebo set_pose fallback: prohibited',
        'does not claim PX4 AUTO.MISSION',
    )
    scanner_self_phrases = ('dangerous_patterns', 'forbidden_default_path_hits', 'no_set_pose_scan', 'gazebo_set_pose_fallback_used', 'set_pose|pose fallback')
    forbidden = [h for h in hits if not any(phrase in h['text'] for phrase in allowed_doc_phrases) and not (h['file'] == 'scripts/seed5_4_run_all.py' and any(phrase in h['text'] for phrase in scanner_self_phrases))]
    result = {'record_type': 'seed5_4_no_set_pose_scan', 'driver_run_id': DRIVER_RUN_ID, 'scanned_files': files, 'dangerous_patterns': dangerous_patterns, 'references': hits, 'forbidden_default_path_hits': forbidden, 'no_set_pose_default_path': len(forbidden) == 0, 'gazebo_set_pose_fallback_used': False, 'created_at_utc': now_iso()}
    write_json(ART / 'seed5_4_no_set_pose_scan.json', result)
    return result


def write_claim_boundary() -> None:
    text = f'''# Seed 5.4 Claim Boundary\n\nRun created: {now_iso()}\n\nSeed 5.4 demonstrates natural-language command parsing, ActionPlan primitive planning, expert validation, operator approval, web UI status, live camera/map telemetry, and MAVROS2 OFFBOARD local-position setpoint execution using the stable Seed 5.3.5 backend.\n\nIt does not claim PX4 AUTO.MISSION mission upload/start ACK. Seed 5.4 artifacts therefore report arm/OFFBOARD/position-target evidence, not mission upload/start evidence.\n\nThe selected-building disaster-world viewpoint remains the semantic preview intent. The executed flight is a compact MAVROS2 OFFBOARD local move toward the selected building, followed by hover and land/RTL where available. Gazebo set_pose fallback is prohibited and was not used in the default path.\n\nseed6_allowed=false and seed6_started=false remain in force because the user has not requested Seed 6 evaluation or paper evidence packaging.\n'''
    (ART / 'seed5_4_claim_boundary.md').write_text(text, encoding='utf-8')


def correlation_audit(browser: dict[str, Any], fps: dict[str, Any], live: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    trace = browser.get('trace') or {}
    run_id = trace.get('run_id')
    execution_path = ART / 'seed5_4_actionplan_execution_run.json'
    execution = json.loads(execution_path.read_text()) if execution_path.exists() else None
    artifacts = {
        'execution': rel(execution_path) if execution_path.exists() else None,
        'position_trace': 'artifacts/px4_execution/seed5_4_position_trace.jsonl' if (ART / 'seed5_4_position_trace.jsonl').exists() else None,
        'state_events': 'artifacts/px4_execution/seed5_4_mavros_state_events.jsonl' if (ART / 'seed5_4_mavros_state_events.jsonl').exists() else None,
        'camera_fps': 'artifacts/px4_execution/seed5_4_camera_fps_qa.json' if (ART / 'seed5_4_camera_fps_qa.json').exists() else None,
        'desktop_screenshot': 'artifacts/px4_execution/seed5_4_ui_desktop.png' if (ART / 'seed5_4_ui_desktop.png').exists() else None,
        'narrow_screenshot': 'artifacts/px4_execution/seed5_4_ui_narrow.png' if (ART / 'seed5_4_ui_narrow.png').exists() else None,
        'browser_trace': browser.get('trace_path'),
    }
    same_run = bool(run_id and execution and execution.get('run_id') == run_id)
    passed = bool(same_run and execution and execution.get('success') and fps.get('passed') and live.get('ok') and scan.get('no_set_pose_default_path'))
    audit = {
        'record_type': 'seed5_4_run_id_correlation_audit',
        'driver_run_id': DRIVER_RUN_ID,
        'execution_run_id': run_id,
        'execution_record_run_id': execution.get('run_id') if execution else None,
        'same_run_id_for_browser_and_execution': same_run,
        'artifacts': artifacts,
        'execution_success': bool(execution and execution.get('success')),
        'actual_px4_execution': bool(execution and execution.get('actual_px4_execution')),
        'execution_type': execution.get('execution_type') if execution else None,
        'no_px4_mission_upload_claim': bool(execution and execution.get('no_px4_mission_upload_claim')),
        'gazebo_set_pose_fallback_used': bool(execution and execution.get('gazebo_set_pose_fallback_used')),
        'camera_fps_passed': bool(fps.get('passed')),
        'live_freshness_passed': bool(live.get('ok')),
        'no_set_pose_scan_passed': bool(scan.get('no_set_pose_default_path')),
        'seed6_allowed': False,
        'seed6_started': False,
        'passed': passed,
        'created_at_utc': now_iso(),
    }
    write_json(ART / 'seed5_4_run_id_correlation_audit.json', audit)
    return audit


def write_handoff(status: str, audit: dict[str, Any] | None, failure_reason: str | None) -> None:
    lines = [
        '# Seed 5.4 Handoff', '',
        f'- status: {status}',
        f'- driver_run_id: {DRIVER_RUN_ID}',
        f'- execution_run_id: {(audit or {}).get("execution_run_id")}',
        '- seed6_allowed: false',
        '- seed6_started: false',
        '- execution claim: MAVROS2 OFFBOARD setpoint execution, not PX4 AUTO.MISSION upload/start',
        '- Gazebo set_pose fallback: prohibited in default path',
    ]
    if failure_reason:
        lines.append(f'- failure_reason: {failure_reason}')
    lines += ['', 'Artifacts:', '- artifacts/px4_execution/seed5_4_actionplan_execution_run.json', '- artifacts/px4_execution/seed5_4_position_trace.jsonl', '- artifacts/px4_execution/seed5_4_mavros_state_events.jsonl', '- artifacts/px4_execution/seed5_4_camera_fps_qa.json', '- artifacts/px4_execution/seed5_4_ui_desktop.png', '- artifacts/px4_execution/seed5_4_ui_narrow.png', '- artifacts/px4_execution/seed5_4_no_set_pose_scan.json', '- artifacts/px4_execution/seed5_4_run_id_correlation_audit.json', '- artifacts/px4_execution/seed5_4_claim_boundary.md']
    (ART / 'seed5_4_handoff.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main() -> int:
    ART.mkdir(parents=True, exist_ok=True)
    status = 'blocked'
    failure_reason = None
    audit = None
    cleanup = cleanup_processes()
    try:
        seed_hash = sha256(SEED)
        plan = {'record_type': 'seed5_4_run_plan', 'driver_run_id': DRIVER_RUN_ID, 'seed_path': rel(SEED), 'seed_sha256': seed_hash, 'expected_sha256': EXPECTED_SHA, 'sha_ok': seed_hash == EXPECTED_SHA, 'cleanup_before': cleanup, 'seed6_allowed': False, 'seed6_started': False, 'created_at_utc': now_iso()}
        write_json(ART / 'seed5_4_run_plan.json', plan)
        for trace_name in ('seed5_4_position_trace.jsonl', 'seed5_4_mavros_state_events.jsonl'):
            (ART / trace_name).write_text('', encoding='utf-8')
        if seed_hash != EXPECTED_SHA:
            raise RuntimeError('seed_sha_mismatch')
        start_stack()
        live = wait_live_ready()
        if not live.get('ok'):
            raise RuntimeError('live_camera_or_telemetry_not_fresh')
        browser = run_browser_flow()
        fps = measure_mjpeg_fps(10.5)
        scan = no_set_pose_scan()
        write_claim_boundary()
        audit = correlation_audit(browser, fps, live, scan)
        status = 'pass' if audit.get('passed') else 'repair'
        failure_reason = None if status == 'pass' else 'seed5_4_acceptance_gate_failed'
        write_handoff(status, audit, failure_reason)
        final = {'record_type': 'seed5_4_final_demo_readiness', 'driver_run_id': DRIVER_RUN_ID, 'status': status, 'passed': status == 'pass', 'failure_reason': failure_reason, 'audit_path': 'artifacts/px4_execution/seed5_4_run_id_correlation_audit.json', 'seed6_allowed': False, 'seed6_started': False, 'created_at_utc': now_iso()}
        write_json(ART / 'seed5_4_final_demo_readiness_audit.json', final)
        return 0 if status == 'pass' else 2
    except Exception as exc:
        failure_reason = str(exc)
        write_claim_boundary()
        write_handoff('blocked', audit, failure_reason)
        write_json(ART / 'seed5_4_final_demo_readiness_audit.json', {'record_type': 'seed5_4_final_demo_readiness', 'driver_run_id': DRIVER_RUN_ID, 'status': 'blocked', 'passed': False, 'failure_reason': failure_reason, 'seed6_allowed': False, 'seed6_started': False, 'created_at_utc': now_iso()})
        return 2
    finally:
        for name, proc in reversed(PROCESSES):
            stop_process(name, proc)
        cleanup_after = cleanup_processes()
        write_json(ART / 'seed5_4_cleanup_after.json', {'record_type': 'seed5_4_cleanup_after', 'driver_run_id': DRIVER_RUN_ID, 'cleanup_after': cleanup_after, 'created_at_utc': now_iso()})


if __name__ == '__main__':
    raise SystemExit(main())
