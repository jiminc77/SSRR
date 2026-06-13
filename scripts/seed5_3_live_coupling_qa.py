#!/usr/bin/env python3
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any
from PIL import Image, ImageChops, ImageStat

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.seed5_3_final_freeze_qa import (
    ARTIFACT_DIR,
    BASE_URL,
    connect_page,
    read_http_json,
    start_chrome,
    wait_eval,
    write_json,
)

COMMAND_TEXT = 'check behind that building'
SELECTED_BUILDING_ID = 'bldg_school_wing'
BRIDGE_LOG = ARTIFACT_DIR / 'seed5_1_live_bridge.log'


LIVE_CAMERA_FRAME = ARTIFACT_DIR / 'seed5_1_live_camera_latest.png'
VISIBLE_BEFORE_CAMERA = ARTIFACT_DIR / 'seed5_3_visible_view_before_camera.png'
VISIBLE_AFTER_CAMERA = ARTIFACT_DIR / 'seed5_3_visible_view_after_camera.png'
VISIBLE_AFTER_SCREENSHOT = ARTIFACT_DIR / 'seed5_3_visible_view_after_motion.png'


def copy_camera_frame(path: Path) -> str | None:
    if not LIVE_CAMERA_FRAME.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(LIVE_CAMERA_FRAME, path)
    return str(path.relative_to(PROJECT_ROOT))


def camera_perceptual_difference(before: Path, after: Path) -> dict[str, Any]:
    if not before.exists() or not after.exists():
        return {'available': False, 'mean_abs_diff': None, 'rms_diff': None, 'passed': False}
    im1 = Image.open(before).convert('RGB').resize((160, 120))
    im2 = Image.open(after).convert('RGB').resize((160, 120))
    diff = ImageChops.difference(im1, im2)
    stat = ImageStat.Stat(diff)
    mean_abs = sum(stat.mean) / len(stat.mean)
    rms = (sum(v * v for v in stat.rms) / len(stat.rms)) ** 0.5
    return {
        'available': True,
        'mean_abs_diff': round(mean_abs, 3),
        'rms_diff': round(rms, 3),
        'threshold_mean_abs_diff': 3.0,
        'passed': mean_abs >= 3.0,
    }


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def pids_for_bridge() -> list[int]:
    completed = subprocess.run(['pgrep', '-f', '[p]ython3 scripts/seed5_1_live_bridge.py'], check=False, capture_output=True, text=True, timeout=3)
    return [int(line) for line in completed.stdout.splitlines() if line.strip().isdigit()]


def stop_bridge() -> None:
    subprocess.run(['pkill', '-f', '[p]ython3 scripts/seed5_1_live_bridge.py'], check=False, timeout=5)


def start_bridge() -> None:
    if pids_for_bridge():
        return
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    log = BRIDGE_LOG.open('ab')
    subprocess.Popen(
        ['python3', 'scripts/seed5_1_live_bridge.py', '--camera-interval', '0.5'],
        cwd=PROJECT_ROOT,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
        start_new_session=True,
    )


def wait_live_status(predicate, timeout_s: float, label: str) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    last: dict[str, Any] | None = None
    while time.time() < deadline:
        try:
            last = read_http_json(f'{BASE_URL}/api/live/status')
            if predicate(last):
                return last
        except Exception as exc:
            last = {'error': repr(exc)}
        time.sleep(0.5)
    raise TimeoutError({'label': label, 'last': last})


def wait_fresh_streams(timeout_s: float = 45.0) -> dict[str, Any]:
    return wait_live_status(
        lambda payload: bool(
            payload.get('ok')
            and (payload.get('live_bridge_process') or {}).get('running')
            and ((payload.get('camera') or {}).get('last_update_age_seconds') or 99) <= 2.0
            and ((payload.get('telemetry') or {}).get('last_update_age_seconds') or 99) <= 1.0
        ),
        timeout_s,
        'fresh camera+telemetry streams',
    )


def dist3(a: dict[str, Any] | None, b: dict[str, Any] | None) -> float | None:
    if not a or not b:
        return None
    try:
        return math.sqrt((float(a['x']) - float(b['x'])) ** 2 + (float(a['y']) - float(b['y'])) ** 2 + (float(a.get('z', 0.0)) - float(b.get('z', 0.0))) ** 2)
    except Exception:
        return None


