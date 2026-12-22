"""One authorized UE SSH session; read-only source/dependency inventory. No RF."""
import hashlib
import json
import shlex
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from remote_ops import run
remote = r'''
import hashlib,json,os,subprocess,time
from pathlib import Path
R=Path('/home/kong/fix_oran/hardware_migration_20261113')
D=R/'driver-source/dpdkrf_v4/linux_drv'
active=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  c=(p/'comm').read_text().strip()
  if c in ('nr-softmodem','nr-uesoftmodem'):
   active.append({'pid':int(p.name),'comm':c})
 except (FileNotFoundError,PermissionError,ProcessLookupError):pass
if active: raise SystemExit('REFUSE_RADIO_ACTIVE')
sources={}
for rel in ['dpdkrf_lib.c','dpdkrf_lib.h','drv_if.c','Makefile','OAI_IF/oai_if.c','OAI_IF/dpdkrf_if.h','OAI_IF/Makefile']:
 p=D/rel
 if p.is_file():sources[rel]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'text':p.read_text(errors='replace')}
for p in D.glob('vendor_rf_*.h'):
 sources[p.name]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'text':p.read_text(errors='replace')}
lower=D/'OAI_IF/libdpdkrf.so'
expected='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
assert hashlib.sha256(lower.read_bytes()).hexdigest()==expected,'LOWER_SHA_MISMATCH'
env=dict(os.environ,LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(lower.parent)+':'+str(R/'deps/lib'))
def cmd(args):
 p=subprocess.run(args,env=env,capture_output=True,text=True,timeout=15)
 return {'args':args,'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
out={'time_unix':time.time(),'lower_sha256':expected,'source_files':sources,
     'directory_files':[str(p.relative_to(D)) for p in D.iterdir() if p.is_file()],
     'commands':[cmd(['ldd',str(lower)]),cmd(['nm','-D','--defined-only',str(lower)]),cmd(['readelf','-d',str(lower)])],
     'deps':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [R/'deps-haswell/lib/librte_eal.so.21',R/'deps-haswell/lib/librte_ethdev.so.21']},
     'radio_active':active}
assert hashlib.sha256(lower.read_bytes()).hexdigest()==expected
print(json.dumps(out))
'''
if __name__=='__main__':
    result=run('ue','sudo -n python3 -c '+shlex.quote(remote),60)
    if result.get('exit')!=0:
        raise RuntimeError({k:result.get(k) for k in ('exit','error','stderr')})
    d=json.loads(result['stdout'])
    target=ROOT/'private_snapshots/iq_probe_current_inputs'
    target.mkdir(parents=True,exist_ok=True)
    (target/'read-receipt.json').write_text(json.dumps(d,indent=2),encoding='utf-8')
    for rel,item in d['source_files'].items():
        p=target/'source'/rel;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(item['text'],encoding='utf-8')
    summary={k:d[k] for k in ('time_unix','lower_sha256','deps','radio_active')}
    summary['source_hashes']={k:v['sha256'] for k,v in d['source_files'].items()}
    summary['commands_ok']=all(x['returncode']==0 for x in d['commands'])
    (Path(__file__).parent/'iq-probe-inputs-receipt.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary))
