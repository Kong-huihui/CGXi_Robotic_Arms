"""Compare the original blind fixed-point cell search and a smoothed PSS channel estimate offline."""
import hashlib
import io
import json
from pathlib import Path
import shlex
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from remote_ops import connect

SOURCE=ROOT/'audit_resync_20261114/phy/sync_replay'
CASES=('so101_iq04','lat25_sync_iq','lat30_background','lat31_broadcast','lat32_post_background','lat33_vendor_backoff')
OLD='      const c16_t tmp = (c16_t){pss_ext2[i].r * pss[i], -pss_ext2[i].i * pss[i]};'
FILTER='''      int real_sum = 0, imag_sum = 0;
      int first = i > 7 ? i - 7 : 0;
      int last = i + 7 < LENGTH_PSS_NR ? i + 7 : LENGTH_PSS_NR - 1;
      for (int j = first; j <= last; j++) {
        real_sum += pss_ext2[j].r * pss[j];
        imag_sum -= pss_ext2[j].i * pss[j];
      }
      int count = last - first + 1;
      const c16_t tmp = (c16_t){real_sum / count, imag_sum / count};'''

def main():
    c=connect('ue')
    def run(args):
        _,o,e=c.exec_command(shlex.join(args),timeout=90)
        out=o.read().decode()
        if o.channel.recv_exit_status():raise RuntimeError(e.read().decode()[-1800:])
        return out.strip()
    old=json.loads((SOURCE/'build-scratch.json').read_bytes())
    data={'scope':'Offline native PSS and SSS search only, all PCI choices enabled, original OAI metric/threshold. No PBCH attempt, RF, model or arm. The same captured input is replayed with fixed-point shift 3.','cases':{}}
    try:
        d=run(['mktemp','-d','/tmp/so101-sss-replay.XXXXXXXX'])
        run(['mkdir',d+'/headers',d+'/replay'])
        with c.open_sftp() as sf:
            sf.put(str(SOURCE/'private/source-headers.tar.gz'),d+'/headers.tar.gz')
            run(['tar','-xzf',d+'/headers.tar.gz','-C',d+'/headers'])
            for p in (SOURCE/'private/replay').glob('*.c'):
                sf.put(str(p),d+'/replay/'+p.name)
            sf.put(str(SOURCE/'private/libdfts-own-9b939095.so'),d+'/dft.so')
            original=(SOURCE/'private/replay/sync_replay.c').read_text()
            assert original.count(OLD)==1
            filtered=original.replace(OLD,FILTER).encode()
            sf.putfo(io.BytesIO(filtered),d+'/replay/filtered.c')
            data['filter_source_sha256']=hashlib.sha256(filtered).hexdigest()
            cmd=[v.replace(old['stage'],d) for v in old['compile']]
            for mode in ('native','filtered'):
                cc=[v.replace('sync_replay.c','filtered.c') if mode=='filtered' else v for v in cmd]
                cc[cc.index('-c')+1]='0,1'
                cc[-1]=d+'/'+mode
                run(cc)
            for case in CASES:
                raw=ROOT/'private_snapshots/iq_current'/case/'ue/rx-channel-0.iq16'
                sf.put(str(raw),d+'/input.c16')
                row={'iq_sha256':hashlib.sha256(raw.read_bytes()).hexdigest()}
                for mode in ('native','filtered'):
                    out=run(['nice','-n','19','taskset','-c','0,1',d+'/'+mode,d+'/dft.so',d+'/input.c16','273','3350820000','3'])
                    row[mode]=[json.loads(line) for line in out.splitlines() if line.startswith('{')]
                    assert len(row[mode])==4
                data['cases'][case]=row
                print(case,{k:[(v['pss_nid2'],v['sss_pci'],v['common_search_success']) for v in row[k]] for k in ('native','filtered')},flush=True)
        (HERE/'sss-fixed-point-replay.json').write_text(json.dumps(data,indent=2)+'\n',newline='\n')
    finally:
        c.close()

if __name__=='__main__':main()
