"""Prepare strict owned-case runtime gate locally; do not install it."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent
base=(ROOT.parents[1]/'verify_gnb_mbuf_reuse.py').read_text(encoding='utf-8')
start=base.index('PREFIX=')
end=base.index('\ndef inspect(case):')
verification=r'''
PREFIX='DPDKRF_GNB_TX_ZERO_CACHE_FIRST_DATA '
HIT='DPDKRF_GNB_TX_ZERO_CACHE_FIRST_CACHED_UNUSED '

def verify(text):
    errors=[]
    data=[line for line in text.splitlines() if PREFIX in line]
    hit=[line for line in text.splitlines() if HIT in line]
    if 'DPDKRF_GNB_TX_ZERO_CACHE enabled private=64 objects=40960 initial=DIRTY' not in text:
        errors.append('Missing enabled/private-pool initialization proof')
    if len(data)!=1 or len(hit)!=1:
        errors.append('Expected exactly one first-DATA and first-actual-cache-hit record')
    fields=dict(re.findall(r'(\w+)=([^\s]+)',data[0].split(PREFIX,1)[1])) if data else {}
    cached=dict(re.findall(r'(\w+)=([^\s]+)',hit[0].split(HIT,1)[1])) if hit else {}
    for k,v in {'eligible':'1','pool_same':'1','private':'64','data_off':'128','evidence':'first_DATA_only'}.items():
        if fields.get(k)!=v:errors.append('Unexpected first-DATA '+k)
    if not fields.get('buf_len','').isdigit() or int(fields.get('buf_len','0'))<8384:
        errors.append('Insufficient first-DATA buffer size')
    for k,v in {'skipped_bytes':'8192','payload_all_zero':'1','evidence':'first_cache_hit_only'}.items():
        if cached.get(k)!=v:errors.append('Unexpected first-cache-hit '+k)
    if cached.get('bank') not in ('1','2','3','4','5','6','7'):
        errors.append('First cached bank is not an unused bank')
    if 'DPDKRF_GNB_TX_ZERO_CACHE fallback=' in text:
        errors.append('Observed sticky fallback; this is not an enabled-cache performance trial')
    return {'verified':not errors,'errors':errors,'first_data':fields,'first_cached_unused':cached,
            'scope':'One actual unused-bank packet skipped8192 bytes after a one-time all-zero scan. No observed fallback through this read; future packets/fallbacks are not certified.'}

'''
out=base[:start]+verification+base[end:]
out=out.replace('DPDKRF_GNB_REUSE_RX_MBUF','DPDKRF_GNB_TX_ZERO_CACHE')
out=out.replace("assert manifest['env'].get('DPDKRF_GNB_SISO_COPY_MODE')=='both'", "assert manifest['env'].get('DPDKRF_GNB_SISO_COPY_MODE') in ('both','tx-zero')\n    assert manifest['env'].get('DPDKRF_GNB_REUSE_RX_MBUF','0')=='0'")
out=out.replace("result=verify(stream.read(262144).decode(errors='replace'))", "head=stream.read(262144).decode(errors='replace')\n        found_fallback=False\n        tail=head[-256:]\n        while True:\n            chunk=stream.read(1048576)\n            if not chunk:break\n            part=tail+chunk.decode(errors='replace')\n            found_fallback |= 'DPDKRF_GNB_TX_ZERO_CACHE fallback=' in part\n            tail=part[-256:]\n        result=verify(head+('\\nDPDKRF_GNB_TX_ZERO_CACHE fallback=observed_later' if found_fallback else ''))")
out=out.replace('mbuf-reuse-verification.json','tx-zero-cache-verification.json')
out=out.replace('its first actual reusable DATA packet','its first actual cached zero-payload DATA packet')
(ROOT/'verify_gnb_tx_zero_cache.py').write_text(out,encoding='utf-8',newline='\n')
print('Prepared guarded process/log/manifest runtime verifier')
