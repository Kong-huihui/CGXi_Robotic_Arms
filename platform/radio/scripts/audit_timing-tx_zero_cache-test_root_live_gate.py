"""Offline negative cases for the independent root launcher gate."""
import importlib.util
import json
from pathlib import Path

root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('root_zero_gate',root/'verify_gnb_tx_zero_cache.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
base='\n'.join([
 'DPDKRF_GNB_TX_ZERO_CACHE enabled private=64 objects=40960 initial=DIRTY; active/CTRL invalidate',
 'DPDKRF_GNB_TX_ZERO_CACHE_FIRST_DATA eligible=1 pool_same=1 private=64 data_off=128 buf_len=9874 evidence=first_DATA_only',
 'DPDKRF_GNB_TX_ZERO_CACHE_FIRST_CACHED_UNUSED bank=7 skipped_bytes=8192 payload_all_zero=1 evidence=first_cache_hit_only'])
assert m.verify(base)['verified']
bad={
 'missing_all':'', 'missing_hit':'\n'.join(base.splitlines()[:2]),
 'duplicate_hit':base+'\n'+base.splitlines()[-1],
 'conflicting_field':base.replace('eligible=1','eligible=0 eligible=1'),
 'not_eligible':base.replace('eligible=1','eligible=0'),
 'wrong_pool':base.replace('pool_same=1','pool_same=0'),
 'wrong_private':base.replace('private=64','private=0'),
 'short_buffer':base.replace('buf_len=9874','buf_len=100'),
 'active_bank':base.replace('bank=7','bank=0'),
 'unknown_bank':base.replace('bank=7','bank=8'),
 'nonzero_payload':base.replace('payload_all_zero=1','payload_all_zero=0'),
 'no_bytes_skipped':base.replace('skipped_bytes=8192','skipped_bytes=0'),
 'fallback':base+'\nDPDKRF_GNB_TX_ZERO_CACHE fallback=sticky_original_writes reason=mbuf_guard',
 'duplicate_enabled':base+'\n'+base.splitlines()[0]}
for name,text in bad.items(): assert not m.verify(text)['verified'],name
result={'positive_cases':1,'negative_cases':list(bad),'status':'pass','remote_operations':False}
Path(__file__).with_name('root-live-gate-tests.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
