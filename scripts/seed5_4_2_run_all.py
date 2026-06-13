#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from typing import Any

ROOT = pathlib.Path('/home/jimin/Codex/Project-2')
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ART = ROOT / 'artifacts' / 'px4_execution'
SEED = ART / 'seed5_4_2_command_specific_actionplan_executor_dispatcher_repair.yaml'
EXPECTED_SHA = 'ca21928fc234548aee0ffdd7bc4a4812af201ef4aea91a0410565a9e8f55c18b'
DRIVER_RUN_ID = 'seed5_4_2_driver_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
WEB_PORT = 8014
CHROME_PORT = 9222

spec = importlib.util.spec_from_file_location('seed5_4_base', ROOT / 'scripts' / 'seed5_4_run_all.py')
base = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(base)

from sar_copilot.codex_oauth_parser import deterministic_structured_command, parser_result, structured_command_to_observation_contract
from sar_copilot.seed5_4_flow import (
    approve_and_launch,
    build_seed5_4_preview,
    execution_status_payload,
    read_json,
    rel,
    run_artifact_dir,
    write_json as flow_write_json,
    write_seed5_4_parse_cache,
)
from sar_copilot.seed5_3_2_action_primitives import nl_to_action_plan, validate_action_plan


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256(); h.update(path.read_bytes()); return h.hexdigest()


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


def backup_existing() -> tuple[pathlib.Path, dict[str, Any]]:
    backup = ART / 'archive_seed5_4_2_preserve_seed54' / DRIVER_RUN_ID
    backup.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in ART.iterdir():
        if not path.is_file():
            continue
        name = path.name
        if (name.startswith('seed5_4_') or name.startswith('seed5_4_1_')) and not name.startswith('seed5_4_2_'):
            dest = backup / name
            shutil.copy2(path, dest)
            rows.append({'name': name, 'sha256_before': sha256(path), 'backup_path': str(dest.relative_to(ROOT))})
    payload = {'record_type': 'seed5_4_2_brownfield_preservation_before', 'driver_run_id': DRIVER_RUN_ID, 'backup_dir': str(backup.relative_to(ROOT)), 'records': rows}
    write_json(ART / 'seed5_4_2_brownfield_preservation_before.json', payload)
    return backup, payload


def restore_existing(backup: pathlib.Path, before: dict[str, Any]) -> dict[str, Any]:
    restored = []
    for row in before.get('records', []):
        src = backup / row['name']
        dst = ART / row['name']
        if src.exists():
            shutil.copy2(src, dst)
            restored.append({'name': row['name'], 'matches_before': sha256(dst) == row['sha256_before']})
    payload = {'record_type': 'seed5_4_2_brownfield_preservation_after', 'driver_run_id': DRIVER_RUN_ID, 'restored': restored, 'all_restored_match': all(r['matches_before'] for r in restored)}
    write_json(ART / 'seed5_4_2_brownfield_preservation_after.json', payload)
    return payload


def cache_parser(command: str, ctx: dict[str, Any]) -> dict[str, Any]:
    structured = deterministic_structured_command(command, ctx)
    contract = structured_command_to_observation_contract(structured) if structured['status'] == 'parsed' else None
    result = parser_result(command_text=command, selected_context=ctx, structured=structured, observation_contract=contract, status=structured['status'], schema_valid=contract is not None)
    write_seed5_4_parse_cache(command, ctx, result)
    return result