def rect_center_delta(a: dict[str, Any] | None, b: dict[str, Any] | None) -> float | None:
    if not a or not b:
        return None
    try:
        ax = float(a['left']) + float(a['width']) / 2.0
        ay = float(a['top']) + float(a['height']) / 2.0
        bx = float(b['left']) + float(b['width']) / 2.0
        by = float(b['top']) + float(b['height']) / 2.0
        return math.hypot(ax - bx, ay - by)
    except Exception:
        return None


def ui_state(cdp) -> dict[str, Any]:
    return cdp.eval('''(() => {
      const rect = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {left:r.left, top:r.top, width:r.width, height:r.height, right:r.right, bottom:r.bottom, text:el.textContent.trim(), transform:getComputedStyle(el).transform};
      };
      const text = (id) => {
        const el = document.getElementById(id);
        return el ? el.textContent.trim() : null;
      };
      const hidden = (id) => {
        const el = document.getElementById(id);
        if (!el) return true;
        const closedDetails = el.closest('details:not([open])');
        if (closedDetails) return true;
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return el.offsetParent === null || style.visibility === 'hidden' || style.display === 'none' || r.width === 0 || r.height === 0;
      };
      return {
        cameraStatus: text('camera-status'),
        telemetryStatus: text('telemetry-status'),
        bridgeStatus: text('bridge-status'),
        backendStatus: text('backend-status'),
        selectedBuilding: text('selected-building'),
        runIdSummary: text('run-id-summary'),
        cameraAge: text('camera-age'),
        telemetryAge: text('telemetry-age'),
        headingState: window.seed53HeadingState || null,
        demoState: window.seed53DemoState || null,
        markerRect: rect('.map-marker.drone'),
        frustumRect: rect('.map-frustum'),
        selectedBuildingRect: rect('.map-building.selected'),
        detailsOpen: Array.from(document.querySelectorAll('details')).map((el) => ({className:String(el.className || ''), open:el.open, summary:el.querySelector('summary') ? el.querySelector('summary').textContent.trim() : ''})),
        remoteRootHidden: hidden('remote-root'),
        waypointTableHidden: hidden('preview-waypoints-body'),
        rawJsonHidden: hidden('parser-output'),
        relationHidden: hidden('execution-semantics-summary')
      };
    })()''')


def compact_live_sample(run_id: str, cdp) -> dict[str, Any]:
    try:
        status = cdp.eval('window.seed53PollLiveNow ? window.seed53PollLiveNow() : fetch("/api/live/status").then((r) => r.json())', timeout_s=10)
    except Exception:
        status = read_http_json(f'{BASE_URL}/api/live/status')
    camera = status.get('camera') or {}
    telemetry = status.get('telemetry') or {}
    return {
        'run_id': run_id,
        'timestamp_utc': utc_now(),
        'api_ok': status.get('ok'),
        'bridge_running': (status.get('live_bridge_process') or {}).get('running'),
        'camera': {
            'status': camera.get('status'),
            'age_seconds': camera.get('last_update_age_seconds'),
            'frame_sequence': camera.get('frame_sequence'),
            'frame_sha256': camera.get('frame_sha256'),
        },
        'telemetry': {
            'status': telemetry.get('status'),
            'age_seconds': telemetry.get('last_update_age_seconds'),
            'world_position_enu_m': telemetry.get('world_position_enu_m'),
            'heading_yaw_deg': telemetry.get('heading_yaw_deg'),
            'heading_age_seconds': telemetry.get('attitude_update_age_seconds') or telemetry.get('heading_age_seconds'),
            'heading_source': telemetry.get('heading_source'),
        },
        'ui': ui_state(cdp),
    }


