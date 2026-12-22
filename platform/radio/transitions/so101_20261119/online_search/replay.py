"""Run the same native search on the UE without RF, then check its LLRs with an independent CRC decoder."""
import hashlib
import io
import json
from pathlib import Path
import shlex
import sys
import tempfile
import numpy as np
import py3gpp

A=Path(__file__).resolve().parent
W=A.parents[1]
sys.path.insert(0,str(W))
from remote_ops import connect

def main():
    c=connect('ue')
    def run(args):
        _,o,e=c.exec_command(shlex.join(args),timeout=75)
        result=o.read().decode()
        if o.channel.recv_exit_status():raise RuntimeError(e.read().decode(errors='replace')[-1500:])
        return result.strip()
    cases=['lat38_onlinebuf','so101_iq04','lat25_sync_iq','lat31_broadcast','lat30_background','lat32_post_background','lat33_vendor_backoff','iqnew186']
    report={}
    try:
        tmp=run(['mktemp','-d','/tmp/so101-native-ssb.XXXXXXXX'])
        with c.open_sftp() as sf:
            for name in ['replay.c','blind_ssb.h']:sf.put(str(A/name),tmp+'/'+name)
            run(['cc','-std=gnu11','-Wall','-Werror','-O3','-march=haswell',tmp+'/replay.c','-lm','-o',tmp+'/replay'])
            for case in cases:
                raw=W/'private_snapshots/iq_current'/case/'ue/rx-channel-0.iq16'
                if case=='lat38_onlinebuf':raw=W/'private_snapshots/recent'/case/'ue/rx_sync_iq.c16'
                sf.put(str(raw),tmp+'/iq')
                res=run(['taskset','-c','0',tmp+'/replay',tmp+'/iq',tmp+'/llr'])
                with sf.open(tmp+'/llr','rb') as f:soft=iter(np.frombuffer(f.read(),dtype='<i2').reshape(-1,864))
                frames=[];lines=iter(res.splitlines())
                for line in lines:
                    frame,num,elapsed=line.split()
                    seen=[]
                    for i in range(int(num)):
                        pci,ibar,pos,cfo,sss,dmrs=next(lines).split()
                        llr=next(soft).astype(float)*(1-2*py3gpp.nrPBCHPRBS(int(pci),int(ibar),864).astype(int))
                        _,crc,payload,lsb,*_=py3gpp.nrBCHDecode(llr,8,8,int(pci))
                        sfn=int(''.join(map(str,np.r_[payload[1:7],lsb].astype(int))),2)
                        seen.append(dict(pci=int(pci),ibar=int(ibar),sample=int(pos),cfo=int(cfo),sss=float(sss),dmrs=float(dmrs),crc=int(np.asarray(crc).item()),sfn=sfn if not np.any(crc) else None))
                    frames.append(dict(frame=int(frame),cpu_ms=float(elapsed),candidates=seen))
                report[case]=frames
                print(case,[(r['sfn'],r['cfo']) for f in frames for r in f['candidates'] if not r['crc']],flush=True)
        expected={'lat38_onlinebuf':[632],'so101_iq04':[42,44],'lat25_sync_iq':[102,104],'lat31_broadcast':[10,12],'iqnew186':[100,102]}
        (A/'native-replay.json').write_text(json.dumps(report,indent=2)+'\n',newline='\n')
        for case in cases:
            actual=[r['sfn'] for f in report[case] for r in f['candidates'] if r['crc']==0]
            assert actual==expected.get(case,[]),(case,actual)
    finally:c.close()
if __name__=='__main__':main()
