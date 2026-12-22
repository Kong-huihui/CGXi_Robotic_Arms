"""Verify the owned gNB driver and its first actual cached zero-payload DATA packet."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path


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


def inspect(case):
    root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
    assert Path(__file__).resolve().parents[1]==root and re.fullmatch('[A-Za-z0-9_-]+',case)
    work=root/'private'/case
    assert work.resolve()==work
    manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']=='gnb' and manifest['env'].get('DPDKRF_GNB_TX_ZERO_CACHE')=='1'
    assert manifest['env'].get('DPDKRF_GNB_SISO_COPY_MODE') in ('both','tx-zero')
    assert manifest['env'].get('DPDKRF_GNB_REUSE_RX_MBUF','0')=='0'
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
    def ticks():return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    started=ticks()
    exe=root/'ran/build-dpdkrf/nr-softmodem'
    driver=root/'driver-source/OAI_IF/libdpdkrf.so'
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[x.encode() for x in manifest['command'][3:]]
    for path in (exe,driver):assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['files'][str(path)]
    mapped={line.split()[-1] for line in (proc/'maps').read_text().splitlines() if 'libdpdkrf.so' in line}
    assert mapped=={str(driver)},'Unexpected or deleted lower driver mapping'
    environment=dict(item.split(b'=',1) for item in (proc/'environ').read_bytes().split(b'\0') if b'=' in item)
    assert environment.get(b'DPDKRF_GNB_TX_ZERO_CACHE')==b'1'
    with (work/'radio.log').open('rb') as stream:
        info=os.fstat(stream.fileno())
        for fd in ('1','2'):
            attached=(proc/'fd'/fd).stat()
            assert (attached.st_dev,attached.st_ino)==(info.st_dev,info.st_ino)
        head=stream.read(262144).decode(errors='replace')
        found_fallback=False
        tail=head[-256:]
        while True:
            chunk=stream.read(1048576)
            if not chunk:break
            part=tail+chunk.decode(errors='replace')
            found_fallback |= 'DPDKRF_GNB_TX_ZERO_CACHE fallback=' in part
            tail=part[-256:]
        result=verify(head+('\nDPDKRF_GNB_TX_ZERO_CACHE fallback=observed_later' if found_fallback else ''))
    assert ticks()==started
    result.update(case=case,pid=pid,start_ticks=started,driver_sha256=manifest['files'][str(driver)])
    (work/'tx-zero-cache-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');a=p.parse_args()
    result=inspect(a.case);print(json.dumps(result));raise SystemExit(0 if result['verified'] else 2)
