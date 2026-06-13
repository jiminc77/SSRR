#!/usr/bin/env node
const fs = require('fs');
const path = require('path');
const projectRoot = '/home/jimin/Codex/Project-2';
const artifactDir = path.join(projectRoot, 'artifacts', 'px4_execution');
const webPort = process.env.SEED5_4_WEB_PORT || process.argv[2] || '8014';
const debugPort = process.env.SEED5_4_CHROME_DEBUG_PORT || process.argv[3] || '9222';
const desktopPng = path.join(artifactDir, 'seed5_4_4_ui_desktop.png');
const narrowPng = path.join(artifactDir, 'seed5_4_4_ui_narrow.png');
const tracePath = path.join(artifactDir, 'seed5_4_4_representative_live_flow_trace.json');
function nowIso(){return new Date().toISOString();}
function sleep(ms){return new Promise(resolve=>setTimeout(resolve,ms));}
async function httpJson(url, options){const res=await fetch(url, options||{}); const text=await res.text(); try{return {ok:res.ok,status:res.status,json:JSON.parse(text),text};}catch{return {ok:res.ok,status:res.status,json:null,text};}}
class CDP{constructor(wsUrl){this.wsUrl=wsUrl;this.nextId=1;this.pending=new Map();}async connect(){this.ws=new WebSocket(this.wsUrl);this.ws.onmessage=(event)=>{const msg=JSON.parse(event.data);if(msg.id&&this.pending.has(msg.id)){const p=this.pending.get(msg.id);this.pending.delete(msg.id);msg.error?p.reject(new Error(JSON.stringify(msg.error))):p.resolve(msg.result||{});}};await new Promise((resolve,reject)=>{this.ws.onopen=resolve;this.ws.onerror=reject;});}send(method,params){const id=this.nextId++;return new Promise((resolve,reject)=>{this.pending.set(id,{resolve,reject});this.ws.send(JSON.stringify({id,method,params:params||{}}));});}close(){try{this.ws.close();}catch{}}}
async function createPage(url){const target=await httpJson(`http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent(url)}`,{method:'PUT'});if(!target.ok||!target.json||!target.json.webSocketDebuggerUrl)throw new Error('failed_to_create_target:'+target.status+':'+target.text.slice(0,200));const cdp=new CDP(target.json.webSocketDebuggerUrl);await cdp.connect();await cdp.send('Page.enable');await cdp.send('Runtime.enable');return cdp;}
async function evalJs(cdp, expression, awaitPromise=false){const result=await cdp.send('Runtime.evaluate',{expression,awaitPromise,returnByValue:true,userGesture:true});if(result.exceptionDetails)throw new Error('runtime_exception:'+JSON.stringify(result.exceptionDetails));return result.result?result.result.value:undefined;}
async function waitFor(cdp,label,expr,timeoutMs=60000,intervalMs=500){const started=Date.now();let last;while(Date.now()-started<timeoutMs){try{last=await evalJs(cdp,expr,true);if(last&&(last.ok||last===true))return last;}catch(err){last=String(err.message||err);}await sleep(intervalMs);}throw new Error(`wait_timeout:${label}:${JSON.stringify(last).slice(0,500)}`);}
async function screenshot(cdp,outPath,width,height){await cdp.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<600});await sleep(1200);const shot=await cdp.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});fs.writeFileSync(outPath,Buffer.from(shot.data,'base64'));return {path:path.relative(projectRoot,outPath),width,height,size_bytes:fs.statSync(outPath).size};}
async function main(){
  const command='scan around this building';
  const selectedBuildingId='bldg_school_wing';
  const trace={record_type:'seed5_4_4_representative_live_flow_trace',created_at_utc:nowIso(),web_port:Number(webPort),debug_port:Number(debugPort),command,selected_building_id:selectedBuildingId,steps:[],seed6_allowed:false,seed6_started:false,evaluation_started:false,paper_writing_started:false};
  const url=`http://127.0.0.1:${webPort}/`;
  const cdp=await createPage(url);
  try{
    trace.steps.push({step:'open_ui',at:nowIso(),url});
    await waitFor(cdp,'document_ready',`new Promise(r=>r({ok:document.readyState==='complete'||document.readyState==='interactive',readyState:document.readyState}))`,30000);
    const liveBefore=await evalJs(cdp,`fetch('/api/live/status').then(r=>r.json()).then(p=>({ok:p.ok,camera:p.camera,telemetry:p.telemetry,bridge:p.live_bridge_process}))`,true);
    trace.live_before=liveBefore;
    if(!liveBefore || !liveBefore.ok) throw new Error('live_status_not_fresh_before_flow');
    await waitFor(cdp,'claim_boundary_source_labels',`new Promise(r=>{const p=(document.querySelector('#claim-parser-source')||{}).textContent||'';const e=(document.querySelector('#claim-execution-source')||{}).textContent||'';r({ok:p.includes('Parser QA: OAuth 7/7')&&e.includes('smoke/cache 7/7'),parser:p,execution:e});})`,45000,750);
    await waitFor(cdp,'map_buildings_loaded',`new Promise(r=>r({ok:!!document.querySelector('.map-building'),count:document.querySelectorAll('.map-building').length}))`,45000);
    const selected=await evalJs(cdp,`(()=>{const node=document.querySelector('.map-building[data-entity-id="${selectedBuildingId}"]');if(!node)return{ok:false};node.scrollIntoView({block:'center',inline:'center'});node.click();return{ok:true,entity_id:node.dataset.entityId,label:node.title||node.dataset.label,className:node.className};})()`);
    trace.steps.push({step:'select_building',at:nowIso(),selected});
    if(!selected || !selected.ok) throw new Error('building_selection_failed');
    await evalJs(cdp,`(()=>{const input=document.querySelector('#command-input');input.value=${JSON.stringify(command)};input.dispatchEvent(new Event('input',{bubbles:true}));return{ok:true,value:input.value};})()`);
    trace.steps.push({step:'enter_command',at:nowIso(),command});
    const params=`command_text=${encodeURIComponent(command)}&selected_building_id=${encodeURIComponent(selectedBuildingId)}&source_view=map&operator_id=operator_seed5_4_4_ui`;
    const oauthResponse=await evalJs(cdp,`fetch('/api/llm/parse?${params}').then(r=>r.json()).then(p=>({ok:p.ok,status:p.status,parser_mode:p.parser_mode,parser_source:p.parser_source,cache:p.seed5_4_parse_cache,structured_command:p.structured_command,observation_contract:p.observation_contract,error:p.error}))`,true);
    trace.oauth_parser_response=oauthResponse;
    trace.steps.push({step:'api_llm_parse',at:nowIso(),status:oauthResponse&&oauthResponse.status,cache:oauthResponse&&oauthResponse.cache});
    if(!oauthResponse || oauthResponse.status!=='parsed') throw new Error('oauth_parser_not_parsed');
    await evalJs(cdp,`document.querySelector('#parse-command').click(); true`);
    await waitFor(cdp,'ui_parser_parsed',`new Promise(r=>{const t=(document.querySelector('#parser-status')||{}).textContent||'';r({ok:/Parsed/i.test(t),text:t});})`,90000,1000);
    await evalJs(cdp,`document.querySelector('#preview-command').click(); true`);
    await waitFor(cdp,'preview_ready',`new Promise(r=>{const btn=document.querySelector('#approve-execute');const p=(document.querySelector('#preview-summary')||{}).textContent||'';const rid=document.querySelector('#run-id-summary');r({ok:btn&&btn.disabled===false&&/3 WP|WP/i.test(p),preview:p,run_id:rid&&(rid.dataset.fullValue||rid.title||rid.textContent)});})`,90000,1000);
    const previewDebug=await evalJs(cdp,`(()=>{try{return JSON.parse((document.querySelector('#preview-output')||{}).textContent||'{}')}catch{return{}}})()`);
    const previewRunId=await evalJs(cdp,`(()=>{const n=document.querySelector('#run-id-summary');return n&&(n.dataset.fullValue||n.title||n.textContent);})()`);
    trace.preview_debug=previewDebug; trace.preview_run_id=previewRunId;
    trace.steps.push({step:'preview_ready',at:nowIso(),run_id:previewRunId,parser_status:previewDebug&&previewDebug.parser_status,parser_cache_hit:previewDebug&&previewDebug.parser_cache_hit});
    await evalJs(cdp,`document.querySelector('#approve-execute').click(); true`);
    await sleep(1500);
    const approvedRunId=await evalJs(cdp,`(()=>{const n=document.querySelector('#run-id-summary');return n&&(n.dataset.fullValue||n.title||n.textContent);})()`);
    const runId=approvedRunId||previewRunId;
    trace.run_id=runId;
    trace.steps.push({step:'approve_clicked',at:nowIso(),run_id:runId});
    let finalStatus=null;
    for(let i=0;i<120;i++){
      const res=await httpJson(`http://127.0.0.1:${webPort}/api/seed5_4/execution/status?run_id=${encodeURIComponent(runId)}`);
      finalStatus=res.json;
      const status=finalStatus&&(finalStatus.job_status||(finalStatus.job&&finalStatus.job.status));
      if(status==='succeeded'||status==='succeeded_camera_roi_action'||status==='failed')break;
      await sleep(2000);
    }
    trace.final_status=finalStatus;
    trace.steps.push({step:'execution_status_final',at:nowIso(),status:finalStatus&&finalStatus.job_status,success:finalStatus&&finalStatus.execution_run&&finalStatus.execution_run.success});
    if(!(finalStatus&&finalStatus.execution_run&&finalStatus.execution_run.success)) throw new Error('execution_not_successful');
    await waitFor(cdp,'live_after_execution',`fetch('/api/live/status').then(p=>p.json()).then(p=>({ok:p.ok,camera:p.camera&&p.camera.status,telemetry:p.telemetry&&p.telemetry.status,camera_age:p.camera&&p.camera.last_update_age_seconds,telemetry_age:p.telemetry&&p.telemetry.last_update_age_seconds}))`,30000,750);
    const desktop=await screenshot(cdp,desktopPng,1440,1000);
    const narrow=await screenshot(cdp,narrowPng,390,900);
    const dom=await evalJs(cdp,`(()=>{const ids=['backend-status','camera-status','camera-topic','selected-building','selected-roi','claim-parser-source','claim-execution-source','claim-return-home','claim-stop-hover','claim-scan-boundary','parser-status','run-id-summary','execution-mode-summary','job-state-summary','target-distance-summary','rtl-summary','execution-status-badge'];const vals={};const visual=[];ids.forEach(id=>{const n=document.getElementById(id);if(!n){vals[id]='';visual.push({id,missing:true,overflow:true});return;}vals[id]=n.textContent||'';const r=n.getBoundingClientRect();visual.push({id,text:n.textContent||'',width:r.width,scrollWidth:n.scrollWidth,height:r.height,scrollHeight:n.scrollHeight,overflow:n.scrollWidth>Math.ceil(r.width)+2||n.scrollHeight>Math.ceil(r.height)+2});});return{vals,visual,bodyText:document.body.textContent||''};})()`);
    trace.final_dom=dom.vals;
    trace.visual_overlap_checks=dom.visual;
    trace.screenshots={desktop,narrow};
    trace.completed_at_utc=nowIso();
    fs.writeFileSync(tracePath,JSON.stringify(trace,null,2)+'\n');
    const body=dom.bodyText||'';
    const forbidden=[/mission upload ACK/i,/mission start ACK/i,/OAuth 0 \/ smoke 7/i,/RTL complete/i,/active[- ]job abort verified/i,/full orbit/i,/full search coverage/i,/autonomous victim detection/i].filter(re=>re.test(body)).map(re=>String(re));
    const hasAutoMission=/(PX4 AUTO\.MISSION upload\/start)/i.test(body);
    const autoMissionIsNegative=/(No PX4 AUTO\.MISSION upload\/start claim|not PX4 AUTO\.MISSION upload\/start|does not use PX4 AUTO\.MISSION upload\/start|do not claim PX4 AUTO\.MISSION upload\/start|PX4 AUTO\.MISSION upload\/start claim: false)/i.test(body);
    if(hasAutoMission&&!autoMissionIsNegative) forbidden.push('/PX4 AUTO.MISSION upload\/start/i');
    const overflow=dom.visual.filter(row=>row.overflow);
    trace.forbidden_body_text=forbidden;
    fs.writeFileSync(tracePath,JSON.stringify(trace,null,2)+'\n');
    return forbidden.length===0 && overflow.length===0 ? 0 : 2;
  }catch(err){trace.error=String(err&&err.stack||err);trace.completed_at_utc=nowIso();fs.writeFileSync(tracePath,JSON.stringify(trace,null,2)+'\n');return 2;}finally{cdp.close();}
}
main().then(code=>process.exit(code)).catch(err=>{console.error(err);process.exit(2);});
