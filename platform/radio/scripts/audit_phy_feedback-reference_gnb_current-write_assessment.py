from pathlib import Path
import hashlib
import json

HERE=Path(__file__).resolve().parent
WORK=HERE.parents[1]
registry=json.loads((HERE/'reference_gnb_registry.json').read_text())
candidate=json.loads((HERE/'candidate-manifest.json').read_text())
tests=json.loads((HERE/'test-results.json').read_text())
files=['radio_session.py','platform_control.py','reference_gnb_manifest.py','reference_single_qos_guard.py',
       'reference_ngap_encoder_fix.py','prepare_reference_gnb.py','reference_vendor_io.py',
       'audit_vendor_rf/reference_readiness_gnb.json','audit_vendor_rf/reference_overlay_gnb_manifest.json',
       'audit_timing/mbuf_reuse/deployed-manifest.json']
report={
 'status':'local_review_only_no_deployment_no_RF_no_new_SSH',
 'conclusion':'Worth a current matched control. Reference gNB/current-I/O artifacts already exist; do not rebuild the complete stack.',
 'why_not_redundant':[
  'Earlier reference56 20.901Mbps/30s predates reliable own-UE control, GTP/PDCP/timer affinities, e6 and the registered current-I/O overlay.',
  'Cached supplier scheduler uses pf_dl/allocate_dl_retransmission; own scheduler has collect_dl_candidates and the external policy/QoS candidate path. They are not identical source.',
  'Equal FFT numerical output and runtime amplitude mapping do not imply equal scheduler, RLC/PDCP, LDPC or complete-stack timing.'
 ],
 'binary_binding':registry,
 'ABI_evidence':[
  'Overlay 660c was built against reference COMMON headers; dependency file and compiled sizeof/offsetof metadata recorded in reference_overlay_gnb_manifest.json.',
  'Overlay adapter source 7e03a7 is the same snapshot whose own binary 947fdd remains mapped in software156; reference ABI requires the overlay binary, never the own binary.',
  'Current lower 997d changes dpdkrf_lib.c mbuf candidate only, default OFF. Exported symbol sets are exactly equal; oai_if.c/drv_if.c/build flags remained protected.',
  'Read-only live gate hashes actual files and matches /proc maps device+inode, not just session manifest strings. It fixes every mapped Haswell DPDK dependency to software156 known hashes.'
 ],
 'known_reference_changes':['portable Haswell/AVX512-off build','adapter callbacks replaced by current-I/O overlay at runtime',
  'single-QoS guard explicitly rejects unsupported multi-QoS modification without silently acknowledging it',
  'NGAP response encoder removes duplicate/uninitialized IE and fixes unsuccessful-transfer cleanup'],
 'source_patch_limit':'The registered complete patch SHA is 3fdaf90b...51f7; full content is remote G/patches/reference-gnb-source.patch and was not cached. No claim that initial preparation script alone lists every final change. Helper verifies patch file hash live, and reference exe/libs are independently pinned.',
 'comparison_scope':'Full reference gNB stack versus own gNB, keeping own UE and transport. Reference single-QoS behavior excludes using this as final robotics multi-QoS deployment or as a PHY-only causal experiment.',
 'matched_commands':{
  'own_control':'python run_link_trial.py control160 --seconds 60 --congestion bbr --no-mcs-ceiling --no-harq-trace --no-mac-rate-diag',
  'reference':'python run_link_trial.py reference161 --seconds 60 --congestion bbr --no-mcs-ceiling --no-harq-trace --no-mac-rate-diag --gnb-reference',
  'assumptions':'Defaults are TX26, initialRX2/postRX1, hardwareFO, own UE e6, burstTX, SISO both, minK1=6, 8 LDPC iterations, normal UE RX thread, RLC6/PDCP6/GTPrx2/timer6, UPF8MiB restoration. If fixedRX1 desired, add --fixed-rx-shift 1 identically to both.'
 },
 'gates_and_patches':{
  'reference_gnb_live.py':'Read-only fixed registration; actual PID/start+supervisor/argv/cwd/netns/env/config; all critical mapped paths/hash/inode; four live tuned threads; no changed RF or service state.',
  'owned_thread_snapshot.py':'One reference-current-I/O branch delegates to the gate; all original own/UE paths unchanged.',
  'audit_timing/gtp_socket_snapshot.py':'One exact reference executable branch delegates to the same gate; owned UDP fd/inode and namespaces checks remain.',
  'run_controlled_case.py':'After tuning and UPF preparation, require reference gate success before measurement. Existing finally stop/UPF restoration remains.',
  'run_link_trial.py':'Explicit reference flag requires no-MCS-ceiling/no-HARQ; own reliable e6 retained. Reference disables unsupported MAC rate log; own control can use --no-mac-rate-diag.',
  'expected_live_limit':'No live gate was executed during this audit. Unexpected original source/library hashes, absent/nondeterministic reference thread names or helper permissions fail closed; do not bypass to collect apparently valid throughput.'
 },
 'verification':{'offline_tests':tests['count'],'all_passed':tests['status']=='all_offline_tests_passed',
  'original_root_files_unchanged':{p:hashlib.sha256((WORK/p).read_bytes()).hexdigest()==x['before_sha256'] for p,x in candidate['files'].items()},
  'no_full_build':True,'no_source_deployment':True},
 'source_hashes':{p:hashlib.sha256((WORK/p).read_bytes()).hexdigest() for p in files},
 'delivery':candidate,
 'must_not':[
  'Do not copy entire preview files over root modifications: apply the small .patch hunks only after reviewing latest context.',
  'Do not compare current capped/HARQ-instrumented best directly to reference with cap/diagnostics off; run the matching own control first.',
  'Do not interpret absent reference MAC_RATE_DIAG/HARQ output as zero errors.',
  'Do not reuse this exact997d registry after any lower-library rebuild, including zero-cache candidate; re-register only after an explicit reviewed identity/ABI change.'
 ]}
(HERE/'assessment.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'offline_tests':tests['count'],'gate_sha256':candidate['reference_gnb_live_sha256'],
                  'root_files_unchanged':all(report['verification']['original_root_files_unchanged'].values())}))
