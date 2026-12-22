"""Temporarily install three reviewed capture DSOs; default plan makes no connection."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shlex
import time
from remote_ops import connect

RECEIPT = Path('audit_validity_20261114/prach-nic-capture-install.json')

REMOTE = r'''
from pathlib import Path
import hashlib,json,os,shutil,stat
root=Path(ROOT);stage=Path(STAGE);role=ROLE;rollback=ROLLBACK
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'),'Radio active'
  except (FileNotFoundError,ProcessLookupError):pass
idle()
assert role in ('gnb','ue') and stage.resolve()==stage and stage.parent==root/'control'
adapter=root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
lower=root/('driver-source/OAI_IF/libdpdkrf.so' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so')
exe=root/('ran/build-dpdkrf/nr-softmodem' if role=='gnb' else 'ran/build-dpdkrf/nr-uesoftmodem')
registry=root/'configs/prach-capture-registry.json'
alias=adapter.parent/'liboai_device.so'
assert alias.is_symlink() and alias.resolve()==adapter
expected_targets={'adapter':adapter} if role=='gnb' else {'adapter':adapter,'lower':lower}
for target in expected_targets.values():
 assert target.is_file() and not target.is_symlink() and target.resolve()==target
for p in Path('/proc').glob('[0-9]*'):
 try:
  maps=(p/'maps').read_text()
  assert not any(str(t) in maps for t in expected_targets.values()),'Candidate target still mapped'
 except (FileNotFoundError,ProcessLookupError):pass
def metadata(p):
 s=p.stat();return dict(mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,atime_ns=s.st_atime_ns,mtime_ns=s.st_mtime_ns)
def atomic_copy(src,dst,m):
 tmp=stage/('replace-'+dst.name)
 assert not tmp.exists();identity=None
 try:
  with tmp.open('xb') as output:
   s=os.fstat(output.fileno());identity=(s.st_dev,s.st_ino)
   with src.open('rb') as input_file:shutil.copyfileobj(input_file,output)
  os.chown(tmp,m['uid'],m['gid']);os.chmod(tmp,m['mode']);os.utime(tmp,ns=(m['atime_ns'],m['mtime_ns']))
  os.replace(tmp,dst)
 except BaseException:
  if tmp.exists() and identity is not None:
   s=tmp.stat();assert (s.st_dev,s.st_ino)==identity,'Foreign temporary file'
   tmp.unlink()
  raise
def protected_check(result):
 for name,expected in result['protected'].items():assert sha(Path(name))==expected,name
def verify_shape(result):
 assert result['role']==role and result['root']==str(root)
 assert set(result['artifacts'])==set(expected_targets)
 for name,item in result['artifacts'].items():
  assert item['target']==str(expected_targets[name])
  assert item['backup']==str(stage/(name+'.before.so'))
def restore(result,strict):
 idle();verify_shape(result);protected_check(result)
 # Validate every item before any restoration; never overwrite an unrelated change.
 for name,item in result['artifacts'].items():
  current=sha(Path(item['target']))
  assert current==item['candidate_sha256'] if strict else current in (item['candidate_sha256'],item['original_sha256']),('Foreign target',name)
  assert sha(Path(item['backup']))==item['original_sha256'],('Backup changed',name)
 if result['registry_before']:
  assert sha(stage/'registry.before.json')==result['registry_before_sha256']
 allowed={result['registry_sha256']}
 if not strict and result['registry_before']:allowed.add(result['registry_before_sha256'])
 if registry.exists():assert not registry.is_symlink() and sha(registry) in allowed,'Foreign registry'
 else:assert not strict and not result['registry_before'],'Missing registry'
 for name,item in reversed(tuple(result['artifacts'].items())):
  target=Path(item['target'])
  if sha(target)!=item['original_sha256']:atomic_copy(Path(item['backup']),target,item['metadata'])
 if result['registry_before']:
  atomic_copy(stage/'registry.before.json',registry,result['registry_metadata'])
 elif registry.exists():registry.unlink()
 for item in result['artifacts'].values():assert sha(Path(item['target']))==item['original_sha256']
 protected_check(result)
 result['status']='rolled_back_rf_off'
 (stage/'rollback.json').write_text(json.dumps(result,indent=2)+'\n')
 return result
if rollback:
 result=json.loads((stage/'installed.json').read_text())
 print(json.dumps(restore(result,True)));raise SystemExit()
plan=json.loads((stage/'plan.json').read_text())
assert plan['role']==role and plan['root']==str(root) and set(plan['artifacts'])==set(expected_targets)
assert plan['nic_capture']==(role=='ue')
protected_check(plan)
result=dict(plan,registry_before=registry.exists())
result['artifacts']={name:dict(item) for name,item in plan['artifacts'].items()}
for name,item in result['artifacts'].items():
 target=expected_targets[name];candidate=Path(item['candidate'])
 assert item['target']==str(target)
 assert candidate.resolve()==candidate and candidate.is_relative_to(root/'private') and not candidate.is_symlink()
 assert sha(candidate)==item['candidate_sha256'] and sha(target)==item['original_sha256']
 item['metadata']=metadata(target);item['backup']=str(stage/(name+'.before.so'))
 assert not Path(item['backup']).exists();shutil.copyfile(target,item['backup'])
 assert sha(Path(item['backup']))==item['original_sha256']
if registry.exists():
 assert registry.is_file() and not registry.is_symlink()
 result['registry_metadata']=metadata(registry);result['registry_before_sha256']=sha(registry)
 assert not (stage/'registry.before.json').exists();shutil.copyfile(registry,stage/'registry.before.json')
files={str(adapter):sha(adapter),str(exe):sha(exe),str(lower):sha(lower)}
for item in result['artifacts'].values():files[item['target']]=item['candidate_sha256']
record=dict(schema=1,mode='bounded-adapter-capture-v1',role=role,root=str(root),nic_capture=(role=='ue'),
 candidate_adapter_sha256=result['artifacts']['adapter']['candidate_sha256'],files=files,build_receipt_sha256=plan['build_receipt_sha256'])
if role=='ue':record['candidate_lower_sha256']=result['artifacts']['lower']['candidate_sha256']
raw=(json.dumps(record,indent=2)+'\n').encode();result['registry_sha256']=hashlib.sha256(raw).hexdigest()
(stage/'prepared.json').write_text(json.dumps(result,indent=2)+'\n')
try:
 idle()
 for name,item in result['artifacts'].items():atomic_copy(Path(item['candidate']),Path(item['target']),item['metadata'])
 (stage/'registry.new.json').write_bytes(raw);os.chmod(stage/'registry.new.json',0o600);os.replace(stage/'registry.new.json',registry)
 for item in result['artifacts'].values():assert sha(Path(item['target']))==item['candidate_sha256']
 assert sha(registry)==result['registry_sha256'];protected_check(result)
 result['status']='installed_rf_off';(stage/'installed.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
except BaseException as error:
 result['install_error']=type(error).__name__+': '+str(error)
 try:restore(result,False)
 except BaseException as rollback_error:result['rollback_error']=type(rollback_error).__name__+': '+str(rollback_error)
 (stage/'failure.json').write_text(json.dumps(result,indent=2)+'\n')
 raise
'''


def make_plan(role):
    assert role in ('gnb', 'ue')
    root = '/home/' + ('yuzhuo' if role == 'gnb' else 'kong') + '/fix_oran/hardware_migration_20261113'
    source = Path('audit_resync_20261114/timing/prach_rx_capture/built-manifest.json' if role == 'gnb'
                  else 'audit_validity_20261114/ue-nic-capture-build.json')
    raw = source.read_bytes(); build = json.loads(raw)
    assert build['protected_unchanged'] and build['RF_started'] is False
    protected = dict(build['protected_before'])
    adapter = root + '/ran/build-dpdkrf/liboai_dpdkrfdevif.so'
    alias = root + '/ran/build-dpdkrf/liboai_device.so'
    if adapter not in protected: protected[adapter] = protected.pop(alias)
    elif alias in protected: assert protected.pop(alias) == protected[adapter]
    artifacts = {'adapter': dict(target=adapter,
                 candidate=build.get('adapter', build['stage'] + '/liboai_dpdkrfdevif.so'),
                 candidate_sha256=build['adapter_sha256'], original_sha256=protected.pop(adapter))}
    if role == 'ue':
        lower = root + '/driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
        artifacts['lower'] = dict(target=lower, candidate=build['lower'], candidate_sha256=build['lower_sha256'],
                                  original_sha256=protected.pop(lower))
    assert all(v['candidate'].startswith(root+'/private/') for v in artifacts.values())
    assert all(len(v[k]) == 64 for v in artifacts.values() for k in ('candidate_sha256','original_sha256'))
    return dict(role=role, root=root, nic_capture=(role=='ue'), artifacts=artifacts, protected=protected,
                build_receipt_sha256=hashlib.sha256(raw).hexdigest())


def remote_script(role, root, stage, rollback):
    bindings = dict(ROOT=root, STAGE=stage, ROLE=role, ROLLBACK=rollback)
    return '\n'.join(k+'='+repr(v) for k,v in bindings.items())+'\n'+REMOTE


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback',action='store_true');parser.add_argument('--execute',action='store_true')
    args=parser.parse_args();roles=('gnb','ue')
    plans={r:make_plan(r) for r in roles} if not args.rollback else {}
    if not args.execute:
        print(json.dumps({'mode':'plan_no_network','rollback_requested':args.rollback,'plans':plans},indent=2));return
    receipt=json.loads(RECEIPT.read_text(encoding='utf-8')) if args.rollback else {'roles':{},'rf_started':False}
    clients={}
    def save():RECEIPT.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    def command(role,script):
        inp,out,err=clients[role].exec_command('sudo -n python3 -B -',timeout=45)
        inp.write(script);inp.flush();inp.channel.shutdown_write()
        text,error=out.read().decode(),err.read().decode()
        assert out.channel.recv_exit_status()==0,error
        return json.loads(text)
    try:
        for role in roles:clients[role]=connect(role)
        for role in roles:
            if args.rollback:
                entry=receipt['roles'][role];root=entry['plan']['root']
                entry['rollback']=command(role,remote_script(role,root,entry['stage'],True));save();continue
            plan=plans[role];root=plan['root'];stage=root+'/control/prach-nic-capture-install-'+str(time.time_ns())
            user='yuzhuo' if role=='gnb' else 'kong'
            creation=('from pathlib import Path\nimport os,pwd,json\n'
                      'p=Path('+repr(stage)+');root=Path('+repr(root)+')\n'
                      'assert p.parent==root/"control" and p.name.startswith("prach-nic-capture-install-") and not p.exists()\n'
                      'p.mkdir(mode=0o700);u=pwd.getpwnam('+repr(user)+');os.chown(p,u.pw_uid,u.pw_gid)\n'
                      'print(json.dumps({"stage":str(p),"owner_uid":u.pw_uid}))\n')
            command(role,creation)
            receipt['roles'][role]={'stage':stage,'plan':plan};save()
            sftp=clients[role].open_sftp()
            try:sftp.putfo(io.BytesIO((json.dumps(plan)+'\n').encode()),stage+'/plan.json')
            finally:sftp.close()
            receipt['roles'][role]['install']=command(role,remote_script(role,root,stage,False));save()
        receipt['status']='rolled_back_both_rf_off' if args.rollback else 'installed_both_rf_off';save()
        print(json.dumps({'status':receipt['status'],'roles':{r:receipt['roles'][r]['stage'] for r in roles}}))
    except BaseException:
        if not args.rollback:
            for role in reversed(tuple(receipt['roles'])):
                entry=receipt['roles'][role]
                if 'install' not in entry:continue
                try:entry['rollback_after_failure']=command(role,remote_script(role,entry['plan']['root'],entry['stage'],True))
                except BaseException as error:entry['rollback_error']=type(error).__name__+': '+str(error)
                save()
        raise
    finally:
        save()
        for client in clients.values():client.close()


if __name__=='__main__':main()
