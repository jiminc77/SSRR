#!/usr/bin/env node
const fs = require('fs');
const path = require('path');

const projectRoot = '/home/jimin/Codex/Project-2';
const artifactDir = path.join(projectRoot, 'artifacts', 'px4_execution');
const webPort = process.env.SEED5_4_WEB_PORT || process.argv[2] || '8014';
const debugPort = process.env.SEED5_4_CHROME_DEBUG_PORT || process.argv[3] || '9222';
const desktopPng = path.join(artifactDir, 'seed5_4_1_ui_desktop.png');
const narrowPng = path.join(artifactDir, 'seed5_4_1_ui_narrow.png');
const tracePath = path.join(artifactDir, 'seed5_4_1_ui_flow_trace.json');

function nowIso() { return new Date().toISOString(); }
function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
async function httpJson(url, options) {
  const res = await fetch(url, options || {});
  const text = await res.text();
  try { return { ok: res.ok, status: res.status, json: JSON.parse(text), text }; }
  catch { return { ok: res.ok, status: res.status, json: null, text }; }
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
    this.events = [];
  }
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
    await new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
    });
  }
  send(method, params) {
    const id = this.nextId++;
    const payload = { id, method, params: params || {} };
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
    });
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

async function waitFor(cdp, label, predicateExpression, timeoutMs = 60000, intervalMs = 500) {
  const started = Date.now();
  let last;
  while (Date.now() - started < timeoutMs) {
    try {
      last = await evalJs(cdp, predicateExpression, true);
      if (last && (last.ok || last === true)) return last;
    } catch (err) {
      last = String(err.message || err);
    }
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

async function main() {
  const trace = { record_type: 'seed5_4_1_ui_flow_trace', created_at_utc: nowIso(), web_port: Number(webPort), debug_port: Number(debugPort), steps: [] };
  const url = `http://127.0.0.1:${webPort}/`;
  const cdp = await createPage(url);
  try {
    trace.steps.push({ step: 'open_ui', at: nowIso(), url });
    await waitFor(cdp, 'document_ready', `new Promise(r => r({ok: document.readyState === 'complete' || document.readyState === 'interactive', readyState: document.readyState}))`, 30000);
    await waitFor(cdp, 'map_buildings_loaded', `new Promise(r => r({ok: !!document.querySelector('.map-building'), count: document.querySelectorAll('.map-building').length}))`, 45000);
    const selected = await evalJs(cdp, `(() => { const node = document.querySelector('.map-building[data-entity-id="bldg_school_wing"]') || document.querySelector('.map-building'); if (!node) return {ok:false}; node.scrollIntoView({block:'center', inline:'center'}); node.click(); return {ok:true, entity_id: node.dataset.entityId, label: node.title || node.dataset.label}; })()`);
    trace.steps.push({ step: 'select_building', at: nowIso(), selected });
    if (!selected || !selected.ok) throw new Error('building_selection_failed');
    await evalJs(cdp, `(() => { const input = document.querySelector('#command-input'); input.value = 'check the behind the building'; input.dispatchEvent(new Event('input', {bubbles:true})); return {ok:true, value: input.value}; })()`);
    trace.steps.push({ step: 'enter_command', at: nowIso(), command: 'check the behind the building' });
    await evalJs(cdp, `document.querySelector('#parse-command').click(); true`);
    await waitFor(cdp, 'parser_parsed', `new Promise(r => { const t = (document.querySelector('#parser-status')||{}).textContent || ''; const btn = document.querySelector('#preview-command'); r({ok: /Parsed/i.test(t), text: t, preview_disabled: btn ? btn.disabled : null}); })`, 90000, 1000);
    await waitFor(cdp, 'preview_button_enabled', `new Promise(r => { const btn = document.querySelector('#preview-command'); const t = (document.querySelector('#parser-status')||{}).textContent || ''; r({ok: !!btn && btn.disabled === false, parser_status: t, preview_disabled: btn ? btn.disabled : null}); })`, 10000, 250);
    const parserDebug = await evalJs(cdp, `(() => { try { return JSON.parse((document.querySelector('#parser-output')||{}).textContent || '{}'); } catch { return {}; } })()`);
    trace.steps.push({ step: 'parse_complete', at: nowIso(), parser_debug: parserDebug });
    await evalJs(cdp, `(() => { const btn = document.querySelector('#preview-command'); if (!btn || btn.disabled) return {ok:false, disabled: btn && btn.disabled}; btn.click(); return {ok:true}; })()`);
    await waitFor(cdp, 'preview_ready', `new Promise(r => { const btn = document.querySelector('#approve-execute'); const badge = (document.querySelector('#execution-status-badge')||{}).textContent || ''; const n = document.querySelector('#run-id-summary'); r({ok: btn && btn.disabled === false, badge, run_id: n && (n.dataset.fullValue || n.title || n.textContent)}); })`, 90000, 1000);
    const previewRunId = await evalJs(cdp, `(() => { const n = document.querySelector('#run-id-summary'); return n && (n.dataset.fullValue || n.title || n.textContent); })()`);
    const previewDebug = await evalJs(cdp, `(() => { try { return JSON.parse((document.querySelector('#preview-output')||{}).textContent || '{}'); } catch { return {}; } })()`);
    const selectedDebug = await evalJs(cdp, `(() => ({ selected_building: (document.querySelector('#selected-building')||{}).textContent || '', selected_roi: (document.querySelector('#selected-roi')||{}).textContent || '', context_status: (document.querySelector('#context-status')||{}).textContent || '', selected_map_count: document.querySelectorAll('.map-building.selected').length }))()`);
    trace.steps.push({ step: 'preview_ready', at: nowIso(), run_id: previewRunId, preview_debug: previewDebug, selected_debug: selectedDebug });
    await evalJs(cdp, `document.querySelector('#approve-execute').click(); true`);
    await sleep(1500);
    const approvedRunId = await evalJs(cdp, `(() => { const n = document.querySelector('#run-id-summary'); return n && (n.dataset.fullValue || n.title || n.textContent); })()`);
    const runId = approvedRunId || previewRunId;
    trace.run_id = runId;
    trace.steps.push({ step: 'approve_clicked', at: nowIso(), run_id: runId });
    let finalStatus = null;
    for (let i = 0; i < 90; i++) {
      const res = await httpJson(`http://127.0.0.1:${webPort}/api/seed5_4/execution/status?run_id=${encodeURIComponent(runId)}`);
      finalStatus = res.json;
      const status = finalStatus && (finalStatus.job_status || (finalStatus.job && finalStatus.job.status));
      if (status === 'succeeded' || status === 'failed') break;
      await sleep(2000);
    }
    trace.steps.push({ step: 'execution_status_final', at: nowIso(), status: finalStatus && finalStatus.job_status, success: finalStatus && finalStatus.execution_run && finalStatus.execution_run.success });
    await sleep(5500);
    const desktop = await screenshot(cdp, desktopPng, 1440, 1000);
    const narrow = await screenshot(cdp, narrowPng, 390, 900);
    const visual = await evalJs(cdp, `(() => { const ids = ['backend-status','camera-topic','selected-building','selected-roi','parser-status','run-id-summary','upload-ack-summary','start-ack-summary','target-distance-summary','rtl-summary','preview-summary','safety-summary']; return ids.map(id => { const n = document.getElementById(id); if (!n) return {id, missing:true}; const r = n.getBoundingClientRect(); return {id, text:n.textContent, width:r.width, scrollWidth:n.scrollWidth, height:r.height, scrollHeight:n.scrollHeight, overflow:n.scrollWidth > Math.ceil(r.width)+2 || n.scrollHeight > Math.ceil(r.height)+2}; }); })()`);
    const finalDom = await evalJs(cdp, `(() => ({
      selected_building: (document.querySelector('#selected-building')||{}).textContent || '',
      selected_roi: (document.querySelector('#selected-roi')||{}).textContent || '',
      parser_status: (document.querySelector('#parser-status')||{}).textContent || '',
      execution_status: (document.querySelector('#execution-status-badge')||{}).textContent || '',
      run_id: (document.querySelector('#run-id-summary')||{}).dataset ? ((document.querySelector('#run-id-summary')||{}).dataset.fullValue || (document.querySelector('#run-id-summary')||{}).title || (document.querySelector('#run-id-summary')||{}).textContent) : '',
      mode: (document.querySelector('#execution-mode-summary')||{}).textContent || '',
      arm: (document.querySelector('#upload-ack-summary')||{}).textContent || '',
      offboard: (document.querySelector('#start-ack-summary')||{}).textContent || '',
      target_distance: (document.querySelector('#target-distance-summary')||{}).textContent || '',
      land: (document.querySelector('#rtl-summary')||{}).textContent || '',
      command: (document.querySelector('#command-input')||{}).value || ''
    }))()`);
    trace.final_dom = finalDom;
    trace.screenshots = { desktop, narrow };
    trace.visual_overlap_checks = visual;
    trace.final_status = finalStatus;
    trace.completed_at_utc = nowIso();
    fs.writeFileSync(tracePath, JSON.stringify(trace, null, 2) + '\n');
    return finalStatus && finalStatus.execution_run && finalStatus.execution_run.success ? 0 : 2;
  } catch (err) {
    trace.error = String(err && err.stack || err);
    trace.completed_at_utc = nowIso();
    fs.writeFileSync(tracePath, JSON.stringify(trace, null, 2) + '\n');
    return 2;
  } finally {
    cdp.close();
  }
}

main().then(code => process.exit(code)).catch(err => { console.error(err); process.exit(2); });