def main() -> int:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    stale_probe: dict[str, Any] = {'performed': False}
    proc = None
    cdp = None
    samples: list[dict[str, Any]] = []
    run_id = None
    try:
        stop_bridge()
        time.sleep(2.4)
        stale_status = read_http_json(f'{BASE_URL}/api/live/status')
        proc = start_chrome()
        cdp = connect_page()
        cdp.cmd('Page.enable')
        cdp.cmd('Runtime.enable')
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False})
        cdp.cmd('Page.navigate', {'url': BASE_URL})
        wait_eval(cdp, 'document.readyState === "complete"', timeout_s=30)
        time.sleep(2.0)
        wait_eval(cdp, '!document.getElementById("camera-status").textContent.includes("Live") && !document.getElementById("telemetry-status").textContent.includes("Live")', timeout_s=15)
        stale_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_live_coupling_stale.png')
        stale_ui_state = ui_state(cdp)
        stale_probe = {
            'performed': True,
            'status': stale_status,
            'ui_state': stale_ui_state,
            'screenshot_path': stale_screenshot,
            'passed': bool(
                not stale_status.get('ok')
                and not (stale_status.get('live_bridge_process') or {}).get('running')
                and stale_status.get('camera', {}).get('status') != 'live'
                and stale_status.get('telemetry', {}).get('status') != 'live'
                and stale_ui_state.get('cameraStatus') != 'Live'
                and stale_ui_state.get('telemetryStatus') != 'Live'
            ),
        }

        start_bridge()
        fresh_status = wait_fresh_streams()
        cdp.cmd('Page.navigate', {'url': BASE_URL})
        wait_eval(cdp, 'document.readyState === "complete" && Boolean(document.querySelector(".map-building[data-entity-id=\\"bldg_school_wing\\"]"))', timeout_s=30)
        wait_eval(cdp, 'document.getElementById("camera-status").textContent === "Live" && document.getElementById("telemetry-status").textContent === "Live"', timeout_s=45)
        cdp.eval('document.querySelector(".map-building[data-entity-id=\\"bldg_school_wing\\"]").click()')
        wait_eval(cdp, 'window.seed53DemoState && window.seed53DemoState.selectedContext && window.seed53DemoState.selectedContext.building_id === "bldg_school_wing"', timeout_s=10)
        cdp.eval('''(() => {
          const input = document.getElementById('command-input');
          input.value = 'check behind that building';
          input.dispatchEvent(new Event('input', {bubbles:true}));
          return true;
        })()''')
        cdp.eval('document.getElementById("parse-command").click()')
        wait_eval(cdp, 'document.getElementById("parser-status").textContent.includes("Parsed")', timeout_s=90)
        cdp.eval('document.getElementById("preview-command").click()')
        wait_eval(cdp, '!document.getElementById("approve-execute").disabled', timeout_s=90)
        before_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_live_coupling_before.png')
        before_camera_path = copy_camera_frame(VISIBLE_BEFORE_CAMERA)
        before_preview_state = ui_state(cdp)
        cdp.eval('document.getElementById("approve-execute").click()')
        run_id = wait_eval(cdp, 'window.seed53DemoState && window.seed53DemoState.activeRunId', predicate=lambda x: isinstance(x, str) and len(x) > 10, timeout_s=90)
        samples.append(compact_live_sample(run_id, cdp))
        final_status = None
        after_motion_camera_path = None
        after_motion_screenshot = None
        baseline_position = (samples[-1].get('telemetry') or {}).get('world_position_enu_m')
        baseline_yaw = (samples[-1].get('telemetry') or {}).get('heading_yaw_deg')
        deadline = time.time() + 320
        while time.time() < deadline:
            try:
                sample = compact_live_sample(run_id, cdp)
                samples.append(sample)
                pos = (sample.get('telemetry') or {}).get('world_position_enu_m')
                yaw = (sample.get('telemetry') or {}).get('heading_yaw_deg')
                position_delta_now = dist3(baseline_position, pos) if isinstance(pos, dict) else 0.0
                yaw_delta_now = abs(float(yaw) - float(baseline_yaw)) if isinstance(yaw, (int, float)) and isinstance(baseline_yaw, (int, float)) else 0.0
                if after_motion_camera_path is None and sample.get('api_ok') and (position_delta_now >= 3.0 or yaw_delta_now >= 20.0):
                    after_motion_camera_path = copy_camera_frame(VISIBLE_AFTER_CAMERA)
                    after_motion_screenshot = cdp.screenshot(VISIBLE_AFTER_SCREENSHOT)
                final_status = read_http_json(f'{BASE_URL}/api/seed5_3/execution/status?run_id={run_id}')
                if final_status.get('job_status') in {'succeeded', 'failed', 'succeeded_camera_roi_action'}:
                    break
            except Exception:
                pass
            time.sleep(2.0)
        if not final_status or final_status.get('job_status') not in {'succeeded', 'succeeded_camera_roi_action'}:
            raise RuntimeError({'run_id': run_id, 'final_status': final_status})
        wait_eval(cdp, 'document.getElementById("job-state-summary").textContent.includes("succeeded")', timeout_s=30)
        samples.append(compact_live_sample(run_id, cdp))
        if after_motion_camera_path is None:
            after_motion_camera_path = copy_camera_frame(VISIBLE_AFTER_CAMERA)
            after_motion_screenshot = cdp.screenshot(VISIBLE_AFTER_SCREENSHOT)
        after_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_live_coupling_after.png')
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 390, 'height': 1120, 'deviceScaleFactor': 1, 'mobile': True})
        time.sleep(0.7)
        narrow_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_live_coupling_simplified_narrow.png')

        fresh_samples = [s for s in samples if s.get('api_ok') and s.get('camera', {}).get('status') == 'live' and s.get('telemetry', {}).get('status') == 'live']
        camera_hashes = [s.get('camera', {}).get('frame_sha256') for s in fresh_samples if s.get('camera', {}).get('frame_sha256')]
        camera_sequences = [s.get('camera', {}).get('frame_sequence') for s in fresh_samples if isinstance(s.get('camera', {}).get('frame_sequence'), int)]
        positions = [s.get('telemetry', {}).get('world_position_enu_m') for s in fresh_samples if isinstance(s.get('telemetry', {}).get('world_position_enu_m'), dict)]
        headings = [s.get('telemetry', {}).get('heading_yaw_deg') for s in fresh_samples if isinstance(s.get('telemetry', {}).get('heading_yaw_deg'), (int, float))]
        marker_rects = [s.get('ui', {}).get('markerRect') for s in fresh_samples if isinstance(s.get('ui', {}).get('markerRect'), dict)]
        frustum_transforms = [((s.get('ui', {}).get('frustumRect') or {}).get('transform')) for s in fresh_samples if s.get('ui', {}).get('frustumRect')]
        max_position_delta = 0.0
        for pos in positions[1:]:
            delta = dist3(positions[0], pos)
            if isinstance(delta, (int, float)):
                max_position_delta = max(max_position_delta, delta)
        max_marker_delta_px = 0.0
        for rect in marker_rects[1:]:
            delta = rect_center_delta(marker_rects[0], rect)
            if isinstance(delta, (int, float)):
                max_marker_delta_px = max(max_marker_delta_px, delta)
        yaw_delta = max(headings) - min(headings) if headings else 0.0
        camera_diff = camera_perceptual_difference(VISIBLE_BEFORE_CAMERA, VISIBLE_AFTER_CAMERA)
        final_ui_state = ui_state(cdp)
        details_state = final_ui_state.get('detailsOpen') or []
        simplification_checks = {
            'remote_root_collapsed': bool(final_ui_state.get('remoteRootHidden')),
            'waypoint_table_collapsed': bool(final_ui_state.get('waypointTableHidden')),
            'raw_json_collapsed': bool(final_ui_state.get('rawJsonHidden')),
            'mission_relation_collapsed': bool(final_ui_state.get('relationHidden')),
            'debug_details_closed': all(not item.get('open') for item in details_state),
        }
        stale_samples_do_not_display_live = all(
            sample.get('api_ok')
            or (sample.get('ui', {}).get('cameraStatus') != 'Live' or sample.get('ui', {}).get('telemetryStatus') != 'Live')
            for sample in samples
        )
        coupling_checks = {
            'same_run_id_on_all_samples': all(sample.get('run_id') == run_id for sample in samples),
            'fresh_coupled_sample_count': len(fresh_samples) >= 3,
            'camera_sequence_or_hash_changed': (len(set(camera_hashes)) > 1) or (camera_sequences and max(camera_sequences) > min(camera_sequences)),
            'telemetry_position_or_yaw_changed': max_position_delta >= 0.05 or abs(yaw_delta) >= 1.0,
            'map_marker_or_frustum_changed': max_marker_delta_px >= 1.0 or len(set(filter(None, frustum_transforms))) > 1,
            'visible_pose_or_yaw_threshold': max_position_delta >= 3.0 or abs(yaw_delta) >= 20.0,
            'camera_perceptual_difference_passed': bool(camera_diff.get('passed')),
            'stale_samples_do_not_display_live': stale_samples_do_not_display_live,
        }
        run = (final_status or {}).get('execution_run') or {}
        readiness = {
            'seed5_4_ready_from_seed5_3_live_coupling': bool(stale_probe.get('passed') and all(coupling_checks.values()) and all(simplification_checks.values()) and final_status.get('job_status') == 'succeeded'),
            'remaining_seed5_3_caveat': 'Approval path collects PX4 arm/upload/start evidence and uses PX4 OFFBOARD local setpoints for selected-building visible camera/map motion; uploaded mission items are ACK evidence, not the full disaster-world preview waypoint.',
            'seed5_4_scope_note': 'Seed 5.4 may package this demo evidence after user acceptance; no Seed 5.4 or Seed 6 work was performed here.',
        }
        artifact = {
            'record_type': 'seed5_3_live_coupling_qa',
            'generated_at_utc': utc_now(),
            'run_id': run_id,
            'command_text': COMMAND_TEXT,
            'selected_building_id': SELECTED_BUILDING_ID,
            'freshness_thresholds_seconds': {'camera': 2.0, 'telemetry': 1.0},
            'bridge_pids_after_repair': pids_for_bridge(),
            'stale_probe': stale_probe,
            'fresh_status_after_bridge_restart': fresh_status,
            'before_preview_ui_state': before_preview_state,
            'samples': samples,
            'sample_count': len(samples),
            'coupling_metrics': {
                'camera_hash_count': len(set(camera_hashes)),
                'camera_sequence_min': min(camera_sequences) if camera_sequences else None,
                'camera_sequence_max': max(camera_sequences) if camera_sequences else None,
                'max_position_delta_m': round(max_position_delta, 4),
                'yaw_delta_deg': round(abs(yaw_delta), 4),
                'max_map_marker_delta_px': round(max_marker_delta_px, 3),
                'frustum_transform_count': len(set(filter(None, frustum_transforms))),
                'fresh_coupled_sample_count': len(fresh_samples),
                'visible_motion_thresholds': {'position_delta_m': 3.0, 'yaw_delta_deg': 20.0},
                'camera_perceptual_difference': camera_diff,
            },
            'coupling_checks': coupling_checks,
            'simplification_checks': simplification_checks,
            'execution_summary': {
                'job_status': final_status.get('job_status'),
                'upload_ack': (run.get('mavlink_upload_ack') or {}).get('accepted'),
                'start_ack': (run.get('mission_start_ack') or {}).get('accepted'),
                'target_distance_m': run.get('min_distance_to_target_m'),
                'rtl_completed': run.get('rtl_completed'),
                'mission_mode_evidence': run.get('mission_mode_evidence'),
            },
            'screenshots': {
                'stale': stale_screenshot,
                'before': before_screenshot,
                'after_motion': after_motion_screenshot,
                'after': after_screenshot,
                'narrow': narrow_screenshot,
            },
            'camera_frame_screenshots': {
                'before_camera_frame': before_camera_path,
                'after_motion_camera_frame': after_motion_camera_path,
            },
            'final_readiness_audit': readiness,
            'all_passed': bool(stale_probe.get('passed') and all(coupling_checks.values()) and all(simplification_checks.values())),
        }
        write_json(ARTIFACT_DIR / 'seed5_3_live_coupling_qa.json', artifact)
        print(json.dumps({
            'ok': artifact['all_passed'],
            'run_id': run_id,
            'artifact_path': str((ARTIFACT_DIR / 'seed5_3_live_coupling_qa.json').relative_to(PROJECT_ROOT)),
            'stale_probe_passed': stale_probe.get('passed'),
            'coupling_checks': coupling_checks,
            'simplification_checks': simplification_checks,
            'readiness': readiness,
        }, indent=2, sort_keys=True))
        return 0 if artifact['all_passed'] else 2
    finally:
        start_bridge()
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == '__main__':
    raise SystemExit(main())
