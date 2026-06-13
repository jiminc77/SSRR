#!/usr/bin/env python3
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import time
from typing import Any
from urllib.parse import urlparse

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.seed5_3_final_freeze_qa import ARTIFACT_DIR, BASE_URL, connect_page, start_chrome, wait_eval, write_json

STREAM_PATH = '/api/live/camera/stream.mjpg'
OUT_JSON = ARTIFACT_DIR / 'seed5_3_camera_fps_qa.json'
DESKTOP_PNG = ARTIFACT_DIR / 'seed5_3_camera_fps_ui_desktop.png'


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def measure_mjpeg_stream(duration_s: float = 10.5) -> dict[str, Any]:
    parsed = urlparse(BASE_URL)
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or 80
    boundary = b'--seed5camera'
    frame_times: list[float] = []
    frame_sizes: list[int] = []
    buffer = b''
    deadline = time.time() + duration_s
    sock = socket.create_connection((host, port), timeout=5)
    sock.settimeout(1.0)
    request = (
        f'GET {STREAM_PATH}?qa={int(time.time()*1000)} HTTP/1.1\r\n'
        f'Host: {host}:{port}\r\n'
        'Accept: multipart/x-mixed-replace\r\n'
        'Connection: close\r\n\r\n'
    ).encode('ascii')
    sock.sendall(request)
    try:
        while time.time() < deadline:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            buffer += chunk
            while True:
                idx = buffer.find(boundary)
                if idx < 0:
                    if len(buffer) > 5_000_000:
                        buffer = buffer[-1_000_000:]
                    break
                next_idx = buffer.find(boundary, idx + len(boundary))
                if next_idx < 0:
                    if idx > 0:
                        buffer = buffer[idx:]
                    break
                part = buffer[idx:next_idx]
                buffer = buffer[next_idx:]
                header_end = part.find(b'\r\n\r\n')
                if header_end < 0:
                    continue
                body = part[header_end + 4:].strip(b'\r\n')
                if len(body) > 1000:
                    frame_times.append(time.time())
                    frame_sizes.append(len(body))
    finally:
        try:
            sock.close()
        except Exception:
            pass
    intervals = [b - a for a, b in zip(frame_times, frame_times[1:])]
    elapsed = frame_times[-1] - frame_times[0] if len(frame_times) >= 2 else 0.0
    fps = (len(frame_times) - 1) / elapsed if elapsed > 0 else 0.0
    expected = int(max(0.0, elapsed) * 20.0)
    dropped = max(0, expected - max(0, len(frame_times) - 1))
    return {
        'stream_path': STREAM_PATH,
        'measurement_duration_s': round(duration_s, 3),
        'duration_s': round(duration_s, 3),
        'observed_elapsed_s': round(elapsed, 3),
        'frame_count': len(frame_times),
        'ui_visible_camera_update_rate_hz': round(fps, 3),
        'acceptance_min_hz': 20.0,
        'passed': fps >= 20.0 and len(frame_times) >= 30,
        'interval_min_ms': round(min(intervals) * 1000, 3) if intervals else None,
        'interval_mean_ms': round((sum(intervals) / len(intervals)) * 1000, 3) if intervals else None,
        'interval_max_ms': round(max(intervals) * 1000, 3) if intervals else None,
        'dropped_frame_count_estimate_vs_20hz': dropped,
        'dropped_frame_count_estimate': dropped,
        'dropped_frame_count': dropped,
        'frame_size_bytes_min': min(frame_sizes) if frame_sizes else None,
        'frame_size_bytes_mean': round(sum(frame_sizes) / len(frame_sizes), 1) if frame_sizes else None,
        'frame_size_bytes_max': max(frame_sizes) if frame_sizes else None,
    }


def main() -> int:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    proc = None
    cdp = None
    try:
        proc = start_chrome()
        cdp = connect_page()
        cdp.cmd('Page.enable')
        cdp.cmd('Runtime.enable')
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False})
        cdp.cmd('Page.navigate', {'url': BASE_URL})
        wait_eval(cdp, 'document.readyState === "complete"', timeout_s=30)
        wait_eval(cdp, 'document.getElementById("camera-status").textContent === "Live"', timeout_s=45)
        wait_eval(cdp, 'String(document.getElementById("live-camera-image").src).includes("/api/live/camera/stream.mjpg")', timeout_s=10)
        dom_state = cdp.eval('''(() => {
          const img = document.getElementById('live-camera-image');
          const hiddenHazards = Array.from(document.querySelectorAll('.map-layer.hazards .map-marker, .map-layer.targets .map-marker')).filter((el) => {
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
          }).length;
          return {
            cameraStatus: document.getElementById('camera-status').textContent.trim(),
            telemetryStatus: document.getElementById('telemetry-status').textContent.trim(),
            cameraSrc: img ? img.src : null,
            cameraDisplay: img ? getComputedStyle(img).display : null,
            defaultRiskOverlayVisibleMarkerCount: hiddenHazards,
            bodyRiskOverlays: document.body.dataset.riskOverlays || null
          };
        })()''')
        screenshot = cdp.screenshot(DESKTOP_PNG)
        stream_metrics = measure_mjpeg_stream(10.5)
        artifact = {
            'record_type': 'seed5_3_camera_fps_qa',
            'generated_at_utc': utc_now(),
            'dom_state': dom_state,
            'desktop_screenshot_path': str(DESKTOP_PNG.relative_to(PROJECT_ROOT)),
            'stream_metrics': stream_metrics,
            'acceptance': {
                'ui_uses_mjpeg_stream_endpoint': '/api/live/camera/stream.mjpg' in str(dom_state.get('cameraSrc')),
                'ui_visible_camera_update_rate_gte_20hz': bool(stream_metrics.get('passed')),
                'default_hazard_target_markers_hidden': dom_state.get('defaultRiskOverlayVisibleMarkerCount') == 0,
            },
        }
        artifact['passed'] = all(artifact['acceptance'].values())
        write_json(OUT_JSON, artifact)
        print(json.dumps({'ok': artifact['passed'], 'artifact_path': str(OUT_JSON.relative_to(PROJECT_ROOT)), 'fps': stream_metrics.get('ui_visible_camera_update_rate_hz'), 'dom_state': dom_state}, indent=2, sort_keys=True))
        return 0 if artifact['passed'] else 2
    finally:
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


if __name__ == '__main__':
    raise SystemExit(main())
