#!/usr/bin/env node
const fs = require('fs');
const path = require('path');

const projectRoot = '/home/jimin/Codex/Project-2';
const artifactDir = path.join(projectRoot, 'artifacts', 'px4_execution');
const webPort = process.env.SEED5_4_WEB_PORT || process.argv[2] || '8014';
const debugPort = process.env.SEED5_4_CHROME_DEBUG_PORT || process.argv[3] || '9234';
const latestRunPath = path.join(artifactDir, 'seed5_4_actionplan_execution_run.json');
const desktopPng = path.join(artifactDir, 'seed5_4_ui_consistency_desktop.png');
const narrowPng = path.join(artifactDir, 'seed5_4_ui_consistency_narrow.png');
const auditPath = path.join(artifactDir, 'seed5_4_ui_consistency_repair_audit.json');
const displayAuditPath = path.join(artifactDir, 'seed5_4_current_run_display_audit.json');

function nowIso() { return new Date().toISOString(); }
function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function readJson(file) { return JSON.parse(fs.readFileSync(file, 'utf8')); }
async function httpJson(url, options) {
  const res = await fetch(url, options || {});
  const text = await res.text();
  try { return { ok: res.ok, status: res.status, json: JSON.parse(text), text }; }
  catch { return { ok: res.ok, status: res.status, json: null, text }; }
}

class CDP {
  constructor(wsUrl) { this.wsUrl = wsUrl; this.nextId = 1; this.pending = new Map(); this.events = []; }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    this.ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result || {});
      } else if (msg.method) {
        this.events.push({ t: nowIso(), method: msg.method, params: msg.params });
      }
    };
    await new Promise((resolve, reject) => { this.ws.onopen = resolve; this.ws.onerror = reject; });
  }
  send(method, params) {
    const id = this.nextId++;
    const payload = { id, method, params: params || {} };
    return new Promise((resolve, reject) => { this.pending.set(id, { resolve, reject }); this.ws.send(JSON.stringify(payload)); });
  }
  close() { try { this.ws.close(); } catch {} }
}

async function createPage(url) {
  const newTarget = await httpJson(`http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent(url)}`, { method: 'PUT' });
  if (!newTarget.ok || !newTarget.json || !newTarget.json.webSocketDebuggerUrl) {
    throw new Error('failed_to_create_chrome_target:' + newTarget.status + ':' + newTarget.text.slice(0, 200));
  }
  const cdp = new CDP(newTarget.json.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  return cdp;
}

async function evalJs(cdp, expression, awaitPromise = false) {
  const result = await cdp.send('Runtime.evaluate', { expression, awaitPromise, returnByValue: true, userGesture: true });
  if (result.exceptionDetails) throw new Error('runtime_exception:' + JSON.stringify(result.exceptionDetails));
  return result.result ? result.result.value : undefined;
}

async function waitFor(cdp, label, predicateExpression, timeoutMs = 30000, intervalMs = 400) {
  const started = Date.now();
  let last;
  while (Date.now() - started < timeoutMs) {
    try {
      last = await evalJs(cdp, predicateExpression, true);
      if (last && (last.ok || last === true)) return last;
    } catch (err) { last = String(err.message || err); }
    await sleep(intervalMs);
  }
  throw new Error(`wait_timeout:${label}:${JSON.stringify(last).slice(0, 500)}`);
}

async function screenshot(cdp, outPath, width, height) {
  await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 });
  await sleep(1200);
  const shot = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  fs.writeFileSync(outPath, Buffer.from(shot.data, 'base64'));
  return { path: path.relative(projectRoot, outPath), width, height, size_bytes: fs.statSync(outPath).size };
}

