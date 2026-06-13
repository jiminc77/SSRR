#!/usr/bin/env node
const fs = require('fs');
const path = require('path');
const projectRoot = '/home/jimin/Codex/Project-2';
const artifactDir = path.join(projectRoot, 'artifacts', 'px4_execution');
const webPort = process.env.SEED5_4_WEB_PORT || process.argv[2] || '8014';
const debugPort = process.env.SEED5_4_CHROME_DEBUG_PORT || process.argv[3] || '9222';
const desktopPng = path.join(artifactDir, 'seed5_4_3_ui_desktop.png');
const narrowPng = path.join(artifactDir, 'seed5_4_3_ui_narrow.png');
const tracePath = path.join(artifactDir, 'seed5_4_3_ui_claim_boundary_trace.json');
function nowIso() { return new Date().toISOString(); }
function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
async function httpJson(url, options) { const res = await fetch(url, options || {}); const text = await res.text(); try { return {ok:res.ok,status:res.status,json:JSON.parse(text),text}; } catch { return {ok:res.ok,status:res.status,json:null,text}; } }
class CDP { constructor(wsUrl){this.wsUrl=wsUrl;this.nextId=1;this.pending=new Map();} async connect(){this.ws=new WebSocket(this.wsUrl);this.ws.onmessage=(event)=>{const msg=JSON.parse(event.data);if(msg.id&&this.pending.has(msg.id)){const p=this.pending.get(msg.id);this.pending.delete(msg.id);msg.error?p.reject(new Error(JSON.stringify(msg.error))):p.resolve(msg.result||{});}};await new Promise((resolve,reject)=>{this.ws.onopen=resolve;this.ws.onerror=reject;});} send(method,params){const id=this.nextId++;return new Promise((resolve,reject)=>{this.pending.set(id,{resolve,reject});this.ws.send(JSON.stringify({id,method,params:params||{}}));});} close(){try{this.ws.close();}catch{}} }
async function createPage(url){const target=await httpJson(`http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent(url)}`,{method:'PUT'});if(!target.ok||!target.json||!target.json.webSocketDebuggerUrl) throw new Error('failed_to_create_target:'+target.status+':'+target.text.slice(0,200));const cdp=new CDP(target.json.webSocketDebuggerUrl);await cdp.connect();await cdp.send('Page.enable');await cdp.send('Runtime.enable');return cdp;}
async function evalJs(cdp, expression, awaitPromise=false){const result=await cdp.send('Runtime.evaluate',{expression,awaitPromise,returnByValue:true,userGesture:true});if(result.exceptionDetails) throw new Error('runtime_exception:'+JSON.stringify(result.exceptionDetails));return result.result?result.result.value:undefined;}
async function waitFor(cdp,label,expr,timeoutMs=60000,intervalMs=500){const started=Date.now();let last;while(Date.now()-started<timeoutMs){try{last=await evalJs(cdp,expr,true);if(last&&(last.ok||last===true))return last;}catch(err){last=String(err.message||err);}await sleep(intervalMs);}throw new Error(`wait_timeout:${label}:${JSON.stringify(last).slice(0,500)}`);}
async function screenshot(cdp,outPath,width,height){await cdp.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<600});await evalJs(cdp,`(()=>{const n=document.querySelector('.claim-boundary-section'); if(n) n.scrollIntoView({block:'center',inline:'nearest'}); return true;})()`);await sleep(1000);const shot=await cdp.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});fs.writeFileSync(outPath,Buffer.from(shot.data,'base64'));return {path:path.relative(projectRoot,outPath),width,height,size_bytes:fs.statSync(outPath).size};}
async function main(){
  const trace={record_type:'seed5_4_3_ui_claim_boundary_trace',created_at_utc:nowIso(),web_port:Number(webPort),debug_port:Number(debugPort)};
  const cdp=await createPage(`http://127.0.0.1:${webPort}/`);
  try{
    await waitFor(cdp,'ready',`new Promise(r=>r({ok:document.readyState==='complete'||document.readyState==='interactive'}))`,30000);
    await waitFor(cdp,'claim-boundary',`new Promise(r=>{const ids=['claim-execution-boundary','claim-return-home','claim-stop-hover','claim-parser-source','claim-scan-boundary','claim-seed6-gate']; const vals=Object.fromEntries(ids.map(id=>[id,(document.getElementById(id)||{}).textContent||''])); r({ok:Object.values(vals).every(v=>v && !/Waiting/i.test(v)), vals});})`,45000,750);
    const desktop=await screenshot(cdp,desktopPng,1440,1000);
    const narrow=await screenshot(cdp,narrowPng,390,900);
    const dom=await evalJs(cdp,`(()=>{const ids=['claim-execution-boundary','claim-return-home','claim-stop-hover','claim-parser-source','claim-scan-boundary','claim-seed6-gate','backend-status','execution-mode-summary','rtl-summary']; const vals={}; const visual=[]; ids.forEach(id=>{const n=document.getElementById(id); if(!n){vals[id]=''; visual.push({id,missing:true,overflow:true}); return;} vals[id]=n.textContent||''; const r=n.getBoundingClientRect(); visual.push({id,text:n.textContent||'',width:r.width,scrollWidth:n.scrollWidth,height:r.height,scrollHeight:n.scrollHeight,overflow:n.scrollWidth>Math.ceil(r.width)+2||n.scrollHeight>Math.ceil(r.height)+2});}); return {vals,visual,bodyText:document.body.textContent||''};})()`);
    const body = dom.bodyText || '';
    const forbidden = [];
    [[/RTL complete/i, 'rtl_complete_overclaim'], [/active[- ]job abort verified/i, 'active_abort_overclaim'], [/emergency stop active mission/i, 'emergency_stop_overclaim'], [/full orbit/i, 'full_orbit_overclaim'], [/full search coverage/i, 'full_search_overclaim'], [/autonomous victim detection/i, 'victim_detection_overclaim']].forEach(([re, code]) => { if (re.test(body)) forbidden.push(code); });
    const required = {
      execution: /OFFBOARD|camera ROI/i.test(dom.vals['claim-execution-boundary'] || ''),
      return_home: /RTL requested|land fallback|degraded/i.test(dom.vals['claim-return-home'] || ''),
      stop_hover: /No active|active abort not claimed|hold/i.test(dom.vals['claim-stop-hover'] || ''),
      parser: /OAuth|smoke/i.test(dom.vals['claim-parser-source'] || ''),
      scan: /3-segment|Compact/i.test(dom.vals['claim-scan-boundary'] || ''),
      seed6: /Not started|not allowed/i.test(dom.vals['claim-seed6-gate'] || '')
    };
    const overflowRows = dom.visual.filter(row=>row.overflow);
    trace.final_dom=dom.vals;
    trace.visual_overlap_checks=dom.visual;
    trace.forbidden_claims=forbidden;
    trace.required=required;
    trace.screenshots={desktop,narrow};
    trace.completed_at_utc=nowIso();
    trace.passed=forbidden.length===0 && overflowRows.length===0 && Object.values(required).every(Boolean);
    fs.writeFileSync(tracePath,JSON.stringify(trace,null,2)+'\n');
    return trace.passed ? 0 : 2;
  } catch(err) {
    trace.error=String(err&&err.stack||err);
    trace.completed_at_utc=nowIso();
    trace.passed=false;
    fs.writeFileSync(tracePath,JSON.stringify(trace,null,2)+'\n');
    return 2;
  } finally { cdp.close(); }
}
main().then(code=>process.exit(code)).catch(err=>{console.error(err);process.exit(2);});
