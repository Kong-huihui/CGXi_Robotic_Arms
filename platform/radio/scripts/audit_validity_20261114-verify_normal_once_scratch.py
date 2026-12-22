"""Read-only ELF/protected-file verification. No EAL or hardware access."""
import argparse,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent))
from remote_ops import run
SCRIPT=r'''
import hashlib,json,os,subprocess,time
from pathlib import Path
R=Path('/home/kong/fix_oran/hardware_migration_20261113');s=R/'private/ue-normal-once-v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
d=json.loads((s/'build-manifest.json').read_text())
assert all(sha(Path(p))==h for p,h in d['protected_sha256'].items())
env=dict(os.environ,LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(s)+':'+str(R/'deps/lib'))
checks=[]
for k in ('private_lower','executable'):
 p=Path(d[k]);assert sha(p)==d[k+'_sha256']
 r=subprocess.run(['ldd','-r',str(p)],env=env,text=True,capture_output=True,timeout=10)
 assert r.returncode==0 and 'undefined symbol' not in r.stdout+r.stderr and 'not found' not in r.stdout+r.stderr
 checks.append({'path':str(p),'sha256':sha(p),'ldd_r_exit':r.returncode,'undefined_symbols':False})
print(json.dumps({'checks':checks,'protected_unchanged':True,'protected_sha256':d['protected_sha256'],'no_EAL_RF_or_controls':True,'time_unix':time.time()}))
'''
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:print('Plan only: read ELF ldd -r and protected hashes; no EAL/RF');raise SystemExit()
 r=run('ue','sudo -n python3 -c '+shlex.quote(SCRIPT),30)
 if r.get('exit')!=0:print(r);raise SystemExit(1)
 d=json.loads(r['stdout']);(HERE/'normal-once-final-verification.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in d.items() if k!='protected_sha256'}))
