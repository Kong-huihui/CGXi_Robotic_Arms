"""Read-only proof of one real zero-cache hit on the owned gNB transport."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

BASE='DPDKRF_GNB_TX_ZERO_CACHE'


def verify(text):
    errors=[]
    enabled=[x for x in text.splitlines() if x.startswith(BASE+' enabled ')]
    if enabled!=[BASE+' enabled private=64 objects=40960 initial=DIRTY; active/CTRL invalidate']:
        errors.append('Missing or conflicting enabled TX pool initialization')
    records={}
    for label in ['FIRST_DATA','FIRST_CACHED_UNUSED']:
        prefix=BASE+'_'+label+' '
        lines=[x for x in text.splitlines() if prefix in x]
        if len(lines)!=1: errors.append('Expected exactly one '+label+' record')
        pairs=re.findall(r'(\w+)=([^\s]+)',lines[0].split(prefix,1)[1]) if lines else []
        records[label]=dict(pairs)
        if len(pairs)!=len(records[label]): errors.append('Conflicting duplicate fields in '+label)
    data=records['FIRST_DATA'];hit=records['FIRST_CACHED_UNUSED']
    for key,value in {'eligible':'1','pool_same':'1','private':'64','data_off':'128','evidence':'first_DATA_only'}.items():
        if data.get(key)!=value: errors.append('Unexpected first DATA '+key)
    if not data.get('buf_len','').isdigit() or int(data.get('buf_len','0'))<8384:
        errors.append('Insufficient DATA buffer size')
    for key,value in {'skipped_bytes':'8192','payload_all_zero':'1','evidence':'first_cache_hit_only'}.items():
        if hit.get(key)!=value: errors.append('Unexpected cache-hit '+key)
    if hit.get('bank') not in [str(x) for x in range(1,8)]: errors.append('Cache hit was not an unused bank')
    if BASE+' fallback=' in text: errors.append('Driver entered sticky fallback before this check')
    return {'verified':not errors,'errors':errors,'first_data':data,'first_cache_hit':hit,
            'scope':'One actual unused-bank cache hit had an all-zero payload, with no observed fallback in the captured log. Later guards remain active; this record does not certify future packets or a throughput gain.'}


def inspect(case):
    root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
    assert Path(__file__).resolve().parents[1]==root and re.fullmatch('[A-Za-z0-9_-]+',case)
    work=root/'private'/case
    assert work.resolve()==work
    manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']=='gnb' and manifest['env'].get(BASE)=='1'
    assert manifest['env'].get('DPDKRF_GNB_SISO_COPY_MODE')=='both'
    assert manifest['env'].get('DPDKRF_GNB_REUSE_RX_MBUF')!='1'
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
    def ticks(): return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    started=ticks()
    exe=root/'ran/build-dpdkrf/nr-softmodem';driver=root/'driver-source/OAI_IF/libdpdkrf.so'
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[x.encode() for x in manifest['command'][3:]]
    for path in (exe,driver): assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['files'][str(path)]
    mapped={line.split()[-1] for line in (proc/'maps').read_text().splitlines() if 'libdpdkrf.so' in line}
    assert mapped=={str(driver)},'Unexpected or deleted lower driver mapping'
    environment=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
    assert environment.get(BASE.encode())==b'1'
    assert environment.get(b'DPDKRF_GNB_SISO_COPY_MODE')==b'both'
    assert environment.get(b'DPDKRF_GNB_REUSE_RX_MBUF')!=b'1'
    with (work/'radio.log').open('rb') as stream:
        info=os.fstat(stream.fileno())
        for fd in ('1','2'):
            attached=(proc/'fd'/fd).stat()
            assert (attached.st_dev,attached.st_ino)==(info.st_dev,info.st_ino)
        assert info.st_size<=67108864,'Unexpectedly large startup log'
        head=stream.read(min(info.st_size,262144)).decode(errors='replace')
        tail=head[-256:];found_fallback=False
        remaining=info.st_size-stream.tell()
        while remaining>0:
            chunk=stream.read(min(remaining,1048576))
            assert chunk,'Log truncated during proof'
            remaining-=len(chunk)
            part=tail+chunk.decode(errors='replace')
            found_fallback |= BASE+' fallback=' in part
            tail=part[-256:]
        result=verify(head+('\n'+BASE+' fallback=observed_later' if found_fallback else ''))
        result['captured_log_bytes']=info.st_size
    assert ticks()==started
    result.update(case=case,pid=pid,start_ticks=started,driver_sha256=manifest['files'][str(driver)])
    (work/'tx-zero-cache-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');a=p.parse_args()
    result=inspect(a.case);print(json.dumps(result));raise SystemExit(0 if result['verified'] else 2)
