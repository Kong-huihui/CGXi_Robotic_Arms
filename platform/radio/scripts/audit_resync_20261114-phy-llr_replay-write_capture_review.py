from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
tu=read(HERE/'capture-tu-build.json');ro=read(HERE/'readonly-input-results.json');proof=read(HERE/'capture-source-proof.json');ready=read(HERE/'tool-readiness.json')
assert tu['full_translation_unit_passed'] and tu['baseline_compile']['exit']==0 and ro['all_passed']
paths={
 'producer':'audit_resync_20261114/timing/source/ue/openair1/SCHED_NR_UE/phy_procedures_nr_ue.c',
 'decoder':'audit_harq_link/ldpc_input_shift/preview/openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_decoder.c',
 'deinterleave':'audit_timing/coding_boundary_audit/gnb/openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nr_rate_matching.c',
 'hook':'audit_resync_20261114/phy/llr_replay/capture_preview/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'}
report={
 'status':'LOCAL_REVIEW_CANDIDATE_FULL_TU_COMPILES_NO_PRODUCTION_DEPLOYMENT',
 'candidate_unchanged':{'patch_sha256':sha(HERE/'private-llr-capture-candidate.patch'),'header_sha256':sha(HERE/'nr_private_llr_capture.h'),'baseline_sha256':proof['baseline_sha256'],'candidate_TU_sha256':tu['candidate_source_sha256']},
 'input_lifetime':[
   {'source':paths['producer'],'lines':[1193,1242,1279],'fact':'Each codeword LLR array is allocated for this processing call, retained through dlsch procedure, then freed after return. Capture copies before return/free.'},
   {'source':paths['producer'],'lines':[724,728],'fact':'Unscrambling mutates LLR before calling nr_dlsch_decoding. Captured domain is post-unscrambling, not channel demodulator output.'},
   {'source':paths['decoder'],'lines':[133,135,152,192,199,291],'fact':'Per-CB rdata.llr aliases original LLR only as a read input. Deinterleave writes private harq_e; rate unmatch writes separate soft d; z and int8 l are private copies. Input-shift branch alters only packing of z, not original LLR.'},
   {'source':paths['deinterleave'],'lines':[430,454],'fact':'Qm6 path increments/reads f and writes e/e1..e5; does not store through the input pointer.'},
   {'source':paths['decoder'],'lines':[346,364],'fact':'All task_ans workers join before decoder returns0 and processedSegments is recomputed.'},
   {'source':paths['hook'],'lines':[238,249,305,315,389],'fact':'Hook is reachable only after successful decoder API return, joined CB outcomes, global TB CRC when C>1, and zero-PDU rejection. It copies the original post-unscramble buffer without changing decodeResult or ACK.'}],
 'actual_library_read_only_tests':{'cases':36,'all_passed':True,'inputs':['real-encoder ideal nonzero LLR','seeded random int16 LLR','zero LLR'],'mcs':[19,20,21],
   'modes':['whole-TB shared abort','per-CB independent abort'],'method':'All LLR input pages are mmap allocated then mprotect(PROT_READ) before calling actual own/vendor coding wrapper and LDPC kernel. Both return without write faults; before/after SHA identical. Ideal accepts, random/zero reject under normal CRC/zero-PDU rules.',
   'library_sha256':ro['library_sha256'],'limit':'Selected fresh RV0 serial configurations only; no actual RF PDSCH samples, no broad LDPC/PHY conformance or live race exclusion.',
   'fixture_correction':'Initial auxiliary fixture mistakenly free()d its mmap buffer on teardown; corrected to munmap. That failed fixture was not evidence of a decoder write; original evidence retained privately.'},
 'full_TU_compile':{'passed':True,'baseline_also_compiled':True,'host':'idle supplier scratch','receipt':'capture-tu-build.json','header_provenance':'10 supplemental headers matched exact sealed ownUE source guard hashes; supplier mismatches were rejected, only missing counterparts read from ownGNb mirror. No ownUE connection.',
 'runtime_link_not_done':True,'current_live_source_apply_check_not_done':True},
 'default_OFF':{'semantic':'Unset/anything other than exact enable1 returns in constructor before allocation/thread creation. In decoding, two disabled atomic-load branches and a private bool do not change decoder arguments, existing CRC, HARQ fields, LLR or outputs.',
 'not_claimed':'OFF is not a byte-identical executable or zero-cycle path: extra constructor/checks and code layout can affect timing. Full clean radio baseline and mapped-binary/source/library gates are still needed before interpreting an ON run.',
 'existing_tests':'10 standalone normal/disabled/invalid-directory/stress tests including ASan/UBSan; 25 metadata/file contract tests.'},
 'bounds':{'records':12,'buffers':4,'max_G':400000,'preallocated_LLR_bytes':3200000,'max_LLR_disk_bytes':9600000,
 'filters':'table0 MCS19..21, Qm6, one layer, RV0, first_rx1, cleared soft history, input shift0; first two accepted and first two failed outcomes per MCS.',
 'producer':'Four bounded slot-CAS attempts, at most two quota-CAS attempts; metadata+memcpy only, no allocation/file I/O/hash/mutex/wait.',
 'collector':'CFS CPU12 nice19, private directory owner/euid with0700; files0600/O_EXCL/O_NOFOLLOW; counters expose queue drops, errors and pending slots.',
 'timing_limit':'Copy after CRC can delay ACK and later work; this is a diagnostic trial, never clean throughput acceptance. Deterministic first-outcome samples are biased, not full BLER.'},
 'metadata_review':{'G_and_E':'Each per-CB E and R comes from actual local TB_parameters; sumE=G and completion bitmap/count must agree; finalized metadata rederives segmentation/E/R and binds raw SHA.',
 'outcomes':'online_tb_crc_ok is the full decode chain result before zero-PDU rejection, not a claim global CRC was evaluated when CBs failed. completed[] describes observed decoder completion, not an independent identification of physically corrupted CBs.',
 'history':'Fresh-history guard prevents treating RV2 or combined HARQ as a standalone RV0 capture. Historical decoder sources/ABIs are explicitly separate.'},
 'remaining':['Fresh actual source/hash check during future RF-off maintenance.','Isolated full main baseline reproduction and candidate link preserving current resync/sync-gain/PRACH/FO objects.','Launcher exact main+lib SHA, env and private directory gates; actual enabled status; normal shutdown collection/finalize checks.','Real RF LLR acquisition and paired decoder replay.'],
 'source_hashes':{name:{'path':p,'sha256':sha(ROOT/p)} for name,p in paths.items()},'production_modified':False,'RF_started':False}
(HERE/'capture-review-20261114.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
ready['source_patch_check']['full_TU_compile']=True;ready['source_patch_check']['TU_compile_receipt']='capture-tu-build.json'
ready['read_only_input_library_test']={'all_passed':True,'cases':36,'receipt':'readonly-input-results.json','scope':report['actual_library_read_only_tests']['limit']}
ready['remaining']=[s.replace('Full production nr_dlsch_decoding.c translation-unit build and actual-source apply check remain required before capture deployment.','Full candidate TU compiled successfully in vendor scratch with exact ownUE-matching headers; current live source apply check and isolated main link remain required before deployment.') for s in ready['remaining']]
ready['latest_review']='capture-review-20261114.json'
(HERE/'tool-readiness.json').write_text(json.dumps(ready,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'candidate_unchanged':report['candidate_unchanged'],'readonly_library_cases':36}))
