from pathlib import Path
import hashlib,importlib.util,json
ROOT=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
manifest=json.loads((ROOT/'manifest.json').read_text())
checks=json.loads((ROOT/'c-harness-results.json').read_text())
compile_check=json.loads((ROOT/'full-driver-stdin-compile-result.json').read_text())
guards=json.loads((ROOT/'deployment-guard-test-results.json').read_text())
assert checks['status']=='pass' and compile_check['result']['exit']==0 and guards['all_pass']
spec=importlib.util.spec_from_file_location('verify',ROOT/'verify_gnb_tx_zero_cache.py');v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
good='''DPDKRF_GNB_TX_ZERO_CACHE enabled private=64 objects=40960 initial=DIRTY; active/CTRL invalidate
DPDKRF_GNB_TX_ZERO_CACHE_FIRST_DATA eligible=1 pool_same=1 private=64 data_off=128 buf_len=9874 evidence=first_DATA_only
DPDKRF_GNB_TX_ZERO_CACHE_FIRST_CACHED_UNUSED bank=7 skipped_bytes=8192 payload_all_zero=1 evidence=first_cache_hit_only
'''
cases=[('valid',good,True),('enabled-only',good.splitlines()[0],False),('fallback',good+'DPDKRF_GNB_TX_ZERO_CACHE fallback=sticky_original_writes',False)]
for label,old,new in [('wrongbank','bank=7','bank=0'),('notzero','payload_all_zero=1','payload_all_zero=0'),('noteligible','eligible=1','eligible=0'),('private','private=64','private=0'),('nohit','FIRST_CACHED_UNUSED','NOT_CACHED_UNUSED'),('smallbuf','buf_len=9874','buf_len=100')]:cases.append((label,good.replace(old,new),False))
verified=[]
for name,text,want in cases:
 r=v.verify(text);assert r['verified']==want,(name,r);verified.append({'name':name,'pass':True,'expected':want})
(ROOT/'verifier-test-results.json').write_text(json.dumps(verified,indent=2)+'\n')
model=json.loads(checks['checks'][1]['stdout'].splitlines()[-1])
manifest.update(status='review_ready_default_off_not_deployed',full_translation_unit_compiled=True,
    sanitizer_tests_passed=True,packet_byte_cases=model['packet_byte_cases'],
    source_guard_count=len(json.loads((ROOT/'current_source/manifest.json').read_text())['files']),
    staged_full_link_and_deployment_pending=True,
    assets={name:sha(ROOT/name) for name in ['prototype-dpdkrf_lib.c','vendor_rf_tx_zero_cache.h','apply_zero_cache_candidate.py','current_source/manifest.json','verify_gnb_tx_zero_cache.py']})
(ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
report={
 'status':'default-off local candidate, root review/deployment window required; no production changes',
 'flag':'DPDKRF_GNB_TX_ZERO_CACHE=1',
 'actual_bank_semantics':'dpdk_dataPack uses ant=txSeqN&7, payload copy from txBuf[ant]; validated SISO tx-zero mode explicitly zeros ant1..7 and sends active IQ for ant0. Header/SN/bank mapping and active/control copy bodies remain identical.',
 'state_machine':{'DIRTY':'Initially every object and before any active-bank or CTRL payload write.','CLEAN':'Only immediately after a full8192-byte zero. Header writes do not alter payload.','fallback':'Unexpected mbuf identity/layout/refcnt/alias guard permanently disables all cache skips before original writes; known private state invalidated too.'},
 'ownership':'No alloc/free/burst/accepted-prefix/completion path changes. Only private64 TXpool metadata plus skip of proven-zero unused payload. RXpool,descriptors and mbuf pools per packet unchanged. RXreuse ON is rejected.',
 'lifecycle_evidence':{'reset':'DPDK20.11 rte_pktmbuf_reset resets named standard fields, not private area. Actual header compiled.','completion':'mlx5_tx_free_mbuf prefree then mempool_put_bulk using original mbuf->pool; no TXpayload/private mutation. Exclusive one-segment/refcnt1/direct/noextbuf guard.','alignment':'Private64 is a whole cache line; adding it preserves payload address modulo64 rather than adding8. OFF pool call retains exact original parameters.'},
 'gates':['Require configured private64/40960 objects.','Require FIRST_DATA eligible1.','Require FIRST_CACHED_UNUSED bank1..7,skipped_bytes8192,payload_all_zero1; actual one-time full payload scan before first skipped memset.','Reject any observed stickyfallback; parse full current log for later fallback; a startup success does not certify future absence.'],
 'cost_bound':{'input_pps':480000,'active_pps':60000,'unused_pps':420000,'baseline_unused_zero_GBps':3.44064,'steady_zero_calls_bound':'Each active/control writer can dirty at most one mbuf; after a later unused clear it stays clean until another dirty writer.','ideal_steady_cpu_payload_write_saving_GBps_at_most_one_clear_per_active':2.94912,'initial_dirty_objects':40960,'private_memory_increment_bytes':40960*64,'caution':'CPU writes saved, not guaranteed DRAM bandwidth saved; cache writeback/write allocation and allocator layout affect actual memory traffic. No throughput gain is claimed.'},
 'memory_context':{'source':'Root readonly DIMM inventory','DIMMs':'A2/B2 each48GB DDR5 atconfigured4800MT/s','dual_channel_theoretical_GBps':76.8,'shared_training_contention':'Possible, unmeasured; no memory stress benchmark or training/IRQ/system changes.'},
 'validation':{'C_harness':model,'harness_includes':['randomized CTRL sizes0..8192','active-bank then unused and repeated unused','mixed allocation/accepted TX/short TX/free/async completion','8 guard exceptions and sticky original path','corrupted first CLEAN payload repaired and sticky fallback','config absent/bad/SISO mismatch/RXreuse conflict'],'sanitizers':'ASan+UBSan+leak detection passed, no sanitizer diagnostics; deliberate guard tests emit expected fallback messages','real_TU':'Own gNB current DPDK20.11.10 Haswell -O2 -c from stdin to /dev/null,0warnings,production hashes unchanged','rollback_guards':guards['cases'],'verifier_cases':verified},
 'remaining':['Full three-source shared-library stage build/link/export/alignment/ldd-r in root RF-off window.','Same new binary flagOFF versusflagON RF runs and xstats/DTX/CRC/TCP comparison.'],
 'assets_manifest':'manifest.json',
 'deployed':False}
(ROOT/'evaluation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'status':manifest['status'],'model':model,'assets':manifest['assets']},indent=2))
