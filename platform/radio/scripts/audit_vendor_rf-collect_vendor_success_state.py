"""Read-only supplier historical run/config/startup evidence; no own UE SSH."""
from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser();p.add_argument('role',choices=['vendor_gnb','vendor_ue']);a=p.parse_args()
script=r'''
import hashlib,json,pathlib,re
role=ROLE
root=pathlib.Path('/dev/shm')
paths=sorted(root.glob('wangcheck-'+('gnb' if role=='vendor_gnb' else 'ue')+'-20261103*'))
out={'role':role,'historical_runs':{},'relevant_shell_history':[]}
patterns=re.compile(r'ctrl_recv|ctrl_send|CTRL_ACK|dpdk_device_start|TX_AMP|Set TDD|[Ss][Ss][Ss]|PSS Corr|Cell Detected|SNR|dlsch_rounds|ulsch_rounds|Error decoding PBCH|RXgain|rx_gain|tx_gain|rxgain|txgain|nb_rx_antenna|nb_tx_antenna|N_RB_DL|freq =|Configuring channel|clock|coef|cali|exchange|Link Up|RNTI')
for directory in paths:
 info={'files':{},'config':{},'radio_selected':{},'counts':{}}
 for f in directory.iterdir():
  if not f.is_file():continue
  size=f.stat().st_size;info['files'][f.name]={'bytes':size,'mtime':f.stat().st_mtime}
  if f.suffix in ['.conf','.sh'] and size<100000:
   info['config'][f.name]=f.read_text(errors='replace')
  elif ('log' in f.name or 'radio' in f.name) and size<200000000:
   counts={};selected=[];first=[];last=[]
   with f.open(errors='replace') as stream:
    for n,line in enumerate(stream,1):
     line=re.sub(r'\x1b\[[0-9;]*m','',line.rstrip())
     if patterns.search(line):
      for key in ['ctrl_recv','TX_AMP','PSS Corr','SSS','dlsch_rounds','ulsch_rounds','Error decoding PBCH']:
       if key in line:counts[key]=counts.get(key,0)+1
      if len(first)<180:first.append([n,line])
      last.append([n,line])
      if len(last)>180:last.pop(0)
   info['radio_selected'][f.name]={'first':first,'last':last}
   info['counts'][f.name]=counts
 out['historical_runs'][str(directory)]=info
history=pathlib.Path('/home/oi/.bash_history')
if history.exists():
 lines=history.read_text(errors='replace').splitlines()
 for i,line in enumerate(lines,1):
  if re.search(r'nr-(?:ue)?softmodem|init_dpdk|nic40g|setFreq|setGain|caliCoef|auxdac|oscOffset|antenna',line,re.I) and not re.search(r'pass|token|secret|ssh|https?:|curl|export',line,re.I):
   out['relevant_shell_history'].append([i,line])
 out['relevant_shell_history']=out['relevant_shell_history'][-160:]
print(json.dumps(out))
'''.replace('ROLE',repr(a.role))
encoded=base64.b64encode(script.encode()).decode()
result=run(a.role,"sudo -n python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=60)
b=Path(__file__).resolve().parents[1]/'private_snapshots'
(b/(a.role+'_historical_state_raw.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
assert result.get('exit')==0,result
data=json.loads(result['stdout']);(b/(a.role+'_historical_state.json')).write_text(json.dumps(data,indent=2),encoding='utf-8')
print(json.dumps({'role':a.role,'historical_runs':{k:{'files':v['files'],'counts':v['counts']} for k,v in data['historical_runs'].items()},'relevant_history_lines':len(data['relevant_shell_history'])},indent=2))