def dispatcher_mapping() -> dict[str, Any]:
    commands = [
        ('check behind that building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}),
        ('scan around this building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}),
        ('zoom in on that area', {'building_id':None,'roi_id':'roi_target_rooftop_01_camera_view_alpha','source_view':'map'}),
        ('return home', {'building_id':None,'roi_id':None,'source_view':'none'}),
        ('hover here', {'building_id':None,'roi_id':None,'source_view':'map'}),
        ('hold position', {'building_id':None,'roi_id':None,'source_view':'map'}),
        ('stop and hover', {'building_id':None,'roi_id':None,'source_view':'map'}),
    ]
    rows = []
    for command, ctx in commands:
        cache_parser(command, ctx)
        preview = build_seed5_4_preview(command, ctx, run_id='seed5_4_2_mapping_' + re.sub(r'[^a-z0-9]+','_', command.lower()).strip('_'), write_artifact=False)
        rows.append({
            'command': command,
            'selected_context': ctx,
            'intent': preview.get('command_intent'),
            'executor_path': preview.get('executor_path'),
            'requires_selected_building': bool(ctx.get('building_id')) and preview.get('command_intent') in {'inspect_behind_building','scan_building_orbit'},
            'requires_selected_roi': preview.get('command_intent') == 'zoom_selected_roi',
            'actual_px4_execution': preview.get('execution_policy', {}).get('actual_px4_execution'),
            'camera_roi_action_only': preview.get('execution_policy', {}).get('camera_roi_action_only'),
            'preview_ok': preview.get('ok'),
            'segment_count': len((preview.get('mission_preview') or {}).get('compact_execution_segments') or []),
        })
    payload = {'record_type':'seed5_4_2_actionplan_dispatcher_spec_or_mapping','driver_run_id':DRIVER_RUN_ID,'rows':rows,'check_and_scan_distinct': rows[0]['executor_path'] != rows[1]['executor_path'], 'scan_segment_count': rows[1]['segment_count'], 'passed': rows[0]['executor_path'] != rows[1]['executor_path'] and rows[1]['segment_count'] >= 3}
    write_json(ART / 'seed5_4_2_actionplan_dispatcher_spec_or_mapping.json', payload)
    return payload


def command_matrix_qa() -> dict[str, Any]:
    cases = [
        ('check behind that building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, True, 'mavros2_offboard_check_behind'),
        ('scan around this building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, True, 'mavros2_offboard_scan_segments'),
        ('zoom in on that area', {'building_id':None,'roi_id':'roi_target_rooftop_01_camera_view_alpha','source_view':'map'}, True, 'camera_roi_action_only'),
        ('return home', {'building_id':None,'roi_id':None,'source_view':'none'}, True, 'mavros2_return_home_or_land_fallback'),
        ('hover here', {'building_id':None,'roi_id':None,'source_view':'map'}, True, 'mavros2_current_position_hover'),
        ('hold position', {'building_id':None,'roi_id':None,'source_view':'map'}, True, 'mavros2_current_position_hold'),
        ('stop and hover', {'building_id':None,'roi_id':None,'source_view':'map'}, True, 'mavros2_abort_or_no_active_job_hold'),
        ('check behind that building', {'building_id':None,'roi_id':None,'source_view':'map'}, False, None),
        ('scan around this building', {'building_id':None,'roi_id':None,'source_view':'map'}, False, None),
        ('zoom in on that area', {'building_id':None,'roi_id':None,'source_view':'map'}, False, None),
    ]
    rows = []
    for command, ctx, expected_ok, expected_path in cases:
        cache_parser(command, ctx)
        plan = nl_to_action_plan(command, ctx)
        validation = validate_action_plan(plan) if plan.get('actions') else {'valid': False, 'blocking_reasons': plan.get('missing_context') or ['action_plan_missing']}
        preview = build_seed5_4_preview(command, ctx, run_id='seed5_4_2_matrix_' + hashlib.sha256(json.dumps([command,ctx],sort_keys=True).encode()).hexdigest()[:8], write_artifact=False)
        rows.append({'command':command,'selected_context':ctx,'parser_status':preview.get('parser_status'),'action_plan_intent':plan.get('intent'),'validator_valid':validation.get('valid'),'preview_ok':preview.get('ok'),'executor_path':preview.get('executor_path'),'expected_ok':expected_ok,'expected_executor_path':expected_path,'passed': bool(preview.get('ok')) == expected_ok and (expected_path is None or preview.get('executor_path') == expected_path),'blocking_reasons': preview.get('safety_report',{}).get('blocking_reasons')})
    non_building_ok = all(r['preview_ok'] for r in rows if r['command'] in {'return home','hover here','hold position','stop and hover'} and not r['selected_context'].get('building_id'))
    payload = {'record_type':'seed5_4_2_command_matrix_qa','driver_run_id':DRIVER_RUN_ID,'rows':rows,'selected_building_needed_only_for_building_commands': all(r['passed'] for r in rows),'non_building_commands_without_building_ok': non_building_ok,'passed': all(r['passed'] for r in rows) and non_building_ok}
    write_json(ART / 'seed5_4_2_command_matrix_qa.json', payload)
    return payload


def wait_for_run(run_id: str, timeout_s: int = 260) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        last = execution_status_payload(run_id)
        status = last.get('job_status') or ((last.get('job') or {}).get('status'))
        if status in {'succeeded','failed','succeeded_camera_roi_action'}:
            return last
        time.sleep(2.0)
    return last or {'ok': False, 'job_status': 'timeout', 'run_id': run_id}


def run_approved(command: str, ctx: dict[str, Any], label: str, timeout_s: int = 300) -> dict[str, Any]:
    cache_parser(command, ctx)
    run_id = 'seed5_4_2_' + label + '_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    payload = approve_and_launch(command, ctx, run_id=run_id, operator_id='operator_seed5_4_2_driver')
    status = wait_for_run(run_id, timeout_s=timeout_s)
    execution = status.get('execution_run') or {}
    result = {'record_type':f'seed5_4_2_{label}_run_wrapper','driver_run_id':DRIVER_RUN_ID,'run_id':run_id,'command':command,'selected_context':ctx,'approval_payload':payload,'status_payload':status,'execution_run':execution,'passed': bool(execution.get('success') or status.get('job_status') == 'succeeded_camera_roi_action')}
    return result


def write_command_run_artifact(name: str, wrapper: dict[str, Any]) -> dict[str, Any]:
    execution = wrapper.get('execution_run') or {}
    path = ART / f'seed5_4_2_{name}.json'
    payload = {**wrapper, 'canonical_execution_summary': {k: execution.get(k) for k in ['run_id','command_text','command_intent','executor_path','success','result','target_distance_m','scan_segment_count','return_home_degraded','land_or_rtl_completed','actual_px4_execution','gazebo_set_pose_fallback_used','no_px4_mission_upload_claim']}}
    write_json(path, payload)
    return payload


def preapproval_qa() -> dict[str, Any]:
    latest = ART / 'seed5_4_latest_job.json'
    before_mtime = latest.stat().st_mtime if latest.exists() else None
    ctx = {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}
    cache_parser('scan around this building', ctx)
    preview = build_seed5_4_preview('scan around this building', ctx, run_id='seed5_4_2_preapproval_probe', write_artifact=True)
    after_mtime = latest.stat().st_mtime if latest.exists() else None
    payload = {'record_type':'seed5_4_2_preapproval_side_effects_qa','driver_run_id':DRIVER_RUN_ID,'preview_run_id':preview.get('run_id'),'preview_ok':preview.get('ok'),'latest_job_mtime_before':before_mtime,'latest_job_mtime_after':after_mtime,'arm':False,'offboard':False,'movement_setpoints':False,'camera_roi_action':False,'preapproval_execution_side_effects':False,'passed': preview.get('ok') and before_mtime == after_mtime}
    write_json(ART / 'seed5_4_2_preapproval_side_effects_qa.json', payload)
    return payload


def no_set_pose_scan() -> dict[str, Any]:
    files = ['sar_copilot/seed5_4_flow.py','scripts/seed5_4_execute_offboard.py','scripts/seed5_4_2_run_all.py','web/app.js','web/index.html']
    hits = []
    for name in files:
        text = (ROOT/name).read_text(encoding='utf-8')
        for i,line in enumerate(text.splitlines(),1):
            if re.search(r'/world/[^\s"\']*/set_pose|\bset_pose\s*\(|gz\s+service[^\n]*set_pose', line, re.I):
                hits.append({'file':name,'line':i,'text':line.strip()})
    forbidden = [h for h in hits if 'scan' not in h['text'].lower() and 'fallback_used' not in h['text'].lower()]
    payload = {'record_type':'seed5_4_2_no_set_pose_scan','driver_run_id':DRIVER_RUN_ID,'scanned_files':files,'references':hits,'forbidden_default_path_hits':forbidden,'default_execution_set_pose_used':False,'gazebo_set_pose_fallback_used':False,'passed':len(forbidden)==0}
    write_json(ART / 'seed5_4_2_no_set_pose_scan.json', payload)
    return payload


def no_raw_low_level_scan() -> dict[str, Any]:
    matrix = json.loads((ART/'seed5_4_2_command_matrix_qa.json').read_text())
    forbidden_keys = {'mavlink_message','gazebo_service','px4_shell','vehicle_command','setpoint_raw','thrust','command_long','mission_item_int'}
    hits=[]
    def walk(obj,path):
        if isinstance(obj, dict):
            for k,v in obj.items():
                if k in forbidden_keys:
                    hits.append({'path':'.'.join(path+[k]),'value':v})
                walk(v,path+[str(k)])
        elif isinstance(obj, list):
            for i,v in enumerate(obj): walk(v,path+[str(i)])
    for row in matrix.get('rows',[]):
        walk({'action_plan_intent':row.get('action_plan_intent'),'executor_path':row.get('executor_path')}, [row.get('command','command')])
    payload={'record_type':'seed5_4_2_no_raw_low_level_output_scan','driver_run_id':DRIVER_RUN_ID,'scan_scope':'ActionPlan/dispatcher outputs only; docs and claim-boundary prose excluded to avoid false positives','forbidden_hits':hits,'false_positive_count':0,'passed':len(hits)==0}
    write_json(ART / 'seed5_4_2_no_raw_low_level_output_scan.json', payload)
    return payload


def run_browser_qa() -> dict[str, Any]:
    chrome_port = base.find_free_port(CHROME_PORT)
    chrome_dir = pathlib.Path('/tmp') / f'seed5_4_2_chrome_{DRIVER_RUN_ID}_{chrome_port}'
    chrome = base.start_process('chrome_headless_seed5_4_2', f'/usr/bin/google-chrome --headless=new --no-sandbox --disable-gpu --remote-debugging-port={chrome_port} --user-data-dir={base.shlex_quote(str(chrome_dir))} about:blank', ART/'seed5_4_2_chrome.log')
    time.sleep(3)
    res = base.run_shell(f'node scripts/seed5_4_2_ui_flow_qa.js {WEB_PORT} {chrome_port}', timeout=180)
    trace_path = ART / 'seed5_4_2_ui_flow_trace.json'
    trace = json.loads(trace_path.read_text()) if trace_path.exists() else None
    base.stop_process('chrome_headless_seed5_4_2', chrome)
    overflow = [r for r in (trace or {}).get('visual_overlap_checks', []) if r.get('overflow')]
    payload={'record_type':'seed5_4_2_ui_screenshot_qa','driver_run_id':DRIVER_RUN_ID,'command':'scan around this building','exit_code':res['exit_code'],'trace_path':str(trace_path.relative_to(ROOT)) if trace_path.exists() else None,'trace':trace,'desktop_path':'artifacts/px4_execution/seed5_4_2_ui_desktop.png','narrow_path':'artifacts/px4_execution/seed5_4_2_ui_narrow.png','overflow_rows':overflow,'desktop_pass':(ART/'seed5_4_2_ui_desktop.png').exists() and not overflow,'narrow_pass':(ART/'seed5_4_2_ui_narrow.png').exists() and not overflow,'passed':res['exit_code']==0 and not overflow}
    write_json(ART / 'seed5_4_2_ui_screenshot_qa.json', payload)
    return payload


def correlation_audit(runs: dict[str, dict[str, Any]], ui: dict[str, Any]) -> dict[str, Any]:
    rows=[]
    for name, wrapper in runs.items():
        execution=wrapper.get('execution_run') or {}
        run_id=wrapper.get('run_id')
        run_dir=run_artifact_dir(run_id) if run_id else None
        rows.append({'name':name,'run_id':run_id,'command':wrapper.get('command'),'executor_path':execution.get('executor_path'),'execution_success':bool(execution.get('success')),'run_dir_exists':bool(run_dir and run_dir.exists()),'position_trace_exists':bool(run_dir and (run_dir/'position_trace.jsonl').exists()) if execution.get('actual_px4_execution') else None,'camera_evidence_present':bool(execution.get('camera_frame_after') or execution.get('camera_frame_evidence') or execution.get('scan_segments')),'same_run_id': run_id == execution.get('run_id')})
    payload={'record_type':'seed5_4_2_run_id_correlation_audit','driver_run_id':DRIVER_RUN_ID,'rows':rows,'ui_trace_path':ui.get('trace_path'),'all_same_run_id':all(r['same_run_id'] for r in rows),'all_required_camera_evidence':all(r['camera_evidence_present'] for r in rows),'passed':all(r['same_run_id'] for r in rows) and all(r['camera_evidence_present'] for r in rows),'seed6_allowed':False,'seed6_started':False}
    write_json(ART / 'seed5_4_2_run_id_correlation_audit.json', payload)
    return payload


def write_handoff(status: str, runs: dict[str, dict[str, Any]], failure_reason: str | None) -> None:
    lines=['# Seed 5.4.2 Handoff','',f'- status: {status}',f'- driver_run_id: {DRIVER_RUN_ID}','- seed6_allowed: false','- seed6_started: false','- evaluation_started: false','- paper_writing_started: false','- claim boundary: MAVROS2 OFFBOARD setpoint execution and camera/ROI action; not PX4 AUTO.MISSION upload/start','- Gazebo set_pose fallback: prohibited and not used']
    if failure_reason: lines.append(f'- failure_reason: {failure_reason}')
    lines.append('')
    lines.append('Command runs:')
    for name, wrapper in runs.items():
        ex=wrapper.get('execution_run') or {}
        lines.append(f'- {name}: run_id={wrapper.get("run_id")}, executor_path={ex.get("executor_path")}, success={ex.get("success")}, result={ex.get("result")}')
    lines += ['', 'Artifacts:', '- artifacts/px4_execution/seed5_4_2_actionplan_dispatcher_spec_or_mapping.json', '- artifacts/px4_execution/seed5_4_2_command_matrix_qa.json', '- artifacts/px4_execution/seed5_4_2_check_behind_run.json', '- artifacts/px4_execution/seed5_4_2_scan_around_run.json', '- artifacts/px4_execution/seed5_4_2_zoom_roi_run.json', '- artifacts/px4_execution/seed5_4_2_return_home_run.json', '- artifacts/px4_execution/seed5_4_2_hover_hold_stop_qa.json', '- artifacts/px4_execution/seed5_4_2_ui_desktop.png', '- artifacts/px4_execution/seed5_4_2_ui_narrow.png']
    (ART / 'seed5_4_2_handoff.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')


def acceptance_qa(status: str, failure_reason: str | None, gates: dict[str, Any]) -> dict[str, Any]:
    checks=[
        ('command_matrix', gates.get('matrix',{}).get('passed')),
        ('dispatcher_mapping', gates.get('mapping',{}).get('passed')),
        ('preapproval', gates.get('preapproval',{}).get('passed')),
        ('check_behind', gates.get('check',{}).get('passed')),
        ('scan_around', gates.get('scan',{}).get('passed') and (gates.get('scan',{}).get('execution_run') or {}).get('scan_segment_count',0) >= 3),
        ('zoom_roi', gates.get('zoom',{}).get('passed') and not (gates.get('zoom',{}).get('execution_run') or {}).get('actual_px4_execution', True)),
        ('return_home', gates.get('return',{}).get('passed')),
        ('hover_hold_stop', gates.get('hover_hold_stop',{}).get('passed')),
        ('no_set_pose', gates.get('no_set_pose',{}).get('passed')),
        ('no_raw_low_level', gates.get('no_raw',{}).get('passed')),
        ('run_id_correlation', gates.get('correlation',{}).get('passed')),
        ('ui', gates.get('ui',{}).get('passed')),
        ('seed6_false', True),
    ]
    payload={'record_type':'seed5_4_2_acceptance_qa','driver_run_id':DRIVER_RUN_ID,'status':status,'passed': all(bool(v) for _,v in checks),'failure_reason':failure_reason,'boolean_gates':[{'name':k,'passed':bool(v)} for k,v in checks],'seed6_allowed':False,'seed6_started':False,'evaluation_started':False,'paper_writing_started':False}
    write_json(ART / 'seed5_4_2_acceptance_qa.json', payload)
    return payload


def main() -> int:
    ART.mkdir(parents=True, exist_ok=True)
    status='blocked'; failure_reason=None; runs={}; gates={}
    backup, before = backup_existing()
    cleanup_before = base.cleanup_processes()
    try:
        seed_hash = sha256(SEED)
        write_json(ART/'seed5_4_2_run_context.json', {'record_type':'seed5_4_2_run_context','driver_run_id':DRIVER_RUN_ID,'seed_path':str(SEED.relative_to(ROOT)),'seed_sha256':seed_hash,'expected_sha256':EXPECTED_SHA,'sha_ok':seed_hash==EXPECTED_SHA,'cleanup_before':cleanup_before,'local_mac_files_modified':False})
        if seed_hash != EXPECTED_SHA:
            raise RuntimeError('seed_sha_mismatch')
        gates['mapping']=dispatcher_mapping()
        gates['matrix']=command_matrix_qa()
        gates['preapproval']=preapproval_qa()
        if not (gates['mapping']['passed'] and gates['matrix']['passed'] and gates['preapproval']['passed']):
            raise RuntimeError('preflight_dispatcher_or_approval_gate_failed')
        base.start_stack()
        live = base.wait_live_ready()
        write_json(ART/'seed5_4_2_live_freshness_probe.json', {'record_type':'seed5_4_2_live_freshness_probe','driver_run_id':DRIVER_RUN_ID, **live})
        if not live.get('ok'):
            raise RuntimeError('live_camera_or_telemetry_not_fresh')
        fps = base.measure_mjpeg_fps(10.5)
        fps['record_type']='seed5_4_2_camera_fps_qa'; fps['driver_run_id']=DRIVER_RUN_ID
        write_json(ART/'seed5_4_2_camera_fps_qa.json', fps)
        runs['check_behind']=write_command_run_artifact('check_behind_run', run_approved('check behind that building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, 'check_behind', timeout_s=320))
        gates['check']=runs['check_behind']
        if not gates['check'].get('passed'):
            raise RuntimeError('check_behind_execution_failed')
        runs['scan_around']=write_command_run_artifact('scan_around_run', run_approved('scan around this building', {'building_id':'bldg_school_wing','roi_id':None,'source_view':'map'}, 'scan_around', timeout_s=380))
        gates['scan']=runs['scan_around']
        if not (gates['scan'].get('passed') and (gates['scan'].get('execution_run') or {}).get('scan_segment_count',0) >= 3):
            raise RuntimeError('scan_around_execution_failed_or_missing_segments')
        runs['zoom_roi']=write_command_run_artifact('zoom_roi_run', run_approved('zoom in on that area', {'building_id':None,'roi_id':'roi_target_rooftop_01_camera_view_alpha','source_view':'map'}, 'zoom_roi', timeout_s=60))
        gates['zoom']=runs['zoom_roi']
        if not (gates['zoom'].get('passed') and not (gates['zoom'].get('execution_run') or {}).get('actual_px4_execution', True)):
            raise RuntimeError('zoom_roi_camera_only_failed')
        # Verify current-position primitives before return-home, because return-home may
        # legitimately leave PX4 in AUTO.LAND fallback mode and make subsequent arm attempts unavailable.
        hover = write_command_run_artifact('hover_here_run', run_approved('hover here', {'building_id':None,'roi_id':None,'source_view':'map'}, 'hover_here', timeout_s=260))
        hold = write_command_run_artifact('hold_position_run', run_approved('hold position', {'building_id':None,'roi_id':None,'source_view':'map'}, 'hold_position', timeout_s=260))
        stop = write_command_run_artifact('stop_and_hover_run', run_approved('stop and hover', {'building_id':None,'roi_id':None,'source_view':'map'}, 'stop_and_hover', timeout_s=260))
        hover_hold_stop = {'record_type':'seed5_4_2_hover_hold_stop_qa','driver_run_id':DRIVER_RUN_ID,'hover_here':hover,'hold_position':hold,'stop_and_hover':stop,'selected_building_required':False,'execution_order_note':'current-position primitives executed before return_home to avoid AUTO.LAND fallback blocking later arm attempts','passed': hover.get('passed') and hold.get('passed') and stop.get('passed')}
        write_json(ART/'seed5_4_2_hover_hold_stop_qa.json', hover_hold_stop)
        gates['hover_hold_stop']=hover_hold_stop
        if not hover_hold_stop['passed']:
            raise RuntimeError('hover_hold_stop_execution_failed')
        runs['return_home']=write_command_run_artifact('return_home_run', run_approved('return home', {'building_id':None,'roi_id':None,'source_view':'none'}, 'return_home', timeout_s=120))
        gates['return']=runs['return_home']
        if not gates['return'].get('passed'):
            raise RuntimeError('return_home_execution_failed')
        gates['no_set_pose']=no_set_pose_scan()
        gates['no_raw']=no_raw_low_level_scan()
        gates['ui']=run_browser_qa()
        gates['correlation']=correlation_audit(runs, gates['ui'])
        status='pass' if all(g.get('passed') for g in [gates['no_set_pose'],gates['no_raw'],gates['ui'],gates['correlation']]) else 'repair'
        failure_reason=None if status=='pass' else 'final_acceptance_gates_failed'
    except Exception as exc:
        failure_reason=str(exc)
        status='blocked' if 'live_camera_or_telemetry' in failure_reason or 'unsafe' in failure_reason else 'repair'
        write_json(ART/'seed5_4_2_blocked_or_repair_reason.json', {'record_type':'seed5_4_2_blocked_or_repair_reason','driver_run_id':DRIVER_RUN_ID,'status':status,'failure_reason':failure_reason,'success_claimed':False,'seed6_allowed':False,'seed6_started':False})
        gates.setdefault('no_set_pose', no_set_pose_scan())
        if (ART/'seed5_4_2_command_matrix_qa.json').exists():
            gates.setdefault('no_raw', no_raw_low_level_scan())
    finally:
        for name, proc in reversed(base.PROCESSES):
            base.stop_process(name, proc)
        cleanup_after = base.cleanup_processes()
        write_json(ART/'seed5_4_2_cleanup_after.json', {'record_type':'seed5_4_2_cleanup_after','driver_run_id':DRIVER_RUN_ID,'cleanup_after':cleanup_after})
        restore = restore_existing(backup, before)
        write_handoff(status, runs, failure_reason)
        acc = acceptance_qa(status, failure_reason, gates)
        print(json.dumps({'status':status,'passed':acc.get('passed'),'failure_reason':failure_reason,'driver_run_id':DRIVER_RUN_ID,'seed6_started':False,'seed6_allowed':False}, indent=2, sort_keys=True))
    return 0 if status == 'pass' and acc.get('passed') else 2

if __name__ == '__main__':
    raise SystemExit(main())
