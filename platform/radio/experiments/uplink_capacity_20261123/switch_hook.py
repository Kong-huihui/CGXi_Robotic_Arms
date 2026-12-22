"""Install or restore the reviewed gNB launch hook while the radio is idle."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from remote_ops import connect

parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['install','restore'])
args=parser.parse_args()
baseline=json.loads((HERE/'baseline-public.json').read_bytes())['hosts']['gnb']
remote_root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
copy_dir=baseline['copy_dir']
launcher='scripts/radio_session.py'
module='scripts/ul_capacity_config.py'
old_sha=baseline['files'][remote_root+'/'+launcher]['sha256']
new_sha=hashlib.sha256((HERE/'gnb_radio_candidate.py').read_bytes()).hexdigest()
module_sha=hashlib.sha256((HERE/'ul_capacity_config.py').read_bytes()).hexdigest()
stage=remote_root+'/private/ulcap_hook_20261123'
sealed=[p for p in baseline['files'] if p.endswith('/blind55_al8_guard/run.conf')]
assert len(sealed)==1
settings={'root':remote_root,'stage':stage,'sealed':sealed[0],'backup':copy_dir+remote_root+'/'+launcher,
          'launcher':launcher,'module':module,'old_sha':old_sha,'new_sha':new_sha,'module_sha':module_sha,'action':args.action}
code=r'''
import hashlib,json,os,subprocess,sys
from pathlib import Path
v=SETTINGS
root=Path(v['root']);stage=Path(v['stage'])
launcher=root/v['launcher'];module=root/v['module']
backup=Path(v['backup']); candidate=stage/'radio_session.py'; helper=stage/'ul_capacity_config.py'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for name in ('nr-softmodem','iperf3'):
    assert subprocess.run(['pgrep','-x',name], stdout=subprocess.DEVNULL).returncode == 1, 'Active experiment process'
assert sha(backup)==v['old_sha']
def put(dest, data, mode):
    tmp=dest.with_name(dest.name+'.ulcap-new')
    with tmp.open('xb') as stream:
        stream.write(data)
        stream.flush();os.fsync(stream.fileno())
    os.chmod(tmp,mode)
    os.chown(tmp,launcher.stat().st_uid,launcher.stat().st_gid)
    os.replace(tmp,dest)
if v['action']=='install':
    assert sha(launcher)==v['old_sha'] and not module.exists()
    assert sha(candidate)==v['new_sha'] and sha(helper)==v['module_sha']
    sys.path[:0]=[str(stage),str(root/'scripts')]
    import ul_capacity_config as config
    raw=Path(v['sealed']).read_bytes()
    proofs={name:config.configure(raw,name)[1] for name in config.PROFILES}
    compile(candidate.read_bytes(),str(launcher),'exec')
    put(module,helper.read_bytes(),0o644)
    put(launcher,candidate.read_bytes(),backup.stat().st_mode & 0o777)
    assert sha(launcher)==v['new_sha'] and sha(module)==v['module_sha']
else:
    assert sha(launcher)==v['new_sha'] and sha(module)==v['module_sha']
    put(launcher,backup.read_bytes(),backup.stat().st_mode & 0o777)
    assert sha(launcher)==v['old_sha']
    module.unlink()
    proofs=None
print(json.dumps({'action':v['action'],'launcher_sha256':sha(launcher),'derived_configs':proofs}))
'''.replace('SETTINGS',repr(settings))

client=connect('gnb')
try:
    def checked(cmd):
        _,out,err=client.exec_command(cmd,timeout=45)
        result=out.read().decode()
        assert out.channel.recv_exit_status()==0,err.read().decode()[-1400:]
        return result
    if args.action=='install':
        checked('mkdir -p '+shlex.quote(stage))
        with client.open_sftp() as sftp:
            sftp.put(str(HERE/'gnb_radio_candidate.py'),stage+'/radio_session.py')
            sftp.put(str(HERE/'ul_capacity_config.py'),stage+'/ul_capacity_config.py')
    data=json.loads(checked('sudo -n python3 -c '+shlex.quote(code)))
finally:
    client.close()
(HERE/f'hook-{args.action}.json').write_text(json.dumps(data,indent=2)+'\n')
print(data['action'],data['launcher_sha256'],len(data['derived_configs'] or {}))