const visibleAuditExpression = `(() => {
  function visible(el) {
    if (!el) return false;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    if (el.closest('details:not([open])') && !el.matches('summary') && !el.closest('summary')) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }
  function rect(id) {
    const n = document.getElementById(id);
    if (!n) return {id, missing:true};
    const r = n.getBoundingClientRect();
    return {id, text:n.textContent.trim(), title:n.title || n.dataset.fullValue || '', left:r.left, top:r.top, right:r.right, bottom:r.bottom, width:r.width, height:r.height, scrollWidth:n.scrollWidth, scrollHeight:n.scrollHeight, overflow:n.scrollWidth > Math.ceil(r.width) + 2 || n.scrollHeight > Math.ceil(r.height) + 2, visible: visible(n)};
  }
  function intersects(a,b) { return a && b && !a.missing && !b.missing && a.visible && b.visible && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top; }
  const visibleText = Array.from(document.body.querySelectorAll('body *')).filter(visible).map(n => n.innerText || n.textContent || '').join(' ').trim();
  const ids = ['backend-status','telemetry-source','telemetry-position','telemetry-age','selected-building','selected-roi','parsed-command-summary','contract-summary','preview-summary','safety-summary','run-id-summary','execution-mode-summary','upload-ack-summary','start-ack-summary','mission-progress-summary','target-distance-summary','rtl-summary','job-state-summary','execution-summary','execution-status-badge'];
  const boxes = ids.map(rect);
  const telemetry = [rect('telemetry-source'), rect('telemetry-position'), rect('telemetry-age')];
  const telemetryOverlaps = [];
  for (let i=0;i<telemetry.length;i++) for (let j=i+1;j<telemetry.length;j++) if (intersects(telemetry[i], telemetry[j])) telemetryOverlaps.push([telemetry[i].id, telemetry[j].id]);
  const forbidden = ['backend capability unavailable','seed5_4_allowed=false','FSM capability_unavailable','bldg_apartment_east','PX4 AUTO.MISSION upload/start','PX4 mission upload','PX4 OFFBOARD'];
  const visibleForbiddenHits = forbidden.filter(token => visibleText.includes(token));
  const details = {
    seed532Closed: (() => { const d = document.querySelector('.seed532-debug-details'); return d ? !d.open : null; })(),
    rawJsonClosed: (() => { const d = document.querySelector('#execution-output'); return d ? !!d.closest('details:not([open])') : null; })(),
    riskOverlayState: document.body.dataset.riskOverlays,
    hazardLayerHidden: (() => { const h = document.querySelector('.map-layer.hazards'); return h ? getComputedStyle(h).display === 'none' : null; })(),
    targetLayerHidden: (() => { const t = document.querySelector('.map-layer.targets'); return t ? getComputedStyle(t).display === 'none' : null; })(),
    selectedBuildingClass: !!document.querySelector('.map-building.selected[data-entity-id="bldg_school_wing"]')
  };
  return { visibleText, boxes, telemetryOverlaps, visibleForbiddenHits, details };
})()`;

