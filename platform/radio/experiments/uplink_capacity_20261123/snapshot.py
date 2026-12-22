"""Preserve today's live radio binaries and launch files privately before tests."""
from concurrent.futures import ThreadPoolExecutor
import datetime
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from remote_ops import run
from so101_radio_profile import select, CURRENT_PROFILE

profile = select(CURRENT_PROFILE)
remote_script = r'''
import hashlib, json, os, shutil, subprocess
from pathlib import Path
v = SETTINGS
root = Path(v['root'])
dest = root/'private'/v['snapshot']
owned = {'nr-softmodem', 'nr-uesoftmodem', 'iperf3'}
for proc in Path('/proc').iterdir():
    if proc.name.isdigit():
        try:
            assert (proc/'comm').read_text().strip() not in owned, 'Active radio or throughput process'
        except (FileNotFoundError, ProcessLookupError):
            pass
def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()
spec = dict(v['files'])
for directory in [root/'scripts', root/'configs']:
    for p in directory.iterdir():
        if p.is_file() and p.suffix in {'.py','.conf','.json','.sh'}:
            spec.setdefault(str(p), None)
if v['role'] == 'gnb':
    for p in (root/'private').glob('blind55*/run.conf'):
        spec[str(p)] = v['generated_conf_sha']
records = {}
os.umask(0o077)
dest.mkdir(mode=0o700, exist_ok=False)
for name, expected in sorted(spec.items()):
    src = Path(name)
    digest = sha(src)
    assert expected is None or digest == expected, f'{src.name} differs from current sealed profile'
    target = dest/src.relative_to('/')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, target)
    assert sha(target) == digest
    records[name] = {'sha256':digest,'bytes':src.stat().st_size,'mode':src.stat().st_mode & 0o777}
def git(path, *args):
    result = subprocess.run(['git','-c','safe.directory='+str(path),'-C',str(path),*args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None
report = {'role':v['role'],'copy_dir':str(dest),'files':records,
          'ran_commit':git(root/'ran','rev-parse','HEAD'), 'ran_dirty':bool(git(root/'ran','status','--porcelain')),
          'migration_commit':git(root,'rev-parse','HEAD'), 'migration_branch':git(root,'branch','--show-current')}
(dest/'receipt.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
'''

stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
def snapshot(role):
    user = {'gnb':'yuzhuo','ue':'kong'}[role]
    root = f'/home/{user}/fix_oran/hardware_migration_20261113'
    files = profile['expected'][role]['files']
    generated = files.get(root+'/private/CASE/run.conf')
    v = {'role':role, 'root':root,'snapshot':'ulcap_pretest_'+stamp,
         'generated_conf_sha':generated,'files':{k:h for k,h in files.items() if '/private/CASE/' not in k}}
    result = run(role, 'sudo -n python3 -c '+shlex.quote(remote_script.replace('SETTINGS',repr(v))), 90)
    assert result.get('exit') == 0, (role,result.get('stderr','')[-1400:],result.get('error'))
    return json.loads(result['stdout'])

with ThreadPoolExecutor(2) as pool:
    hosts = dict(zip(('gnb','ue'),pool.map(snapshot, ('gnb','ue'))))
receipt = {'UTC':stamp,'profile':CURRENT_PROFILE,'profile_sha256':profile['sha256'], 'hosts':hosts,
           'copy_scope':'Privately copied binaries, drivers, launchers and configuration. GitHub receives hashes and reviewed evidence only.'}
(HERE/'baseline-snapshot.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps({role:{k:r[k] for k in ('copy_dir','ran_commit','migration_commit','migration_branch')} |
                  {'copied_files':len(r['files'])} for role,r in hosts.items()}))
