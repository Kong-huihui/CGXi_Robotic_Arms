"""Pinned, read-only proof for the waveform-preserving UE TX observer."""
from pathlib import Path
import hashlib,re
FILES={
 'ran/build-dpdkrf/nr-uesoftmodem':'46099b95669dcd506dd0e7b7ef919057428b673394512afe8fc4fc8c00151234',
 'ran/build-dpdkrf/liboai_dpdkrfdevif.so':'b239afbc8192c616b6a3979ba7a01e32954be051e569be0a8655474f16f7cd2f',
 'ran/radio/DPDKRF/dpdkrf_oai.c':'9f89bda3336c02210b2a0b8c89c6ee3ff904f319d49bf9f333df39377ecd99d1',
 'ran/radio/DPDKRF/ue_tx_observer.h':'7f6fc59d8cc9d43a25bd30ad7e464672b153d9b35e4afd2a0dfd4094402be457'}
INIT='OWN_UE_TX_OBSERVER_INIT waveform_unchanged=1 sample_rate=122880000 bin_seconds=5'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def bind(root,work,m):
 assert m['role']=='ue' and m['env'].get('DPDKRF_UE_TX_OBSERVER')=='1'
 for name,h in FILES.items():
  p=root/name;assert p.is_file() and not p.is_symlink() and sha(p)==h,'Observer file changed: '+name
 for name in ('ran/build-dpdkrf/nr-uesoftmodem','ran/build-dpdkrf/liboai_dpdkrfdevif.so'):assert m['files'][str(root/name)]==FILES[name]
 return {'case':work.name,'helper_sha256':sha(__file__),'files':FILES,'mode':'UE-TX-counter-only-v1'}
def live(root,work,m,raw,pid):
 assert m['ue_tx_observer']==bind(root,work,m)
 assert raw.decode().count(INIT)==1
 proc=Path('/proc')/str(pid)
 assert str(root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so') in (proc/'maps').read_text()
 env=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
 assert env.get(b'DPDKRF_UE_TX_OBSERVER')==b'1'
 return {'verified':True,'binding':m['ue_tx_observer'],'initialization_present':True,'final_required':True}
def final(root,work,m,raw,proof):
 assert proof['verified'] and proof['binding']==m['ue_tx_observer']==bind(root,work,m)
 text=raw.decode();assert text.count(INIT)==1
 final_rows=re.findall(r'OWN_UE_TX_FINAL calls=(\d+) components=(\d+) clipped=(\d+) waveform_unchanged=1',text)
 assert len(final_rows)==1
 totals=list(map(int,final_rows[0]));assert totals[0]>0 and totals[1]>0 and 0<=totals[2]<=totals[1]
 bins=[dict(zip(('bin','calls','components','clipped','first_wall_ns'),map(int,x))) for x in re.findall(r'OWN_UE_TX_BIN bin=(\d+) calls=(\d+) components=(\d+) clipped=(\d+) first_wall_ns=(\d+)',text)]
 assert bins and len({x['bin'] for x in bins})==len(bins)
 assert [sum(x[k] for x in bins) for k in ('calls','components','clipped')]==totals
 assert all(x['calls']>0 and x['components']>0 and 0<=x['clipped']<=x['components'] and x['first_wall_ns']>0 for x in bins)
 return {'verified':True,'totals':dict(zip(('calls','components','clipped'),totals)),'bins':bins,
         'scope':'Original adapter numeric TX clipping, not calibrated RF EVM/ACLR. Full-process counts include startup; use clock-bound bins for steady load.'}
