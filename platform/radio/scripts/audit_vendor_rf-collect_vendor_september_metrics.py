from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser();p.add_argument('role',choices=['vendor_gnb','vendor_ue']);a=p.parse_args()
script=r'''
import hashlib,json,pathlib,re,statistics
out={}
for f in sorted(pathlib.Path('/home/oi/log').glob('*202609*.log')):
 if f.stat().st_size>10000000:continue
 data=f.read_bytes();lines=data.decode(errors='replace').splitlines()
 keep=[];pss=[];sss=[];mcs=[];pucch=[];ctrl=[];counts={}
 for n,line in enumerate(lines,1):
  line=re.sub(r'\x1b\[[0-9;]*m','',line)
  if re.search(r'ctrl_recv|TX_AMP|Set TDD|nb_rx_antenna|nb_tx_antenna|N_RB_DL|rx_gain|tx_gain|txgains|tx_att=|rxGain=|pa=|lna=|rate|set freq|clockMode|clock mode|ctrl_send|version|dpdk_device_start|first slot',line,re.I):
   if len(keep)<70:keep.append([n,line])
  if 'ctrl_recv' in line:ctrl.append([n,line])
  if 'PSS Corr peak' in line:pss.append([n,line])
  if 'SSS' in line and re.search(r'freq|phase|metric',line,re.I):sss.append([n,line])
  if 'dlsch_rounds' in line:mcs.append([n,line])
  if 'pucch0_DTX' in line:pucch.append([n,line])
  for word in ['Error decoding PBCH','Cell Detected','SSB init sync','dlsch_rounds','ulsch_rounds']:
   if word in line:counts[word]=counts.get(word,0)+1
 out[str(f)]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'startup':keep,
              'ctrl_first':ctrl[:12],'ctrl_last':ctrl[-4:], 'pss_first':pss[:8],'pss_last':pss[-2:],
              'sss_first':sss[:8],'sss_last':sss[-2:],'dl_first':mcs[:3],'dl_last':mcs[-6:],
              'pucch_first':pucch[:3],'pucch_last':pucch[-4:],'counts':counts}
print(json.dumps(out))
'''
encoded=base64.b64encode(script.encode()).decode()
r=run(a.role,"sudo -n python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=45)
assert r.get('exit')==0,r
d=json.loads(r['stdout']);(Path(__file__).resolve().parents[1]/'private_snapshots'/(a.role+'_september_metrics.json')).write_text(json.dumps(d,indent=2),encoding='utf-8')
print(a.role,'captured',len(d),'existing logs','PSS lines',sum(len(x['pss_first']) for x in d.values()),'ctrl lines',sum(len(x['ctrl_first']) for x in d.values()))
