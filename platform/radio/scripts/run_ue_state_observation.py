"""Bounded GET-only radio-state observation; no throughput claim."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import time
from remote_ops import connect

p=argparse.ArgumentParser(description=__doc__);p.add_argument('case')
p.add_argument('--normal-once',action='store_true',help='One reviewed, nonpersistent normal-work51 submission using a private diagnostic lower')
a=p.parse_args()
assert re.fullmatch('[A-Za-z0-9_-]+',a.case)
U='/home/kong/fix_oran/hardware_migration_20261113'
registration=json.loads(Path('audit_validity_20261114/'+('normal-once-scratch-build.json' if a.normal_once else 'ue-state-observe-scratch-build.json')).read_text())
target=registration['executable']
assert target==U+('/private/ue-normal-once-v1/ue_normal_once_probe' if a.normal_once else '/private/ue-state-observe-v1/ue_rf_state_observe')
out=Path('evidence')/(a.case+'-state-control');out.mkdir(exist_ok=False)
raw=Path('private_snapshots/rf_state')/a.case;raw.mkdir(parents=True,exist_ok=False)
result={'case':a.case,'operation':('One normal-work51 submission with before/after GET; no restart or persistent writes' if a.normal_once else 'GET-only transport with zero IQ return packets'),'start_unix':time.time()}
clients={}
def checked(role,cmd,timeout=25):
    _,o,e=clients[role].exec_command(cmd,timeout=timeout)
    data=o.read();error=e.read();rc=o.channel.recv_exit_status()
    assert rc==0,{'role':role,'exit':rc,'error':error.decode(errors='replace')}
    return data

try:
    for role in ('gnb','ue'):
        clients[role]=connect(role)
        assert not checked(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true').strip()
    checks=dict(registration['deps']);checks[target]=registration['executable_sha256']
    if a.normal_once:
        assert registration['protected_unchanged']
        checks.update(registration['protected_sha256'])
    code='''from pathlib import Path
import hashlib,json
checks=CHECKS
for path,digest in checks.items():assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest,path
prefixes=('own-uemap_','iqcheckmap_','ueobservemap_','uenormalmap_')
for p in Path('/proc').glob('[0-9]*'):
 try:
  assert not any('/dev/hugepages/'+x in (p/'maps').read_text() for x in prefixes),'Mapped radio/probe memory'
 except (FileNotFoundError,ProcessLookupError):pass
for prefix in prefixes:
 for f in Path('/dev/hugepages').glob(prefix+'*'):
  if f.name[len(prefix):].isdigit():
   assert f.is_file() and not f.is_symlink();f.unlink()
print('PREFLIGHT_OK')
'''.replace('CHECKS',repr(checks))
    assert checked('ue','sudo -n python3 -c '+shlex.quote(code)).strip()==b'PREFLIGHT_OK'
    checked('ue',f'mkdir -m 700 {U}/private/{a.case}')
    lower=(U+'/private/ue-normal-once-v1' if a.normal_once else U+'/driver-source/dpdkrf_v4/linux_drv/OAI_IF')
    libs=f'{U}/deps-haswell/lib:{lower}:{U}/deps/lib'
    args=[target,'--execute' if a.normal_once else '--observe','--','-l','2,4,12','--main-lcore','2','-a','0000:06:00.0','-a','0000:06:00.1','--file-prefix','uenormal' if a.normal_once else 'ueobserve','--socket-mem','3072','--force-max-simd-bitwidth=256']
    cmd=f'cd {U}/private/{a.case} && sudo -n timeout -s INT -k 3 20 env LD_LIBRARY_PATH={libs} '+shlex.join(args)+' > observe.log 2>&1'
    # This channel is created before the transport starts; it waits for bounded exit.
    _,o,e=clients['ue'].exec_command(cmd,timeout=30);o.read();e.read();result['exit']=o.channel.recv_exit_status()
    inspection='''from pathlib import Path
target=TARGET
for p in Path('/proc').glob('[0-9]*'):
 try:assert str((p/'exe').resolve())!=target,'Probe remains active'
 except (FileNotFoundError,ProcessLookupError):pass
print('EXITED')
'''.replace('TARGET',repr(target))
    assert checked('ue','sudo -n python3 -c '+shlex.quote(inspection)).strip()==b'EXITED'
    result['probe_exited']=True
    data=checked('ue',f'sudo -n cat {U}/private/{a.case}/observe.log');(raw/'observe.log').write_bytes(data)
    result['log_sha256']=hashlib.sha256(data).hexdigest()
    text=data.decode(errors='replace');prefix='UE_NORMAL_STATE ' if a.normal_once else 'UE_RF_STATE '
    states=[json.loads(line.removeprefix(prefix)) for line in text.splitlines() if line.startswith(prefix)]
    result['states']=states;result['executable_sha256']=checks[target]
    if a.normal_once:
        maps=checked('ue',f'sudo -n cat {U}/private/{a.case}/mapped-libraries.txt');(raw/'mapped-libraries.txt').write_bytes(maps)
        loaders=[json.loads(line.removeprefix('UE_NORMAL_LOADER ')) for line in text.splitlines() if line.startswith('UE_NORMAL_LOADER ')]
        reports=[json.loads(line.removeprefix('UE_NORMAL_RESULT ')) for line in text.splitlines() if line.startswith('UE_NORMAL_RESULT ')]
        result['loader']=loaders;result['normal_result']=reports
        assert len(loaders)==1 and loaders[0]['exact_path_matches']
        assert loaders[0]['private_lower']==registration['private_lower']
        assert registration['private_lower'].encode() in maps
        assert result['exit']==0 and len(states)==3 and all(s['identity_matches'] for s in states)
        assert len(reports)==1 and reports[0]['lower_submissions']==1 and reports[0]['unrequested_state_fields_unchanged']
    else:assert result['exit']==0 and len(states)==1 and states[0]['expected_identity_matches']
    result['observed']=True
    print(json.dumps({'case':a.case,'exit':result['exit'],'states':states,'normal_result':result.get('normal_result')}))
finally:
    if a.normal_once and 'ue' in clients and result.get('probe_exited'):
        try:
            code='''from pathlib import Path
import hashlib
checks=CHECKS
for path,digest in checks.items():assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest,path
print('UNCHANGED')
'''.replace('CHECKS',repr(registration['protected_sha256']))
            result['production_unchanged']=checked('ue','sudo -n python3 -c '+shlex.quote(code)).strip()==b'UNCHANGED'
        except Exception as error:result['production_check_error']=str(error)
    result['end_unix']=time.time();(out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    for client in clients.values():client.close()
