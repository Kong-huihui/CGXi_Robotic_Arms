"""Local audit of the existing full-GET candidate; never executes it."""
from pathlib import Path
import hashlib,json,re
ROOT=Path(__file__).resolve().parents[1]
paths={
 'probe':'audit_resync_20261114/timing/gnb_full_state/gnb_full_state_get.c',
 'abi':'audit_resync_20261114/timing/gnb_full_state/gnb_control_state_abi.h',
 'receipt':'audit_resync_20261114/timing/gnb_full_state/gnb-full-state-build.json',
 'build':'audit_resync_20261114/timing/gnb_full_state/build_scratch.py',
 'control':'audit_timing/mbuf_reuse/current_source/drv_if.c',
 'startup':'audit_timing/mbuf_reuse/current_source/OAI_IF/oai_if.c',
 'old_runner':'run_gnb_state_observation.py',
}
def load(k):return (ROOT/paths[k]).read_text(encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
receipt=json.loads(load('receipt'));probe=load('probe');control=load('control');startup=load('startup')
assert sha(ROOT/paths['probe'])==receipt['source_sha256']
assert sha(ROOT/paths['abi'])==receipt['header_sha256']
assert sha(ROOT/paths['control'])==receipt['protected_sha256']['/home/yuzhuo/fix_oran/hardware_migration_20261113/driver-source/drv_if.c']
assert receipt['executable_sha256']=='31a9c384942768801b97c50e8231fa523df51057955cd1f56b9f627a6d8811fa'
assert 'ctrl_update(NULL);' in startup and 'int bytes=onCmdSetHw(&request,&reply)' in probe
assert '(waitCnt % 1000) == 0 && waitCnt <= 5000' in control
assert re.search(r'int ctrl_update\(\).*?pp->writeEnable = 0;',control,re.S)
assert 'pp->ethType = 2222;' in control
assert 'dpdk_device_start(4,6,5000,1,1,1,0);' in probe
assert 'alarm(15)' in probe and 'dpdk_control_message_size()!=sizeof(request)' in probe
report={
 'schema':1,'date':'2026-11-16','decision':'DO_NOT_EXECUTE_EXISTING_31a9_FOR_PASSIVE_SINGLE_GET_COMPARISON',
 'decision_reason':'Existing candidate is a bounded active transport probe, not one no-retry passive GET. Parent chose to preserve the working hardware state and prioritize normal-launch CUBIC/burst/FO/LLR experiments.',
 'actions_this_review':{'local_source_and_receipt_only':True,'SSH':False,'EAL':False,'GET_or_SET_sent':False,'production_changed':False,'new_probe_built':False},
 'registered_artifact':{'stage':receipt['stage'],'executable':receipt['executable'],'sha256':receipt['executable_sha256'],
                        'original_build_was_only_selftest':receipt['EAL_started'] is False and receipt['RF_control_sent'] is False,
                        'lower_sha256':'997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'},
 'actual_request_path':[
  'probe --observe initializes EAL, acquires active gNB NIC, and calls dpdk_device_start(4,6,5000,1,1,1,0).',
  'dpdk_device_start clears host RX/TX rings, starts the existing lower poll/zero-IQ data return path, and calls ctrl_update(NULL).',
  'ctrl_update creates startup GET with writeEnable=0 and all mutation fields zero; ctrl_msgSend assigns ethType2222 (transport indication).',
  'After accepted startup identity, the probe calls onCmdSetHw once with a second full GET request, ID0x474e4201.',
  'Lower callback retries a pending non-reboot request at waitCnt1000/2000/3000/4000/5000. Probe has no application retry loop, but does not disable those lower retries.'
 ],
 'command_count':{'logical_GET_requests_in_success_path':2,'application_additional_GET_calls':1,
                  'lower_retry_budget_each_pending_request':5,
                  'lower_queue_theoretical_total_submission_bound':12,
                  'bound_note':'Upper bound from queue policy, not an observed count. The additional synchronous call usually returns within100×10us nanosleep attempts plus scheduler delay, so its process may exit before a retry. Startup waiting can span retries.',
                  'configuration_SETs_found_on_attl0_path':0,'restart_calls':0,'saveDefault_calls':0,'flash_calls':0},
 'bounds_and_identity':{
  'internal_alarm_seconds':15,'post_device_start_identity_wait_seconds':5,
  'strict_reply':'header/cmd/reqId/tail and board4/hardware82605/FPGA20260907; exact1136-byte ABI',
  'scope':'Guard validates the reply envelope and expected board model/version, not cryptographic transaction authenticity or full FPGA implementation.',
  'RF_off_guard':'The C observe path only advertises requires_RF_off; it does not inspect /proc. The build script checks no radios only at build time. Old run_gnb_state_observation.py checks both hosts but targets a different restart-wrapper executable, so it is not a ready launcher for31a9.',
  'loader':'dladdr(onCmdSetHw) checks exact lower path and ABI size; the original build receipt seals dependencies. A future runner would still need actual runtime mapped inode/hash checks and cleared inherited experiments.'},
 'nonpassive_side_effects_and_unknowns':[
  'No configuration mutation opcode was found on this attl0 path, and the GET writeEnable bit is zero. This supports configuration-read intent, not a claim of zero hardware interaction.',
  'Starting EAL/NIC queues and returning zero-IQ DATA packets changes link traffic and heartbeat/idle conditions. It may reset a firmware idle timer or wake a datapath; the driver does not document or expose all such FPGA behavior.',
  'GET shares command0x56781111 with SET but writeEnable0. Host source has no evidence that the GET intentionally clears RF gain/calibration or counters; firmware source/GET side-effect specification was not available, so no guarantee that transient flags/counters are non-clearing can be made.',
  'Exiting the process stops host polling/heartbeats but does not send a board RF-off command, restore NIC state, or prove analog TX disabled. Zero-IQ payload is not equivalent to RF-off.',
  'The earlier UE normal51 probe is distinct: it deliberately submitted a state-changing operating-mode command before timeout. Its outcome must not be attributed to a pure GET.',
 ],
 'available_extra_fields':['device_sleep_raw','rf_cali_mode','osc_auto_adj_raw','osc_auto_adj_low16','clock_mode','data_rate','temperature','trig_out2','gps_clock_counters','trigger_clock_counters'],
 'remaining_uncertainty':'state193 omitted several fields; mode0 semantics and internal RF calibration/filter state remain unproven. This report does not relabel them correct or defective.',
 'future_low_interference_option':'If necessary later, serialize these extra fields from the already accepted ordinary-launch startup control reply using a default-off cold-path observer. That would require its own reviewed candidate but no new GET, EAL cycle, reset, calibration or RF-setting sequence. No such candidate is built or installed in this task.',
 'artifact_hashes':[{'name':k,'path':p,'sha256':sha(ROOT/p)} for k,p in paths.items()],
}
p=ROOT/'audit_validity_20261114/gnb-full-get-independent-review-20261116.json'
p.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'review':str(p),'sha256':sha(p),'decision':report['decision'],'local_consistency_assertions':'passed'}))
