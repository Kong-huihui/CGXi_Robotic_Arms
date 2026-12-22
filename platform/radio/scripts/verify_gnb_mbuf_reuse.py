"""Verify the owned gNB driver and its first actual reusable DATA packet."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path

PREFIX='DPDKRF_GNB_REUSE_RX_MBUF_FIRST_DATA '


def verify(text):
    lines=[line for line in text.splitlines() if PREFIX in line]
    errors=[]
    if 'DPDKRF_GNB_REUSE_RX_MBUF enabled DATA-only SISO rate1; CTRL uses TX pool' not in text:
        errors.append('No enabled-mode initialization record')
    if len(lines)!=1:
        errors.append('Expected exactly one first-DATA eligibility record')
    fields=dict(re.findall(r'(\w+)=([^\s]+)',lines[0].split(PREFIX,1)[1])) if lines else {}
    expected={'eligible':'1','pool_same':'1','nb_segs':'1','refcnt':'1','data_off':'128',
              'pkt_len':'8256','data_len':'8256','direct':'1','extbuf':'0','next_null':'1',
              'evidence':'first_DATA_only'}
    for key,value in expected.items():
        if fields.get(key)!=value: errors.append('Unexpected first-DATA '+key)
    if not fields.get('buf_len','').isdigit() or int(fields.get('buf_len','0'))<8384:
        errors.append('Insufficient first-DATA buffer size')
    return {'verified':not errors,'errors':errors,'first_data':fields,
            'scope':'One actual DATA buffer was eligible. Each later packet is checked independently and may fall back; no claim that every packet was reused.'}


def inspect(case):
    root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
    assert Path(__file__).resolve().parents[1]==root and re.fullmatch('[A-Za-z0-9_-]+',case)
    work=root/'private'/case
    assert work.resolve()==work
    manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']=='gnb' and manifest['env'].get('DPDKRF_GNB_REUSE_RX_MBUF')=='1'
    assert manifest['env'].get('DPDKRF_GNB_SISO_COPY_MODE')=='both'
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
    assert environment.get(b'DPDKRF_GNB_REUSE_RX_MBUF')==b'1'
    with (work/'radio.log').open('rb') as stream:
        info=os.fstat(stream.fileno())
        for fd in ('1','2'):
            attached=(proc/'fd'/fd).stat()
            assert (attached.st_dev,attached.st_ino)==(info.st_dev,info.st_ino)
        result=verify(stream.read(262144).decode(errors='replace'))
    assert ticks()==started
    result.update(case=case,pid=pid,start_ticks=started,driver_sha256=manifest['files'][str(driver)])
    (work/'mbuf-reuse-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');a=p.parse_args()
    result=inspect(a.case);print(json.dumps(result));raise SystemExit(0 if result['verified'] else 2)
