#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

PROJECT_ROOT = Path('/home/jimin/Codex/Project-2')
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
ARTIFACT_DIR = PROJECT_ROOT / 'artifacts/px4_execution'
DESKTOP_PNG = ARTIFACT_DIR / 'seed5_3_ui_polish_freeze_desktop.png'
NARROW_PNG = ARTIFACT_DIR / 'seed5_3_ui_polish_freeze_narrow.png'
AUDIT_JSON = ARTIFACT_DIR / 'seed5_3_ui_polish_freeze_audit.json'

from scripts.seed5_3_final_freeze_qa import (  # noqa: E402
    BASE_URL,
    connect_page,
    read_http_json,
    start_chrome,
    utc_now,
    wait_eval,
    write_json,
)

SUPPORTED_COMMANDS = [
    'check behind that building',
    'zoom in on that area',
    'scan around this building',
    'return home',
]


def collect_polish_state(cdp, viewport_name: str) -> dict[str, Any]:
    state = cdp.eval(r'''(() => {
      const rect = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {left:r.left, top:r.top, right:r.right, bottom:r.bottom, width:r.width, height:r.height, text:el.textContent.trim()};
      };
      const intersects = (a, b) => !!(a && b && !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
      };
      const sectionMetrics = (selector) => {
        const section = document.querySelector(selector);
        const cards = section ? Array.from(section.querySelectorAll('.summary-grid > div')) : [];
        const cardRows = cards.map((card) => {
          const r = card.getBoundingClientRect();
          const dt = card.querySelector('dt');
          const dd = card.querySelector('dd');
          const dts = dt ? getComputedStyle(dt) : null;
          const dds = dd ? getComputedStyle(dd) : null;
          return {
            label: dt ? dt.textContent.trim() : '',
            value: dd ? dd.textContent.trim() : '',
            card_width: Math.round(r.width * 10) / 10,
            card_height: Math.round(r.height * 10) / 10,
            label_overflows: dt ? dt.scrollWidth > dt.clientWidth + 1 : false,
            value_overflows_vertically: dd ? dd.scrollHeight > dd.clientHeight + 2 : false,
            value_style: dds ? {whiteSpace: dds.whiteSpace, overflow: dds.overflow, textOverflow: dds.textOverflow} : null,
            label_style: dts ? {whiteSpace: dts.whiteSpace} : null,
          };
        });
        const widths = cardRows.map((item) => item.card_width);
        const maxWidthSpread = widths.length ? Math.max(...widths) - Math.min(...widths) : null;
        return {
          card_count: cards.length,
          cards: cardRows,
          width_spread_px: maxWidthSpread,
          all_labels_fit: cardRows.every((item) => !item.label_overflows),
          all_values_single_line_or_ellipsis: cardRows.every((item) => item.value_style && item.value_style.whiteSpace === 'nowrap' && item.value_style.overflow !== 'visible' && item.value_style.textOverflow === 'ellipsis'),
          no_vertical_value_overflow: cardRows.every((item) => !item.value_overflows_vertically),
        };
      };
      const visibleRiskMarkers = Array.from(document.querySelectorAll('.map-layer.hazards .map-marker, .map-layer.targets .map-marker')).filter(visible);
      const hint = document.getElementById('supported-commands');
      const input = document.getElementById('command-input');
      const summaryTexts = {};
      ['run-id-summary','execution-mode-summary','mission-progress-summary','telemetry-source','job-state-summary','parsed-command-summary','contract-summary','preview-summary'].forEach((id) => {
        const el = document.getElementById(id);
        summaryTexts[id] = el ? {text: el.textContent.trim(), title: el.title || '', full: el.dataset.fullValue || ''} : null;
      });
      const visibleBodyText = Array.from(document.querySelectorAll('body *')).filter((el) => visible(el) && !el.closest('details:not([open])')).map((el) => el.childNodes.length ? Array.from(el.childNodes).filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent.trim()).filter(Boolean).join(' ') : '').filter(Boolean).join(' | ');
      const mapFrame = rect('#incident-map');
      const mapLegend = rect('.map-legend');
      const mapCompass = rect('.map-compass');
      const droneMarker = rect('.map-marker.drone');
      const frustum = rect('.map-frustum');
      const waypoint = rect('.map-marker.waypoint');
      const selectedBuilding = rect('.map-building.selected');
      return {
        viewportName: arguments[0] || 'unknown',
        viewport: {width: window.innerWidth, height: window.innerHeight},
        map: {
          mapFrame,
          mapLegend,
          mapCompass,
          boxedAxisCount: document.querySelectorAll('.map-axis').length,
          compassOutsideMap: !!(mapLegend && mapFrame && mapLegend.top >= mapFrame.bottom - 1),
          compassNotOverMapCore: !intersects(mapCompass, droneMarker) && !intersects(mapCompass, frustum) && !intersects(mapCompass, waypoint),
          riskOverlayState: document.body.dataset.riskOverlays || null,
          visibleRiskMarkerCount: visibleRiskMarkers.length,
          selectedBuildingVisible: !!selectedBuilding,
          droneVisible: !!droneMarker,
          frustumVisible: !!frustum,
          waypointVisible: !!waypoint,
        },
        command: {
          placeholder: input ? input.placeholder : '',
          hintText: hint ? hint.textContent.trim() : '',
          hintVisible: hint ? visible(hint) : false,
        },
        summaries: {
          preview: sectionMetrics('.current-preview-section'),
          execution: sectionMetrics('.current-execution-section'),
          summaryTexts,
        },
        details: {
          previousRunOpen: !!(document.querySelector('.previous-run-details') && document.querySelector('.previous-run-details').open),
          missionDetailsOpen: !!(document.querySelector('.mission-debug-details') && document.querySelector('.mission-debug-details').open),
          rawJsonOpen: Array.from(document.querySelectorAll('.debug-details')).some((el) => el.open && el.querySelector('pre')),
        },
        visibleBodyText,
      };
    })()'''.replace('arguments[0] || \'unknown\'', json.dumps(viewport_name)))
    supported_ok = all(cmd in state['command']['hintText'] for cmd in SUPPORTED_COMMANDS)
    hover_clear = 'hover/hold commands are not supported' in state['command']['hintText'].lower()
    placeholder_ok = all(word not in state['command']['placeholder'].lower() for word in ['hover', 'hold'])
    raw_token_visible = any(token in state.get('visibleBodyText', '') for token in ['LOCAL_POSITION_NED', 'MISSION_ITEM_REACHED', 'MISSION_CURRENT'])
    run_id = state['summaries']['summaryTexts'].get('run-id-summary') or {}
    checks = {
        'summary_preview_compact_table': state['summaries']['preview']['card_count'] == 4 and state['summaries']['preview']['all_labels_fit'] and state['summaries']['preview']['all_values_single_line_or_ellipsis'] and state['summaries']['preview']['no_vertical_value_overflow'],
        'summary_execution_compact_table': state['summaries']['execution']['card_count'] == 8 and state['summaries']['execution']['all_labels_fit'] and state['summaries']['execution']['all_values_single_line_or_ellipsis'] and state['summaries']['execution']['no_vertical_value_overflow'],
        'run_id_short_with_full_tooltip': bool(run_id and len(run_id.get('text', '')) <= 14 and (not run_id.get('text') or run_id.get('text') == 'No active run' or run_id.get('title'))),
        'raw_long_tokens_not_visible_in_default_summary': not raw_token_visible,
        'boxed_map_axes_removed': state['map']['boxedAxisCount'] == 0,
        'compass_in_bottom_legend': bool(state['map']['mapCompass'] and state['map']['compassOutsideMap']),
        'compass_does_not_overlap_core_map_symbols': bool(state['map']['compassNotOverMapCore']),
        'risk_overlays_hidden_by_default': state['map']['riskOverlayState'] == 'off' and state['map']['visibleRiskMarkerCount'] == 0,
        'operator_map_core_visible': state['map']['selectedBuildingVisible'] and state['map']['droneVisible'] and state['map']['waypointVisible'],
        'supported_commands_exactly_visible': supported_ok and hover_clear and placeholder_ok,
        'debug_sections_collapsed': not state['details']['previousRunOpen'] and not state['details']['missionDetailsOpen'] and not state['details']['rawJsonOpen'],
    }
    state['checks'] = checks
    state['all_passed'] = all(checks.values())
    return state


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
        cdp.eval(r'''(() => {
          const input = document.getElementById('command-input');
          input.value = 'check behind that building';
          input.dispatchEvent(new Event('input', {bubbles:true}));
          return true;
        })()''')
        cdp.eval('document.getElementById("parse-command").click()')
        wait_eval(cdp, 'document.getElementById("parser-status").textContent.includes("Parsed")', timeout_s=90)
        cdp.eval('document.getElementById("preview-command").click()')
        wait_eval(cdp, '!document.getElementById("approve-execute").disabled && Boolean(document.querySelector(".map-marker.waypoint"))', timeout_s=90)
        desktop_state = collect_polish_state(cdp, 'desktop')
        desktop_screenshot = cdp.screenshot(DESKTOP_PNG)
        cdp.cmd('Emulation.setDeviceMetricsOverride', {'width': 390, 'height': 1120, 'deviceScaleFactor': 1, 'mobile': True})
        wait_eval(cdp, 'document.getElementById("camera-status").textContent.includes("Live") && Boolean(document.querySelector(".map-marker.waypoint"))', timeout_s=20)
        narrow_state = collect_polish_state(cdp, 'narrow')
        narrow_screenshot = cdp.screenshot(NARROW_PNG)
        health = read_http_json(f'{BASE_URL}/api/health')
        audit = {
            'record_type': 'seed5_3_ui_polish_freeze_audit',
            'generated_at_utc': utc_now(),
            'scope': 'UI polish only; no Seed 5.4, Seed 6, execution semantics, parser semantics, or PX4 execution path changes.',
            'command_used_for_layout_state': 'check behind that building',
            'selected_building_id': 'bldg_school_wing',
            'screenshots': {
                'desktop': desktop_screenshot,
                'narrow': narrow_screenshot,
            },
            'desktop': desktop_state,
            'narrow': narrow_state,
            'health_summary': health.get('live_status_summary'),
            'claim_boundary': 'PX4 OFFBOARD local-setpoint foundation active; do not claim full disaster-world preview waypoint flight until global waypoint execution is repaired.',
        }
        audit['all_passed'] = bool(desktop_state['all_passed'] and narrow_state['all_passed'])
        write_json(AUDIT_JSON, audit)
        print(json.dumps({
            'ok': audit['all_passed'],
            'audit_path': str(AUDIT_JSON.relative_to(PROJECT_ROOT)),
            'desktop_screenshot': desktop_screenshot,
            'narrow_screenshot': narrow_screenshot,
            'desktop_checks': desktop_state['checks'],
            'narrow_checks': narrow_state['checks'],
        }, indent=2, sort_keys=True))
        return 0 if audit['all_passed'] else 2
    finally:
        try:
            cdp.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


if __name__ == '__main__':
    raise SystemExit(main())
