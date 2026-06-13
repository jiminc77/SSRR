#!/usr/bin/env python3
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import time
from typing import Any
from urllib.request import urlopen
from urllib.parse import quote

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
ARTIFACT_DIR = PROJECT_ROOT / 'artifacts/px4_execution'
BASE_URL = 'http://127.0.0.1:8000'
CHROME_PORT = 9224
CHROME_PROFILE = '/tmp/seed5_3_final_freeze_chrome'


def utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def read_http_json(url: str) -> dict[str, Any]:
    with urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode('utf-8'))


class RawWebSocket:
    def __init__(self, ws_url: str) -> None:
        if not ws_url.startswith('ws://'):
            raise ValueError(ws_url)
        rest = ws_url[len('ws://'):]
        host_port, path = rest.split('/', 1)
        if ':' in host_port:
            host, port_s = host_port.rsplit(':', 1)
            port = int(port_s)
        else:
            host, port = host_port, 80
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.settimeout(30)
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        request = (
            f'GET /{path} HTTP/1.1\r\n'
            f'Host: {host_port}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        self.sock.sendall(request.encode('ascii'))
        raw = b''
        while b'\r\n\r\n' not in raw:
            raw += self.sock.recv(4096)
        if b' 101 ' not in raw.split(b'\r\n', 1)[0]:
            raise RuntimeError(raw[:300])

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass

    def _recvn(self, n: int) -> bytes:
        chunks = []
        remaining = n
        while remaining:
            chunk = self.sock.recv(remaining)
            if not chunk:
                raise ConnectionError('websocket closed')
            chunks.append(chunk)
            remaining -= len(chunk)
        return b''.join(chunks)

    def send_text(self, text: str) -> None:
        payload = text.encode('utf-8')
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < (1 << 16):
            header.append(0x80 | 126)
            header.extend(struct.pack('!H', length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack('!Q', length))
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def send_pong(self, payload: bytes) -> None:
        header = bytearray([0x8A])
        length = len(payload)
        header.append(0x80 | length)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def recv_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            b1, b2 = self._recvn(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack('!H', self._recvn(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', self._recvn(8))[0]
            mask = self._recvn(4) if masked else b''
            payload = self._recvn(length) if length else b''
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise ConnectionError('websocket close frame')
            if opcode == 0x9:
                self.send_pong(payload)
                continue
            if opcode in (0x1, 0x0):
                fragments.append(payload)
                if fin:
                    return b''.join(fragments).decode('utf-8')


class CDP:
    def __init__(self, ws_url: str) -> None:
        self.ws = RawWebSocket(ws_url)
        self.next_id = 0

    def close(self) -> None:
        self.ws.close()

    def cmd(self, method: str, params: dict[str, Any] | None = None, timeout_s: float = 30.0) -> dict[str, Any]:
        self.next_id += 1
        msg_id = self.next_id
        self.ws.send_text(json.dumps({'id': msg_id, 'method': method, 'params': params or {}}, separators=(',', ':')))
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            msg = json.loads(self.ws.recv_text())
            if msg.get('id') == msg_id:
                if 'error' in msg:
                    raise RuntimeError(f'{method} failed: {msg["error"]}')
                return msg.get('result', {})
        raise TimeoutError(method)

    def eval(self, expression: str, timeout_s: float = 30.0) -> Any:
        result = self.cmd('Runtime.evaluate', {
            'expression': expression,
            'awaitPromise': True,
            'returnByValue': True,
            'timeout': int(timeout_s * 1000),
        }, timeout_s=timeout_s + 5)
        if 'exceptionDetails' in result:
            raise RuntimeError(result['exceptionDetails'])
        value = result.get('result', {})
        return value.get('value')

    def screenshot(self, path: Path) -> str:
        result = self.cmd('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': True}, timeout_s=30)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(result['data']))
        return str(path.relative_to(PROJECT_ROOT))


def start_chrome() -> subprocess.Popen[Any]:
    subprocess.run(['pkill', '-f', f'remote-debugging-port={CHROME_PORT}'], check=False)
    subprocess.run(['rm', '-rf', CHROME_PROFILE], check=False)
    args = [
        'google-chrome', '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
        f'--remote-debugging-port={CHROME_PORT}', f'--user-data-dir={CHROME_PROFILE}', 'about:blank'
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            read_http_json(f'http://127.0.0.1:{CHROME_PORT}/json/version')
            return proc
        except Exception:
            time.sleep(0.2)
    raise TimeoutError('chrome did not expose CDP')


def connect_page() -> CDP:
    targets = read_http_json(f'http://127.0.0.1:{CHROME_PORT}/json')
    page = next((t for t in targets if t.get('type') == 'page'), None)
    if page is None:
        page = read_http_json(f'http://127.0.0.1:{CHROME_PORT}/json/new?{quote(BASE_URL)}')
    return CDP(page['webSocketDebuggerUrl'])


def wait_eval(cdp: CDP, expression: str, predicate=lambda x: bool(x), timeout_s: float = 30.0, interval: float = 0.5) -> Any:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            last = cdp.eval(expression, timeout_s=min(10.0, timeout_s))
            if predicate(last):
                return last
        except Exception as exc:
            last = repr(exc)
        time.sleep(interval)
    raise TimeoutError(f'wait_eval timeout: {expression[:120]} last={last!r}')


def rect_expr(selector: str) -> str:
    return f'''(() => {{
      const el = document.querySelector({json.dumps(selector)});
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {{left:r.left, top:r.top, right:r.right, bottom:r.bottom, width:r.width, height:r.height, text:el.textContent.trim()}};
    }})()'''


def intersects(a: dict[str, float] | None, b: dict[str, float] | None) -> bool:
    if not a or not b:
        return False
    return not (a['right'] <= b['left'] or b['right'] <= a['left'] or a['bottom'] <= b['top'] or b['bottom'] <= a['top'])


def inside(inner: dict[str, float] | None, outer: dict[str, float] | None, margin: float = 0.0) -> bool:
    if not inner or not outer:
        return False
    return inner['left'] >= outer['left'] + margin and inner['right'] <= outer['right'] - margin and inner['top'] >= outer['top'] + margin and inner['bottom'] <= outer['bottom'] - margin


def collect_visual_checks(cdp: CDP) -> dict[str, Any]:
    selectors = {
        'topbar': '.topbar',
        'status_strip': '.status-strip',
        'backend_dot': '#backend-dot',
        'status_copy': '.status-copy',
        'map_frame': '#incident-map',
        'map_legend': '.map-legend',
        'drone_marker': '.map-marker.drone',
        'map_frustum': '.map-frustum',
        'camera_hud': '.camera-hud',
        'camera_topic': '#camera-topic',
        'camera_age': '#camera-age',
        'current_preview': '.current-preview-section',
        'current_execution': '.current-execution-section',
        'previous_run': '.previous-run-details',
        'run_id_summary': '#run-id-summary',
        'mission_progress_summary': '#mission-progress-summary',
        'execution_semantics_summary': '#execution-semantics-summary',
        'selected_building': '.map-building.selected',
    }
    rects = {name: cdp.eval(rect_expr(sel)) for name, sel in selectors.items()}
    dot_text = cdp.eval('document.getElementById("backend-dot").textContent')
    heading_state = cdp.eval('window.seed53HeadingState || null')
    evidence_text = cdp.eval('''(() => {
      const byId = (id) => {
        const el = document.getElementById(id);
        return el ? {text: el.textContent.trim(), title: el.title || '', full: el.dataset.fullValue || ''} : null;
      };
      return {
        runId: byId('run-id-summary'),
        missionProgress: byId('mission-progress-summary'),
        executionSemantics: byId('execution-semantics-summary'),
        uploadedMission: byId('uploaded-mission-summary'),
        previousOpen: Boolean(document.querySelector('.previous-run-details') && document.querySelector('.previous-run-details').open)
      };
    })()''')
    map_label_state = cdp.eval('''(() => {
      const buildings = Array.from(document.querySelectorAll('.map-building'));
      return {
        selected: buildings.filter((el) => el.classList.contains('selected')).map((el) => ({
          id: el.dataset.entityId,
          label: el.dataset.label || '',
          title: el.title || '',
          afterDisplay: getComputedStyle(el, '::after').display,
          afterContent: getComputedStyle(el, '::after').content
        })),
        unselectedVisibleLabels: buildings.filter((el) => !el.classList.contains('selected')).filter((el) => getComputedStyle(el, '::after').display !== 'none').map((el) => el.dataset.entityId),
        markerTexts: Array.from(document.querySelectorAll('.map-marker')).map((el) => ({text: el.textContent.trim(), className: String(el.className || ''), title: el.title || ''})),
        riskMarkerRects: Array.from(document.querySelectorAll('.map-marker.hazard, .map-marker.target')).map((el) => {
          const r = el.getBoundingClientRect();
          return {left:r.left, top:r.top, right:r.right, bottom:r.bottom, text:el.textContent.trim(), className:String(el.className || '')};
        })
      };
    })()''')
    marker_overlaps = []
    risks = map_label_state.get('riskMarkerRects') or []
    for i, a in enumerate(risks):
        for b in risks[i + 1:]:
            if intersects(a, b):
                marker_overlaps.append({'a': a.get('className'), 'b': b.get('className'), 'a_text': a.get('text'), 'b_text': b.get('text')})
    element_hits = cdp.eval('''(() => {
      const names = ['#backend-dot', '.map-marker.drone', '.map-frustum', '#camera-topic', '#camera-age', '#run-id-summary'];
      const out = {};
      for (const sel of names) {
        const el = document.querySelector(sel);
        if (!el) { out[sel] = null; continue; }
        const r = el.getBoundingClientRect();
        const hit = document.elementFromPoint(Math.max(0, Math.min(window.innerWidth - 1, r.left + r.width / 2)), Math.max(0, Math.min(window.innerHeight - 1, r.top + r.height / 2)));
        out[sel] = hit ? {tag: hit.tagName, id: hit.id, className: String(hit.className || '')} : null;
      }
      return out;
    })()''')
    age = None
    if isinstance(heading_state, dict):
        age = heading_state.get('age_seconds')
    heading_fresh = bool(
        isinstance(heading_state, dict)
        and heading_state.get('fresh') is True
        and heading_state.get('source') == 'PX4 ATTITUDE.yaw'
        and isinstance(age, (int, float))
        and age < 2.0
    )
    frustum_visible_matches_heading = bool(
        (heading_fresh and rects['map_frustum'] is not None and inside(rects['map_frustum'], rects['map_frame'], margin=0))
        or ((not heading_fresh) and rects['map_frustum'] is None)
    )
    checks = {
        'backend_dot_has_no_text': dot_text == '',
        'backend_dot_not_overlapping_status_copy': not intersects(rects['backend_dot'], rects['status_copy']),
        'status_strip_inside_topbar': inside(rects['status_strip'], rects['topbar'], margin=-1),
        'map_legend_outside_map_frame': bool(rects['map_legend'] and rects['map_frame'] and rects['map_legend']['top'] >= rects['map_frame']['bottom'] - 1),
        'drone_marker_inside_map_frame': inside(rects['drone_marker'], rects['map_frame'], margin=2),
        'frustum_visible_only_for_fresh_attitude_heading': frustum_visible_matches_heading,
        'heading_source_is_fresh_px4_attitude': heading_fresh,
        'map_legend_not_overlapping_drone': not intersects(rects['map_legend'], rects['drone_marker']),
        'map_legend_not_overlapping_frustum': not intersects(rects['map_legend'], rects['map_frustum']),
        'camera_topic_not_overlapping_age': not intersects(rects['camera_topic'], rects['camera_age']),
        'run_id_is_summary_with_full_title': bool(evidence_text.get('runId') and len(evidence_text['runId']['text']) <= 22 and evidence_text['runId']['title'] and evidence_text['runId']['title'] == evidence_text['runId']['full']),
        'mission_progress_summary_hides_raw_tokens': bool(evidence_text.get('missionProgress') and 'MISSION_CURRENT' not in evidence_text['missionProgress']['text'] and 'ITEM_REACHED' not in evidence_text['missionProgress']['text']),
        'execution_semantics_summary_is_short': bool(evidence_text.get('executionSemantics') and len(evidence_text['executionSemantics']['text']) <= 72),
        'previous_run_collapsed_by_default': evidence_text.get('previousOpen') is False,
        'unselected_building_labels_hidden': map_label_state.get('unselectedVisibleLabels') == [],
        'selected_building_short_label': bool(map_label_state.get('selected') and len(map_label_state['selected'][0].get('label', '')) <= 3),
        'hazard_target_marker_text_short': all(len((item.get('text') or '').strip()) <= 1 for item in map_label_state.get('markerTexts') or [] if 'hazard' in item.get('className', '') or 'target' in item.get('className', '')),
        'hazard_target_marker_rects_do_not_overlap': marker_overlaps == [],
        'current_previous_sections_do_not_overlap': not intersects(rects['current_execution'], rects['previous_run']),
    }
    return {
        'rects': rects,
        'element_from_point_hits': element_hits,
        'heading_state': heading_state,
        'evidence_text': evidence_text,
        'map_label_state': map_label_state,
        'marker_overlap_pairs': marker_overlaps,
        'checks': checks,
        'all_passed': all(checks.values()),
    }

def main() -> int:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    proc = start_chrome()
    cdp = connect_page()
    try:
        cdp.cmd('Page.enable')
        cdp.cmd('Runtime.enable')
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False})
        cdp.cmd('Page.navigate', {'url': BASE_URL})
        wait_eval(cdp, 'document.readyState === "complete" && Boolean(document.querySelector(".map-building[data-entity-id=\\"bldg_school_wing\\"]"))', timeout_s=30)
        wait_eval(cdp, 'document.getElementById("camera-status").textContent.includes("Live") && document.getElementById("telemetry-status").textContent.includes("Live")', timeout_s=30)
        cdp.eval('document.querySelector(".map-building[data-entity-id=\\"bldg_school_wing\\"]").click()')
        wait_eval(cdp, 'window.seed53DemoState && window.seed53DemoState.selectedContext && window.seed53DemoState.selectedContext.building_id === "bldg_school_wing"', timeout_s=10)
        selected_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_final_freeze_selected_context.png')
        separation_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_final_freeze_current_previous_separation.png')
        cdp.eval('''(() => {
          const input = document.getElementById('command-input');
          input.value = 'check behind that building';
          input.dispatchEvent(new Event('input', {bubbles:true}));
          return true;
        })()''')
        cdp.eval('document.getElementById("parse-command").click()')
        wait_eval(cdp, 'document.getElementById("parser-status").textContent.includes("Parsed")', timeout_s=90)
        cdp.eval('document.getElementById("preview-command").click()')
        wait_eval(cdp, '!document.getElementById("approve-execute").disabled && document.getElementById("preview-waypoint-summary").textContent.includes("/")', timeout_s=90)
        preview_state = cdp.eval('''(() => ({
          selectedContext: window.seed53DemoState.selectedContext,
          runId: window.seed53DemoState.activePreviewRunId,
          parsed: document.getElementById('parsed-command-summary').textContent,
          contract: document.getElementById('contract-summary').textContent,
          preview: document.getElementById('preview-waypoint-summary').textContent,
          semantics: document.getElementById('execution-semantics-summary').textContent
        }))()''')
        cdp.eval('document.getElementById("approve-execute").click()')
        run_id = wait_eval(cdp, 'window.seed53DemoState && window.seed53DemoState.activeRunId', predicate=lambda x: isinstance(x, str) and len(x) > 10, timeout_s=15)
        final_status = None
        deadline = time.time() + 240
        while time.time() < deadline:
            final_status = read_http_json(f'{BASE_URL}/api/seed5_3/execution/status?run_id={run_id}')
            job_status = final_status.get('job_status')
            if job_status in {'succeeded', 'failed', 'succeeded_camera_roi_action'}:
                break
            time.sleep(5)
        if not final_status or final_status.get('job_status') not in {'succeeded', 'succeeded_camera_roi_action'}:
            raise RuntimeError({'run_id': run_id, 'final_status': final_status})
        wait_eval(cdp, 'document.getElementById("job-state-summary").textContent.includes("succeeded")', timeout_s=30)
        wait_eval(cdp, 'window.seed53HeadingState && window.seed53HeadingState.fresh === true && window.seed53HeadingState.source === "PX4 ATTITUDE.yaw" && window.seed53HeadingState.age_seconds < 2', timeout_s=30)
        desktop_checks = collect_visual_checks(cdp)
        desktop_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_final_freeze_final_desktop.png')
        heading_artifact = {
            'record_type': 'seed5_3_heading_frustum_source_artifact',
            'generated_at_utc': utc_now(),
            'run_id': run_id,
            'window_heading_state': cdp.eval('window.seed53HeadingState'),
            'coordinate_transform': cdp.eval('window.seed53CoordinateTransform'),
            'telemetry': read_http_json(f'{BASE_URL}/api/live/status').get('telemetry'),
            'velocity_used_for_heading': False,
            'screenshot_path': desktop_screenshot,
        }
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 390, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': True})
        time.sleep(0.5)
        wait_eval(cdp, 'window.seed53HeadingState && window.seed53HeadingState.fresh === true && window.seed53HeadingState.source === "PX4 ATTITUDE.yaw" && window.seed53HeadingState.age_seconds < 2', timeout_s=30)
        narrow_checks = collect_visual_checks(cdp)
        narrow_screenshot = cdp.screenshot(ARTIFACT_DIR / 'seed5_3_final_freeze_final_narrow.png')
        status = read_http_json(f'{BASE_URL}/api/seed5_3/execution/status?run_id={run_id}')
        relation = (status.get('execution_run') or {}).get('preview_uploaded_mission_relation') or {}
        relation_artifact = {
            'record_type': 'seed5_3_final_freeze_preview_uploaded_relation_artifact',
            'generated_at_utc': utc_now(),
            'run_id': run_id,
            'relation': relation,
            'execution_artifact_path': status.get('execution_artifact_path'),
            'ui_semantics_text': cdp.eval('document.getElementById("execution-semantics-summary").textContent'),
            'ui_uploaded_mission_text': cdp.eval('document.getElementById("uploaded-mission-summary").textContent'),
            'ui_preview_waypoint_text': cdp.eval('document.getElementById("preview-waypoint-summary").textContent'),
        }
        visual_artifact = {
            'record_type': 'seed5_3_final_freeze_visual_overlap_qa',
            'generated_at_utc': utc_now(),
            'run_id': run_id,
            'method': 'Chrome screenshot-backed bounding boxes plus elementFromPoint hit testing for named overlap risks.',
            'desktop_screenshot_path': desktop_screenshot,
            'narrow_screenshot_path': narrow_screenshot,
            'selected_context_screenshot_path': selected_screenshot,
            'current_previous_separation_screenshot_path': separation_screenshot,
            'desktop': desktop_checks,
            'narrow': narrow_checks,
            'all_passed': bool(desktop_checks['all_passed'] and narrow_checks['all_passed']),
        }
        audit = {
            'record_type': 'seed5_3_final_freeze_audit',
            'generated_at_utc': utc_now(),
            'run_id': run_id,
            'selected_context': cdp.eval('window.seed53DemoState.selectedContext'),
            'preview_state': preview_state,
            'final_status_summary': {
                'job_status': status.get('job_status'),
                'upload_ack': ((status.get('execution_run') or {}).get('mavlink_upload_ack') or {}).get('accepted'),
                'start_ack': ((status.get('execution_run') or {}).get('mission_start_ack') or {}).get('accepted'),
                'mission_progress_requirement_satisfied': (status.get('execution_run') or {}).get('mission_progress_requirement_satisfied'),
                'mission_progress_evidence': (status.get('execution_run') or {}).get('mission_progress_evidence'),
                'mission_mode_evidence': (status.get('execution_run') or {}).get('mission_mode_evidence'),
                'target_distance_m': (status.get('execution_run') or {}).get('min_distance_to_target_m'),
                'rtl_completed': (status.get('execution_run') or {}).get('rtl_completed'),
                'success': (status.get('execution_run') or {}).get('success'),
                'heartbeat_auto_mission_observed': bool(((status.get('execution_run') or {}).get('mission_progress_evidence') or {}).get('auto_mission_mode_observed') or ((status.get('execution_run') or {}).get('mission_progress_evidence') or {}).get('mission_mode_observed')),
                'evidence_downgrade': ((status.get('execution_run') or {}).get('mission_mode_evidence') or {}).get('downgrade_reason'),
            },
            'screenshots': {
                'selected_context': selected_screenshot,
                'current_previous_separation': separation_screenshot,
                'final_desktop': desktop_screenshot,
                'final_narrow': narrow_screenshot,
            },
            'visual_overlap_qa_path': 'artifacts/px4_execution/seed5_3_final_freeze_visual_overlap_qa.json',
            'heading_source_artifact_path': 'artifacts/px4_execution/seed5_3_final_freeze_heading_frustum_source.json',
            'preview_uploaded_relation_artifact_path': 'artifacts/px4_execution/seed5_3_final_freeze_preview_uploaded_relation.json',
        }
        write_json(ARTIFACT_DIR / 'seed5_3_final_freeze_execution_status.json', status)
        write_json(ARTIFACT_DIR / 'seed5_3_final_freeze_heading_frustum_source.json', heading_artifact)
        write_json(ARTIFACT_DIR / 'seed5_3_final_freeze_preview_uploaded_relation.json', relation_artifact)
        write_json(ARTIFACT_DIR / 'seed5_3_final_freeze_visual_overlap_qa.json', visual_artifact)
        write_json(ARTIFACT_DIR / 'seed5_3_final_freeze_audit.json', audit)
        print(json.dumps({'ok': True, 'run_id': run_id, 'audit_path': str((ARTIFACT_DIR / 'seed5_3_final_freeze_audit.json').relative_to(PROJECT_ROOT)), 'visual_all_passed': visual_artifact['all_passed'], 'mission_progress_requirement_satisfied': audit['final_status_summary']['mission_progress_requirement_satisfied']}, indent=2, sort_keys=True))
        return 0
    finally:
        cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == '__main__':
    raise SystemExit(main())
