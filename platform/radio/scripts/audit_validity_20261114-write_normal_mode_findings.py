"""Sanitized local evidence synthesis; never accesses hardware or writes logs."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).resolve().parent
def read(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
def proof(p):return {'path':p,'sha256':hashlib.sha256((ROOT/p).read_bytes()).hexdigest()}
normal=read('evidence/normal183-state-control/result.json')
capture=read('private_snapshots/iq_current/iqpost184/ue/capture.json')
phy=read('audit_resync_20261114/phy/iq_mbuf/iqpost184-dc-aware.json')
sources=['private_snapshots/restart_source/vendor_ue/9-uiPlot.c','private_snapshots/restart_source/vendor_ue/12-dpdkrf_lib.h','vendor_rf_ue_control.h','audit_validity_20261114/normal_once_candidate/vendor_rf_ue_control.h','audit_validity_20261114/normal_once_candidate/ue_normal_once_probe.c']
result={
 'schema':1,
 'scope':'Normal51 command handling and safe follow-up; no further hardware actions authorized or executed by this analysis.',
 'facts':{
  'normal183_exit':normal['exit'],'production_unchanged':normal['production_unchanged'],
  'normal183_lower_submissions':1,'normal183_retries':0,
  'normal183_before_state':normal['states'][0],
  'normal183_after_state_available':False,
  'normal183_failure':'ack_state_timeout after 1.5s; attempts2 includes preceding GET1 and normal1. The counter proves lower submission, not NIC transmission or applied hardware state.',
  'iqpost184_control_state_verified':capture['control_state_verified'],
  'iqpost184_samples_per_channel':capture['samples_per_channel'],
  'iqpost184_generation_categories':capture['categories'],
  'iqpost184_first_sample':capture['first_sample'],
  'iqpost184_epoch_above_2pow43':capture['first_sample']>2**43,
  'iqpost184_channels':[{'channel':c['channel'],'ac_rms_complex':c['statistics']['ac_rms_complex'],'iq_sha256':c['iq_sha256']} for c in phy['channels']],
  'iqpost184_offline_sync_candidates':[p for r in phy['records'] if r['channel']==0 and r['nid2']==0 for p in r.get('peaks',[])[:2]],
 },
 'interpretation':[
  'Exact DC in sampled raw NIC payloads and full host captures preceded the single normal51 intervention. Subsequent original-lower capture has nonzero AC power and two strong PCI0 PSS/SSS candidates spaced approximately20ms. This supports a normal-mode-related recovery, without proving the firmware internal failure mode.',
  'No normal ACK was observed before the reliable queue deadline. Missing ACK did not imply no effect. Do not repeat the command to obtain an ACK.',
  'Temperature had already returned to48/56/57 before normal51; temperature alone does not establish RF sleep.',
  'The recovered UE stream retains sample epoch above2^43. Counter reset was unnecessary for the observed recovery; do not attribute it to an epoch reset.',
  'Header source documents debugMode51 as normal work but does not define ACK timing or whether GET debugMode is a latched state. No firmware implementation was available. The exact reason for the missing ACK remains unproven.',
 ],
 'source_findings':[
  {'path':sources[1],'location':'PC_MSG_SET_HW.debugMode/radioKeepAlive/saveDefault','finding':'51 normal work; other debug codes separately stop/restart/calibrate. Keepalive is a separate encoded field; no persistent write is required for normal51.'},
  {'path':sources[0],'location':'onCmdSetHw and task polling around lines206,249-258','finding':'Generic UI forwards SET_HW to setCtrlMsg and later polls getCtrlMsg; no normal-specific guaranteed ACK latency or retry semantics.'},
  {'path':'vendor_rf_ue_control.h','location':'uec_tick','finding':'General reliable idempotent SET queue has1.5s deadline and up to6 attempts. The private normal extension suppresses all retries for normal51; production code unchanged.'},
 ],
 'safe_initialization_design':{
  'status':'Design only; current sealed probe remains unchanged and no production integration performed.',
  'normal_is_not_a_regular_retried_set':True,
  'sequence':[
   'Confirm own radio processes stopped; verify exact executable/private lower/source hashes and registered board/version/four-word DNA, supported rate and approved carrier before any command.',
   'Persist a per-device diagnostic action record before submitting the zeroed debugMode51 command. Across cancellation or process restart, classify prior submission as possible effect and do not automatically submit again.',
   'One lower submission only. Normal reply is optional diagnostic evidence, not the only success criterion. Preserve submission/ACK/status separately; an unacknowledged normal must never be marked state_verified.',
   'End the normal-only process rather than fabricating completion in the reliable SET queue. Existing probe exits134 after its bounded deadline. A future dedicated one-shot API could report submitted_unknown without SIGABRT, but must not advance a normal transaction as though it had an ACK.',
   'Use a new bounded GET-only process with production60ec after the one-shot process has fully exited. GETs may retry within their existing bound; never repeat normal. The process configures the NIC and returns zero IQ, so it is not electrically passive.',
   'If GET identity and expected settings match, use original-lower bounded IQ capture and packet/generation validation. Require nondegenerate AC signal and credible repeated synchronization candidates; only a subsequent PDU and receiver-side traffic test establishes usable service.',
   'If GET or IQ remain unavailable, stop with outcome unknown/unrecovered and retain evidence. No flash, keepalive change, calibration, host reboot or alternate reset is implied.',
  ],
  'waiting_bound':'No vendor-defined normal latency was found. Any future2-10s observation bound is an experiment policy, not a firmware timing guarantee. Current command is not to be repeated or stretched retroactively.',
  'current_followup':'Root is performing legal100MHz recovery/access testing. No additional SSH or controls from this analysis.',
 },
 'evidence':[proof(p) for p in sources+['evidence/normal183-state-control/result.json','audit_validity_20261114/normal-once-scratch-build.json','audit_validity_20261114/normal-once-final-verification.json','audit_resync_20261114/phy/iq_mbuf/raw182-independent.json','audit_resync_20261114/phy/iq_mbuf/iqpost184-independent.json','audit_resync_20261114/phy/iq_mbuf/iqpost184-dc-aware.json']],
}
target=OUT/'normal183-followup-analysis.json';target.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'output':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'controls_executed':False}))
