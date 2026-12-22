"""Pinned proof for bounded TX scaling and passive clipping counters."""
from pathlib import Path
import hashlib,re
FILES={
 'ran/build-dpdkrf/nr-uesoftmodem':'5199439e09ed58c4097b56d35722c3c56c80fb358e8c7100605271da0fd4391d',
 'ran/build-dpdkrf/liboai_dpdkrfdevif.so':'5001cd76c54cb11b6bd844f88b66f8752bc9338e88b742606f233af300e1fe95',
 'ran/radio/DPDKRF/dpdkrf_oai.c':'942b360938e2b5ffcca6edcdc90f7bfcfab4b86b38402c51c8aeb77c5543fcc6',
 'ran/radio/DPDKRF/ue_tx_observer.h':'e256ba07f8516352c8b389e185bee036e85f02f1ecd15037dc8333929b1a0a59'}
def init(m):return 'OWN_UE_TX_OBSERVER_INIT observer_only=1 scale_factor='+m['env']['DPDKRF_UE_TX_LINEAR_FACTOR']+' sample_rate=122880000 bin_seconds=5'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def bind(root,work,m):
 assert m['role']=='ue' and m['env'].get('DPDKRF_UE_TX_OBSERVER')=='1'
 assert m['env'].get('DPDKRF_UE_TX_LINEAR_FACTOR') in ('4','8','16')
 for name,h in FILES.items():
  p=root/name;assert p.is_file() and not p.is_symlink() and sha(p)==h,'Observer file changed: '+name
 for name in ('ran/build-dpdkrf/nr-uesoftmodem','ran/build-dpdkrf/liboai_dpdkrfdevif.so'):assert m['files'][str(root/name)]==FILES[name]
 return {'case':work.name,'helper_sha256':sha(__file__),'files':FILES,'mode':'UE-TX-linear-factor-v2','factor':int(m['env']['DPDKRF_UE_TX_LINEAR_FACTOR']),'historical_factor':16}
def live(root,work,m,raw,pid):
 assert m['ue_tx_observer']==bind(root,work,m)
 assert raw.decode().count(init(m))==1
 proc=Path('/proc')/str(pid)
 assert str(root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so') in (proc/'maps').read_text()
 env=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
 assert env.get(b'DPDKRF_UE_TX_OBSERVER')==b'1'
 assert env.get(b'DPDKRF_UE_TX_LINEAR_FACTOR')==m['env']['DPDKRF_UE_TX_LINEAR_FACTOR'].encode()
 return {'verified':True,'binding':m['ue_tx_observer'],'initialization_present':True,'final_required':True}
def final(root,work,m,raw,proof):
 assert proof['verified'] and proof['binding']==m['ue_tx_observer']==bind(root,work,m)
 text=raw.decode();assert text.count(init(m))==1
 final_rows=re.findall(r'OWN_UE_TX_FINAL calls=(\d+) components=(\d+) clipped=(\d+) observer_only=1 scale_factor='+m['env']['DPDKRF_UE_TX_LINEAR_FACTOR']+r'(?=\s|$)',text)
 assert len(final_rows)==1
 totals=list(map(int,final_rows[0]));assert totals[0]>0 and totals[1]>0 and 0<=totals[2]<=totals[1]
 bins=[dict(zip(('bin','calls','components','clipped','first_wall_ns'),map(int,x))) for x in re.findall(r'OWN_UE_TX_BIN bin=(\d+) calls=(\d+) components=(\d+) clipped=(\d+) first_wall_ns=(\d+)',text)]
 assert bins and len({x['bin'] for x in bins})==len(bins)
 assert [sum(x[k] for x in bins) for k in ('calls','components','clipped')]==totals
 assert all(x['calls']>0 and x['components']>0 and 0<=x['clipped']<=x['components'] and x['first_wall_ns']>0 for x in bins)
 return {'verified':True,'totals':dict(zip(('calls','components','clipped'),totals)),'bins':bins,
         'factor':int(m['env']['DPDKRF_UE_TX_LINEAR_FACTOR']),'scope':'Adapter numeric TX clipping at the explicit digital factor, not calibrated RF EVM/ACLR. Full-process counts include startup; use clock-bound bins for steady load.'}
