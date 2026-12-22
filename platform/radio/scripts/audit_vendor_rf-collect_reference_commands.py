"""Read Ninja target commands and source includes only; never execute commands."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
script=r'''
import json,pathlib,subprocess
r=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
out={}
for repo in ['reference-gnb','reference-ue']:
 build=r/repo/'build-reference'
 p=subprocess.run(['ninja','-C',str(build),'-t','commands','oai_dpdkrfdevif'],capture_output=True,text=True,timeout=20)
 out[repo]={'exit':p.returncode,'stderr':p.stderr,'commands':[line for line in p.stdout.splitlines() if 'dpdkrf_oai.c' in line or 'liboai_dpdkrfdevif.so' in line]}
 f=r/repo/'openair1/PHY/impl_defs_top.h'
 lines=f.read_text().splitlines();out[repo]['amp_pipeline']=[str(i)+':'+line for i,line in enumerate(lines,1) if 'AMP_SHIFT' in line or 'RX_TO_TX' in line]
 for name in ['dpdkrf_oai.h','dpdkrf_if.h']:
  out[repo][name]=(r/repo/'radio/DPDKRF'/name).read_text()
print(json.dumps(out))
'''
encoded=base64.b64encode(script.encode()).decode()
result=run('gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=50)
Path(__file__).with_name('reference_target_commands_raw.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
assert result.get('exit')==0,result
data=json.loads(result['stdout']);Path(__file__).with_name('reference_target_commands.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
for repo,d in data.items():
 print(repo,'ninja exit',d['exit'],d['stderr'],d['amp_pipeline'])
 print('\n'.join(d['commands']))
