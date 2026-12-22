"""Read-only, supplier-only RF-state audit. Whitelist output; no RF process calls."""
import argparse, base64, hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_ops import run

REMOTE = r'''
import hashlib,json,pathlib,re,subprocess,os
role=ROLE
out={'schema':1,'role':role,'read_only':True,'top_dirs':{},'driver_files':[],
     'log_metrics':{},'history_rf_options':[],'native_lower':{}}
for name in ['/home/oi','/home/oi/lfq']:
 p=pathlib.Path(name)
 if p.is_dir():out['top_dirs'][name]=sorted(x.name for x in p.iterdir() if x.is_dir() and not x.name.startswith('.'))
root=pathlib.Path('/home/oi/lfq')
for dirname in sorted(root.glob('*dpdk*')):
 if not dirname.is_dir():continue
 for p in dirname.rglob('*'):
  if not p.is_file() or '.git' in p.parts:continue
  if p.suffix.lower() not in ['.c','.h','.cpp','.txt','.md','.sh','.ini','.conf','.json','.pdf']:continue
  if p.stat().st_size>2000000:continue
  name=str(p);b=p.read_bytes()
  out['driver_files'].append({'path':name,'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()})
  if p.suffix.lower() in ['.ini','.conf','.json']:
   # Existence/hash only. No unrestricted configuration values.
   continue
  if p.suffix.lower() in ['.c','.cpp','.h','.sh','.txt','.md']:
   lines=[]
   for n,line in enumerate(b.decode('utf-8',errors='replace').splitlines(),1):
    if re.search(r'auth|password|secret|supi|imsi|nas.*key',line,re.I):continue
    if re.search(r'rfCaliMode|radioKeepAlive|debugMode|deviceSleep|saveDefault|auxdac|caliCoef|setCoef|exAmp_en|setDataRate|load.*calib|calib.*load|fopen\(|getenv\(',line):
     if len(line)<1000:lines.append({'line':n,'text':line})
   if lines:out['driver_files'][-1]['rf_state_lines']=lines[:100]
for p in sorted(pathlib.Path('/home/oi/log').glob('*.log')):
 if not p.is_file() or p.stat().st_size>25000000:continue
 b=p.read_bytes();lines=b.decode(errors='replace').splitlines()
 fields={'txamp':set(),'pbch_rsrp':set(),'control_identity':set(),'control_state':set(),'sample_rate':set(),'coefficients':set(),'trigger_fields':set()}
 for line in lines:
  line=re.sub(r'\x1b\[[0-9;]*m','',line)
  for key,pat in [('txamp',r'TX_AMP\s*=\s*(-?\d+)'),('pbch_rsrp',r'pbch rx ok\. rsrp:\s*(-?\d+)')]:
   m=re.search(pat,line)
   if m:fields[key].add(int(m[1]))
  if re.search(r'ctrl_recv.*(?:boardId|boardid|board id|dna|DNA)',line):fields['control_identity'].add(line[:700])
  if re.search(r'(?:tx_att=|rxGain=|pa=\d|rx_gain.*osc|tx freq.*rx freq|ctrl_recv)',line,re.I) and not re.search(r'auth|key|nas|supi|imsi',line,re.I):
   if len(fields['control_state'])<30:fields['control_state'].add(line[:700])
  m=re.fullmatch(r'\s*(rx|tx): coef:\s*([0-9a-fA-F, ]+)\s*',line)
  if m:fields['coefficients'].add(m[1]+':'+m[2].strip())
  m=re.fullmatch(r'\s*(?:trig|trigout|trig_out|trigOutPara)\s*[:=]\s*([0-9xXa-fA-F,; =-]+)\s*',line)
  if m:fields['trigger_fields'].add(m[0])
  m=re.search(r'sample_rate\s*[:=]\s*(\d+)',line)
  if m:fields['sample_rate'].add(int(m[1]))
 if any(fields.values()):out['log_metrics'][str(p)]={'sha256':hashlib.sha256(b).hexdigest(),'bytes':len(b),'mtime':p.stat().st_mtime,**{k:sorted(v) for k,v in fields.items()}}
p=pathlib.Path('/home/oi/.bash_history')
if p.exists():
 b=p.read_bytes();out['history_sha256']=hashlib.sha256(b).hexdigest()
 for n,line in enumerate(b.decode(errors='replace').splitlines(),1):
  if re.search(r'password|secret|token|sshpass|supi|imsi|auth|nas.*key',line,re.I):continue
  # Only numeric RF options extracted, never whole shell commands.
  opts=re.findall(r'(?<!\w)(--(?:ue-rxgain|ue-txgain|cont-fo-comp|ue-fo-compensation|ue-nb-ant-rx|ue-nb-ant-tx|tx-backoff|rxgain|txgain)|-[Cr])(?:[ =]+(-?\d+(?:\.\d+)?))?',line)
  if opts and re.search(r'nr-(?:ue)?softmodem',line):out['history_rf_options'].append({'line':n,'options':opts})
  if re.search(r'(?<![\w])(?:saveDefault|setCtrlOsc|setCtrlFreq|setCoefRx|setCoefTx|debugMode|radioKeepAlive|rfCaliMode)(?![\w])',line):
   out.setdefault('history_named_rf_api_mentions',[]).append({'line':n,'names':sorted(set(re.findall(r'saveDefault|setCtrlOsc|setCtrlFreq|setCoefRx|setCoefTx|debugMode|radioKeepAlive|rfCaliMode',line)))})
  if re.search(r'(?:^|\s)(?:\./|[~/\w.-]+/)(?:main|trx_test|rf_test|SENSOR_TEST|upgrade)(?:\s|$)',line):
   out.setdefault('history_test_programs',[]).append({'line':n,'programs':re.findall(r'(?:^|\s)([~/\w.-]+/(?:main|trx_test|rf_test|SENSOR_TEST|upgrade))(?:\s|$)',line),'numeric_options':re.findall(r'(?<!\w)-[A-Za-z][ =]+-?\d+(?:\.\d+)?',line)})
p=pathlib.Path('/usr/local/lib/libdpdkrf.so')
if p.is_file():
 b=p.read_bytes();out['native_lower']={'path':str(p),'sha256':hashlib.sha256(b).hexdigest()}
 s=subprocess.run(['nm','-D',str(p)],capture_output=True,text=True,check=True).stdout
 out['native_lower']['state_symbols']=[x.strip() for x in s.splitlines() if re.search(r'getenv|fopen|[cC]ali|[cC]oef|[aA]mp|[gG]ain|[aA]tt|[rR]ate|[sS]ave|[lL]oad|[cC]trl|[dD]ebug',x)]
print(json.dumps(out))
'''

def main():
 p=argparse.ArgumentParser();p.add_argument('role',choices=['vendor_gnb','vendor_ue']);a=p.parse_args()
 code=REMOTE.replace('ROLE',repr(a.role));enc=base64.b64encode(code.encode()).decode()
 r=run(a.role,"python3 -c 'import base64;exec(base64.b64decode(\""+enc+"\"))'",timeout=100)
 if r.get('exit')!=0:raise RuntimeError('Supplier read-only audit failed: '+str({k:v for k,v in r.items() if k!='stdout'}))
 data=json.loads(r['stdout'])
 private=Path(__file__).resolve().parents[1]/'private_snapshots/vendor_rf_state_20261116';private.mkdir(parents=True,exist_ok=True)
 dest=private/(a.role+'.json');dest.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'role':a.role,'read_only':True,'driver_files':len(data['driver_files']),'logs':len(data['log_metrics']),'history_rf_options':len(data['history_rf_options']),'output_sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'top_dirs':data['top_dirs']},ensure_ascii=False))
if __name__=='__main__':main()