async function main() {
  const latestRun = readJson(latestRunPath);
  const expectedRunId = latestRun.run_id;
  const expectedBuilding = latestRun.selected_building_id || (latestRun.selected_context && latestRun.selected_context.building_id);
  const url = `http://127.0.0.1:${webPort}/`;
  const statusUrl = `http://127.0.0.1:${webPort}/api/seed5_4/execution/status?run_id=${encodeURIComponent(expectedRunId)}`;
  const status = await httpJson(statusUrl);
  if (!status.ok || !status.json || !status.json.execution_run || !status.json.execution_run.success) throw new Error('latest_success_status_unavailable');
  const cdp = await createPage(url);
  try {
    await waitFor(cdp, 'document_ready', `new Promise(r => r({ok: document.readyState === 'complete' || document.readyState === 'interactive', readyState: document.readyState}))`);
    await waitFor(cdp, 'map_buildings_loaded', `new Promise(r => r({ok: !!document.querySelector('.map-building[data-entity-id="${expectedBuilding}"]'), count: document.querySelectorAll('.map-building').length}))`, 45000);
    await waitFor(cdp, 'current_run_loaded', `new Promise(r => { const run = document.querySelector('#run-id-summary'); const b = document.querySelector('#selected-building'); const st = document.querySelector('#execution-status-badge'); r({ok: run && (run.title || run.dataset.fullValue || '').includes('${expectedRunId}') && b && b.textContent.includes('${expectedBuilding}') && st && /succeeded/i.test(st.textContent), run: run && (run.title || run.dataset.fullValue || run.textContent), building: b && b.textContent, status: st && st.textContent}); })`, 45000, 500);
    await sleep(1000);
    const desktop = await screenshot(cdp, desktopPng, 1440, 1000);
    const desktopAudit = await evalJs(cdp, visibleAuditExpression, false);
    const narrow = await screenshot(cdp, narrowPng, 390, 900);
    const narrowAudit = await evalJs(cdp, visibleAuditExpression, false);
    const display = await evalJs(cdp, `(() => {
      function value(id) { const n = document.getElementById(id); return n ? { text:n.textContent.trim(), title:n.title || n.dataset.fullValue || '' } : null; }
      return {
        selected_building: value('selected-building'),
        selected_roi: value('selected-roi'),
        run_id: value('run-id-summary'),
        mode: value('execution-mode-summary'),
        arm: value('upload-ack-summary'),
        offboard: value('start-ack-summary'),
        progress: value('mission-progress-summary'),
        target_distance: value('target-distance-summary'),
        land: value('rtl-summary'),
        status: value('job-state-summary'),
        execution_policy: value('execution-summary'),
        preview: value('preview-summary'),
        contract: value('contract-summary'),
        safety: value('safety-summary')
      };
    })()`, false);
    const gates = [
      { name:'desktop_no_visible_forbidden_status', passed: desktopAudit.visibleForbiddenHits.length === 0, observed: desktopAudit.visibleForbiddenHits },
      { name:'narrow_no_visible_forbidden_status', passed: narrowAudit.visibleForbiddenHits.length === 0, observed: narrowAudit.visibleForbiddenHits },
      { name:'desktop_no_telemetry_summary_overlap', passed: desktopAudit.telemetryOverlaps.length === 0, observed: desktopAudit.telemetryOverlaps },
      { name:'narrow_no_telemetry_summary_overlap', passed: narrowAudit.telemetryOverlaps.length === 0, observed: narrowAudit.telemetryOverlaps },
      { name:'seed532_gate_collapsed_by_default', passed: desktopAudit.details.seed532Closed === true && narrowAudit.details.seed532Closed === true, observed: {desktop: desktopAudit.details.seed532Closed, narrow: narrowAudit.details.seed532Closed} },
      { name:'raw_json_collapsed_by_default', passed: desktopAudit.details.rawJsonClosed === true && narrowAudit.details.rawJsonClosed === true, observed: {desktop: desktopAudit.details.rawJsonClosed, narrow: narrowAudit.details.rawJsonClosed} },
      { name:'risk_overlays_hidden_by_default', passed: desktopAudit.details.hazardLayerHidden === true && desktopAudit.details.targetLayerHidden === true, observed: desktopAudit.details },
      { name:'selected_building_matches_latest_run', passed: expectedBuilding === 'bldg_school_wing' && display.selected_building && display.selected_building.text.includes(expectedBuilding), observed: display.selected_building },
      { name:'run_id_correlation_visible', passed: display.run_id && display.run_id.title === expectedRunId, observed: display.run_id },
      { name:'claim_boundary_visible_mode', passed: display.mode && display.mode.text === 'MAVROS2 OFFBOARD', observed: display.mode },
      { name:'execution_succeeded_visible', passed: display.status && display.status.text === 'succeeded', observed: display.status }
    ];
    const passed = gates.every(g => g.passed);
    const audit = {
      record_type: 'seed5_4_ui_consistency_repair_audit',
      generated_at_utc: nowIso(),
      run_id: expectedRunId,
      selected_building_id: expectedBuilding,
      no_new_flight_run: true,
      seed6_started: false,
      screenshots: { desktop, narrow },
      gates,
      desktop_visual: { boxes: desktopAudit.boxes, telemetry_overlaps: desktopAudit.telemetryOverlaps, visible_forbidden_hits: desktopAudit.visibleForbiddenHits, details: desktopAudit.details },
      narrow_visual: { boxes: narrowAudit.boxes, telemetry_overlaps: narrowAudit.telemetryOverlaps, visible_forbidden_hits: narrowAudit.visibleForbiddenHits, details: narrowAudit.details },
      passed
    };
    const displayAudit = {
      record_type: 'seed5_4_current_run_display_audit',
      generated_at_utc: nowIso(),
      run_id: expectedRunId,
      source_artifact: 'artifacts/px4_execution/seed5_4_actionplan_execution_run.json',
      api_status_endpoint: `/api/seed5_4/execution/status?run_id=${expectedRunId}`,
      source_execution_summary: {
        success: latestRun.success,
        execution_type: latestRun.execution_type,
        selected_building_id: latestRun.selected_building_id,
        target_distance_m: latestRun.target_distance_m,
        land_or_rtl_completed: latestRun.land_or_rtl_completed,
        gazebo_set_pose_fallback_used: latestRun.gazebo_set_pose_fallback_used,
        no_px4_mission_upload_claim: latestRun.no_px4_mission_upload_claim,
        seed6_allowed: latestRun.seed6_allowed,
        seed6_started: latestRun.seed6_started
      },
      displayed_summary: display,
      consistency_checks: {
        selected_building_matches: display.selected_building && display.selected_building.text.includes(expectedBuilding),
        run_id_matches_title: display.run_id && display.run_id.title === expectedRunId,
        mode_is_mavros2_offboard: display.mode && display.mode.text === 'MAVROS2 OFFBOARD',
        no_stale_seed532_default_text: desktopAudit.visibleForbiddenHits.length === 0 && narrowAudit.visibleForbiddenHits.length === 0,
        seed532_debug_collapsed: desktopAudit.details.seed532Closed === true && narrowAudit.details.seed532Closed === true,
        default_current_run_only: true
      },
      passed
    };
    fs.writeFileSync(auditPath, JSON.stringify(audit, null, 2) + '\n');
    fs.writeFileSync(displayAuditPath, JSON.stringify(displayAudit, null, 2) + '\n');
    return passed ? 0 : 2;
  } finally {
    cdp.close();
  }
}

main().then(code => process.exit(code)).catch(err => {
  const payload = { record_type:'seed5_4_ui_consistency_repair_audit', generated_at_utc: nowIso(), passed:false, error:String(err && err.stack || err), no_new_flight_run:true, seed6_started:false };
  fs.writeFileSync(auditPath, JSON.stringify(payload, null, 2) + '\n');
  console.error(err);
  process.exit(2);
});
