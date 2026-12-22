"""Privileged structured launch of the read-only continuity monitor."""

LAUNCH = r'''
from pathlib import Path
import hashlib,os,re,subprocess,sys
assert v['role'] in ('gnb','ue') and re.fullmatch('[A-Za-z0-9_-]+',v['case'])
assert type(v['seconds']) is int and 10<=v['seconds']<=3700
root=Path('/home/'+('yuzhuo' if v['role']=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113')
assert str(root)==v['root'] and root.resolve()==root
work=root/'private'/v['case'];helper=root/'scripts/continuity_monitor.py'
assert work.is_dir() and work.resolve()==work and not work.is_symlink()
assert helper.is_file() and helper.resolve()==helper and not helper.is_symlink()
assert hashlib.sha256(helper.read_bytes()).hexdigest()==v['helper_sha256']
log=work/'continuity-monitor-launch.log'
assert not log.exists() and not log.is_symlink()
for name in ('continuity-memory.jsonl','continuity-memory-ready.json','continuity-memory-summary.json'):
    existing=work/name
    assert not existing.exists() and not existing.is_symlink()
command=[sys.executable,str(helper),v['role'],v['case'],'--seconds',str(v['seconds'])]
with log.open('xb') as output:
    os.chmod(log,0o600)
    process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,
                             start_new_session=True,cwd=work,close_fds=True)
print(json.dumps({'role':v['role'],'case':v['case'],'pid':process.pid,'command':command,
                  'log':str(log),'helper_sha256':v['helper_sha256']}))
'''
