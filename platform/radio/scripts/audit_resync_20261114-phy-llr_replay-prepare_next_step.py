"""Local-only delivery plan for the next maintenance window; executes nothing."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
fo=read(ROOT/'audit_resync_20261114/timing/fo_continuous/built-manifest.json')
capture=read(HERE/'capture-source-proof.json');preflight=read(HERE/'offline-preflight-20261116.json');review=read(HERE/'capture-review-20261114.json')
assert fo['candidate_main_sha256']=='f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38'
assert capture['patch_sha256']==sha(HERE/'private-llr-capture-candidate.patch')
assert review['candidate_unchanged']['header_sha256']==sha(HERE/'nr_private_llr_capture.h')
assert preflight['all_passed']
own=preflight['adapters']['own'];vendor=preflight['adapters']['vendor'];base=fo['operation']+'/stage'
report={
 'date':'2026-11-16','scope':'Preparation only. No owned-host connection, production write, install or RF start. One read-only vendor scratch asset/ISA check.',
 'readiness':{'capture_patch_unchanged':True,'full_TU_compile_already_passed':True,'36_actual_library_readonly_tests_already_passed':True,'large_tests_repeated':False,
              'vendor_replay_assets_present_and_exact':True,'new_small_tests':{'bundle_guards':9,'receipt':'batch-guard-tests.json'},'combined_main_built':False,'launcher_integrated':False,'real_LLR_captured':False},
 'compatibility':{'conclusion':'No source/API overlap. FO modifies common PHY oscillator; capture inserts a copy in joined UE DLSCH completion. Both use the same existing decoder ABI/lib.',
   'FO_main':fo['candidate_main_sha256'],'FO_archive_path':base+'/libnr_phy_common.a','FO_archive_sha256':fo['candidate_archive_sha256'],
   'FO_archive_member_changed':'nr_phy_common.c.o','FO_other_members_identical':['nr_channel_compensation.c.o','nr_compute_llr.c.o'],
   'capture_target_source':'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c','capture_target_archive_member':'nr_dlsch_decoding.c.o',
   'baseline_capture_source_sha256':capture['baseline_sha256'],'capture_source_sha256':capture['preview_sha256'],
   'capture_header_sha256':sha(HERE/'nr_private_llr_capture.h'),'capture_patch_sha256':sha(HERE/'private-llr-capture-candidate.patch'),
   'preserve_PHY_archive_path':base+'/libPHY_NR_UE.a','preserve_PHY_archive_sha256':fo['active_phy_archive_before_sha256'],
   'preserve_nrue_object_path':base+'/nr-ue.c.o','preserve_nrue_object_sha256':fo['resync_object_sha256'],
   'decoder_library_unchanged':own['library_sha256'],'runtime_caveat':'FO and collector both add work. Cold copy after CRC can delay ACK. Capture run is diagnostic, never clean throughput acceptance.'},
 'minimum_build_window':[
   'Only after root declares RF off: verify actual nr_dlsch_decoding.c baseline6f157, current main and dependency hashes, and frozen FO/private PHY/nrue objects. Do not run full Ninja or overwrite its stale object cache.',
   'Copy the actual protected libPHY_NR_UE.a c3c383 into a new private operation. Obtain real compile argv for nr_dlsch_decoding.c; compile baseline copy and reproduce original member .text before any replacement.',
   'Link baseline using the FO common archive eb451, unchanged private PHY archive c3c383, nrue object5b2b and other recorded dependencies. It must reproduce exact f249 main before the capture change.',
   'Compile only capture TU with the new header search path. Replace exactly nr_dlsch_decoding.c.o in the copied PHY archive; assert every other archive member identical, including private sync and PRACH objects.',
   'Relink a new private main with FO common archive unchanged. Record exe/object/archive/header/source/dependency hashes, modes and uid/gid. No production installation is part of this plan.',
   'A later root-authorized install/registration must bind the combined main to every active existing identity gate without weakening them. Rollback order remains registry/helper first, then main/source; preserve the selected pre-capture FO baseline.'
 ],
 'minimal_launcher_work_not_done':{
   'explicit_flag':'Proposed --ue-private-llr-capture, own main only; reject reference and old pipeline variants. Do not enable through inherited environment.',
   'scrub_when_off':['OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR'],
   'env_when_on':{'OAI_PRIVATE_LLR_CAPTURE':'1','OAI_PRIVATE_LLR_DIR':'<owned-root>/private/llr-<unique-case>','DPDKRF_LDPC_INPUT_SHIFT':'0'},
   'directory':'Create a new empty0700 directory owned by actual UE process euid before constructor; do not reuse earlier cases.',
   'gates':['Exact combined main/source/header registry and mapped libldpc1d44 identity, PID/starttick/argv/cwd/parent, existing RF/PRACH/FO gates intact.','Exactly one PRIVATE_LLR_STATUS ready=1 max_records=12 collector_cpu=12 policy=OTHER copy_after_final_crc=1 from the current log inode. Reject ready0.','Verify collector exists on CPU12 CFS nice19 before accepting readiness; actual inputshift0 init/map gate remains required.','Write provenance from actual live identity checks, not user labels: main SHA, capture TU SHA, decoder mapped SHA, case/PID/starttick, FO flag, RX scale, MCS policy, source/registry hashes, and actual source of identity evidence.','After root normal stop, confirm own process gone and set radio_stopped=true from cleanup evidence; then read collector summary and raw artifacts.'],
   'provenance_required_by_existing_finalizer':['synthetic:false','identity_gate_passed:true','radio_stopped:true','exe_sha256:<actual combined main>','decoder_library_sha256:1d44...','source_sha256:4da3... (capture TU, not Git HEAD)']},
 'minimum_RF_trial_root_only':[
   'Use the selected validated FO setting and all current RF/thread/gain settings, with a short ordinary PDU+TCP diagnostic session. Do not combine new radio tuning with capture.',
   'Keep cap19 for the first minimal trial: the unchanged filter can obtain at most2 good+2 bad MCS19 records, which already targets the current19 cliff. A max21 diagnostic would be a separate explicit root decision if20/21 examples are needed.',
   'Capture starts at process initialization and selects first eligible outcomes, not specifically steady-state iperf. Bind RNTI/slot/TBS/G/record times to actual logs; small RRC TBs must not be mislabeled full-band data.',
   'Stop normally and collect private artifacts. Missing summary, pending slots, I/O errors, incomplete files or zero eligible records are diagnostic incompleteness, not evidence of no failures.',
   'Revert capture flag and verify clean baseline before any throughput acceptance run.'
 ],
 'offline_commands_on_idle_vendor':{
   'required_scripts':['finalize_capture.py','metadata.py','run_replay.py','batch_replay.py','offline-registry.json'],
   'staging':'Copy only complete private capture directory and verified provenance after RF stops into a new0700 vendor scratch directory; raw LLR and decoded data never enter Git/public evidence.',
   'finalize':['python3','finalize_capture.py','<private-capture-dir>'],
   'plan':['python3','batch_replay.py','<private-capture-dir>','--registry','offline-registry.json','--own-adapter',own['adapter_path'],'--own-library',own['library_path'],'--vendor-adapter',vendor['adapter_path'],'--vendor-library',vendor['library_path']],
   'execute':'Use the exact plan command plus --execute --output-dir <new-private-output-dir> --independent-on-failure. Default helper behavior is plan only.',
   'bounds':'At most24 shared decodes, plus at most24 independent-abort diagnostics. Each subprocess has15s timeout; normal actual decodes have previously been short. Output includes status/digests, no payload.',
   'asset_preflight':'offline-preflight-20261116.json confirms both native adapters/libs and required CPU flags; run_replay rechecks SHA/ISA before each execution.'},
 'interpretation':[
   {'observation':'Both offline decoders fail with same predecoder packed8 hashes','meaning':'Consistent with difficult/corrupted input or a shared algorithm limitation; does not prove RF alone.'},
   {'observation':'Own fails, vendor passes, packed8 hashes identical for executed CBs','meaning':'Focus on LDPC kernel/ISA/iteration/CRC behavior. Native ISA differs, so not a pure source-only comparison.'},
   {'observation':'Packed8 hashes differ for CBs both kernels actually executed','meaning':'Focus on deinterleaving/rate matching/quantization/metadata/ABI. Empty hashes from aborted CBs are not treated as equal evidence.'},
   {'observation':'Online fails but own serial replay succeeds','meaning':'Investigate live shared abort, task order/deadline/context or metadata freshness; not automatic proof CPU scheduling is the cause.'},
   {'observation':'Shared abort fails, independent-abort diagnostic succeeds','meaning':'Shared abort/path ordering affects the sampled result. Never use this as permission to ACK failed live data.'}],
 'known_non_claims':['No actual RF LLR exists yet.','Replay eliminates real-time scheduling and cannot certify air-interface conformance.','First-two sampling and possible queue drops cannot estimate full BLER.','Changing FO changes upstream LLR; replay compares decoders on the same stored input, not FO causal effectiveness.'],
 'files':{name:sha(HERE/name) for name in ['private-llr-capture-candidate.patch','nr_private_llr_capture.h','batch_replay.py','batch-guard-tests.json','offline-registry.json','offline-preflight-20261116.json']}}
(HERE/'next-step-20261116.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':'prepared_not_installed','FO_main':fo['candidate_main_sha256'],'capture_patch':capture['patch_sha256'],'offline_assets_verified':True,'new_tests':9,'owned_host_operations':0}))
