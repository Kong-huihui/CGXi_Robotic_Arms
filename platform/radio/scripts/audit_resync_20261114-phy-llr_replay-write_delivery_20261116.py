"""Seal the local executable preparation and truthful remaining RF-off checks."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
capture=read(HERE/'capture-review-20261114.json');tests=read(HERE/'integration-glue-tests.json')
offline=read(HERE/'offline-diagnostics-build.json');patch=read(HERE/'integration_20261116_v7/patch-manifest.json')
assert tests['passed']==54 and offline['all_passed'] and offline['protected_unchanged']
assert all(sha(ROOT/name)==value['source_sha256'] for name,value in patch['files'].items())
files=['build_fo_llr_isolated.py','private_llr_runtime.py','seal_runtime.py','prepare_runtime_patch.py','collect_private_capture.py',
 'stage_and_replay.py','batch_replay.py','analyze_llr.py','finalize_capture.py','metadata.py','run_replay.py',
 'nr_private_llr_capture.h','private-llr-capture-candidate.patch','decoder_adapter_diagnostics.c',
 'offline-registry.json','offline-diagnostics-registry.json','offline-diagnostics-build.json','integration-glue-tests.json',
 'test_integration_glue.py','batch-guard-tests.json','integration_20261116_v7/launcher-capture.patch','integration_20261116_v7/patch-manifest.json']
report={
 'status':'LOCAL_EXECUTABLE_PREPARATION_COMPLETE_NOT_BUILT_INSTALLED_OR_RF_CAPTURED',
 'date':'2026-11-16','owned_host_connections':0,'RF_started':False,'root_launcher_files_modified':False,
 'actual_work':['Local isolated-build/runtime/seal/launcher-patch/collection/replay tools prepared.',
   'One supplier read-only asset preflight and one isolated supplier adapter-statistics build/test; original libraries and adapters unchanged.'],
 'ready':{'capture_C_patch_unchanged':True,'previous_complete_TU_compile':True,'previous_36_readonly_actual_library_cases':True,
   'new_glue_cases':tests['passed'],'new_bundle_cases':9,'new_statistical_adapter_comparisons':6,
   'real_LLRS_available':False,'combined_main_built':False,'runtime_template_sealed_to_real_combined_main':False},
 'capture_contract':{'records':12,'buffers':4,'preallocated_LLR_bytes':3200000,'maximum_persisted_LLR_bytes':9600000,
   'MCS_table':0,'MCS':[19,20,21],'RV':0,'first_rx':1,'layers':1,'Qm':6,'input_shift':0,
   'copy_point':'Normal joined decoder completion after existing global TB CRC and all-zero-PDU rejection; original post-unscrambling/pre-deinterleave int16 input is copied.',
   'selection':'First two successes and first two failures per MCS from process initialization, not specifically steady iperf.',
   'rate_diagnostic_scope':'Instrumented ACK timing; never a clean throughput acceptance trial.'},
 'no_HARQ_scope':{'decision':'Explicit root-approved --no-harq-trace required for capture; no change to original capture C/header.',
   'reason':'HARQ collectors also use CPU12/CFS/nice19 and original LLR collector has no unique name.',
   'ON_gate':'Exactly one matching actual collector, one current-log ready marker, actual environment/registry/main/source/decoder/lower and existing radio identity gates.',
   'OFF_matched_gate':'Same combined main and no-HARQ profile: actual capture variables absent, no ready record, zero CPU12/CFS/nice19 collectors.',
   'other_OFF_runs':'With HARQ enabled, helper verifies capture env/log disabled but explicitly does not claim absence of similarly scheduled collectors.'},
 'build':{'entrypoint':'build_fo_llr_isolated.py','default':'Read-only inspect; root must first declare RF off.',
   'actual_command':'python3 build_fo_llr_isolated.py --active-main f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38 --fo-inventory <sealed-fo-build-inventory.json> --build',
   'minimum_inputs':['capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c','nr_private_llr_capture.h','build_fo_llr_isolated.py','sealed FO build-inventory.json'],
   'safeguards':['RF/supervisor/concurrent-build absence; exact actual unique TU command from ninja -t commands, no Ninja build.',
     'Baseline capture TU compiles to the frozen archive member text; three private link overrides reproduce exact f249.',
     'Replace only nr_dlsch_decoding.c.o; all42 other PHY archive members and FO/nr-ue link inputs remain identical.',
     'Protect all prior sealed inputs and actual dependency files by SHA/mode/uid/gid/mtime before and after; isolated outputs only.'],
   'future_site_check':'Actual nr_dlsch compiler command has not yet been read from current UE; builder obtains and validates it in the authorized RF-off window.'},
 'install_and_rollback':{'owner':'timing_audit/root','candidate':'audit_resync_20261114/timing/fo_llr_transaction/',
   'requires':'Real new build receipt, active FO main f249, exact current three registry/two helper snapshots; no placeholder candidate SHA.',
   'sequence':['Review receipt and seal plan; install only source/header/main while RF off.',
     'Register sync/PRACH/FO main bindings, dependent helper hashes, capture registry/helper, and coordinate same local/control-host helpers.',
     'Root applies the narrow launcher patch, preserving current burst guards; perform strict default-OFF and ON checks.',
     'On rollback restore all bindings/helpers FIRST, then main/source/header to exact selected f249 baseline; never overwrite foreign changes.'],
   'runtime_template_sha256':sha(HERE/'private_llr_runtime.py'),'sealer_sha256':sha(HERE/'seal_runtime.py')},
 'launcher_patch':{'active':'integration_20261116_v7/launcher-capture.patch','sha256':patch['patch_sha256'],
   'supersedes':['integration_20261116','integration_20261116_v2','integration_20261116_v3','integration_20261116_v4','integration_20261116_v5','integration_20261116_v6'],
   'preserves':'Latest root two-phase RX burst live pending and after-stop final proof for every recovered gNB, paired pre/followup measurements, FO and zero-cache. Capture itself excludes added measurement phases; ordinary non-capture forwarding remains identical.',
   'root_apply_only':True,'default_no_capture':'Inherited capture variables scrubbed; no capture flag forwarded unless explicit.',
   'diagnostic_flags':['--private-llr-capture','--ldpc-input-shift','0','--no-harq-trace'],
   'additional_existing_profile':'Own rebuilt Haswell UE, softwareFO1/fixedRX1/private sync2/registered PRACH coefficient; chosen continuousFO flag unchanged.'},
 'after_normal_radio_stop':[
   'Controller postflight uses the already authenticated bridge to validate the live proof and exited original PID generation, require complete collector summary, then write provenance. Do this before registry/main rollback.',
   'Default-plan collection: python collect_private_capture.py --case <case> --output private_snapshots/llr/<case>. Add --execute-after-rf-off only after root confirms cleanup; a fresh remote read-only RF-off check precedes transfer.',
   'Collector copies only bounded case files via sudo read, no permission change; finalizes local metadata and validates digests, record counts, bounds, pending/error counters and immutable provenance.',
   'Default-plan replay: python stage_and_replay.py private_snapshots/llr/<case> --output private_snapshots/llr/<case>-replay. Add --execute to stage in a fresh vendor0700 scratch and run exact own/vendor adapters serially.',
   'Replay includes per-input sign/zero/amplitude/Qm-position/CB stats, actual packed8 non-filler/puncture boundary occupancy, normal real CRC/zero-PDU rejection, output digests and optional per-CB independent-abort diagnostics for failures.',
   'No raw LLR or decoded payload enters Git. Preserve original private files; publish only compact aggregate conclusions and hashes.'
 ],
 'sample_adequacy':{'report':'Every record reports actual MCS/TBS/G/PRB/symbols/frame/slot/copy time/outcome.',
   'prespecified_high_resource_threshold_PRB':250,
   'if_no_failed_large_TB':'Report sample insufficient to diagnose the high-rate cliff; do not infer healthy PHY from startup small/successful TBs. A repeat under documented offered load is a separate root decision.'},
 'offline_new_statistics':{'source_sha256':offline['source_sha256'],'stage':offline['stage'],
   'adapters':{row['name']:row['sha256'] for row in offline['builds']},
   'test_scope':'Six current/native real-library MCS19 ideal/random/zero comparisons: every existing result field and packed SHA identical except elapsed time.',
   'non_claim':'Int8 boundary occupancy is not proof every boundary value clipped; filler and puncture are excluded. Pre-unmatch int16 statistics alone cannot quantify post-unmatch clipping.'},
 'interpretation_limits':['Same RF input can distinguish online versus serial outcomes; it does not reproduce real-time execution.',
   'Own/vendor native kernels use different ISAs, so a difference is not automatically source-only.',
   'No known transmitted reference bits: sign or Qm-position imbalance alone cannot prove sign/order errors.',
   'Shared-abort skipped CBs are not independent failures; empty packed8 hashes never count as agreement.',
   'Failed decoded output digests are not compared as valid payloads; accepted results still require true CRC and zero-PDU rules.',
   'FO changes upstream input. Replaying one fixed input does not directly establish FO causal benefit.'],
 'files':{name:sha(HERE/name) for name in files}
}
for candidate in sorted((ROOT/'audit_validity_20261114').glob('*noisy*decoder*20261116.json')):
    report.setdefault('independent_parent_noise_evidence',[]).append({'path':str(candidate.relative_to(ROOT)).replace('\\','/'),'sha256':sha(candidate),
      'scope':'Parent-reported matched quantized BI-AWGN vectors, not actual RF/realtime. See original evidence for exact matrix and counts.'})
(HERE/'delivery-20261116.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'status':report['status'],'tests':{'glue':tests['passed'],'bundle':9,'new_actual_library_comparisons':6},
 'runtime_sha256':report['install_and_rollback']['runtime_template_sha256'],'patch_sha256':patch['patch_sha256']}))
