"""Temporarily install reviewed capture adapters; keep source/main/lower unchanged."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shlex
import time
from remote_ops import connect

REMOTE = r'''
from pathlib import Path
import hashlib,json,os,shutil,stat
root=Path(ROOT);stage=Path(STAGE);role=ROLE;rollback=ROLLBACK
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'),'Radio active'
  except (FileNotFoundError,ProcessLookupError):pass
idle()
target=root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
registry=root/'configs/prach-capture-registry.json'
assert target.is_file() and not target.is_symlink() and target.resolve()==target
assert stage.resolve()==stage and stage.parent==root/'control'
assert (target.parent/'liboai_device.so').is_symlink() and (target.parent/'liboai_device.so').resolve()==target
for p in Path('/proc').glob('[0-9]*'):
 try:assert str(target) not in (p/'maps').read_text(),'Adapter remains mapped'
 except (FileNotFoundError,ProcessLookupError):pass
def metadata(p):
 s=p.stat();return dict(mode=stat.S_IMODE(s.st_mode),uid=s.st_uid,gid=s.st_gid,atime_ns=s.st_atime_ns,mtime_ns=s.st_mtime_ns)
def restore_metadata(p,m):
 os.chown(p,m['uid'],m['gid']);os.chmod(p,m['mode']);os.utime(p,ns=(m['atime_ns'],m['mtime_ns']))
def atomic_copy(src,dst,m):
 tmp=stage/('replace-'+dst.name)
 assert not tmp.exists();shutil.copyfile(src,tmp);restore_metadata(tmp,m);os.replace(tmp,dst)
if rollback:
 result=json.loads((stage/'installed.json').read_text())
 assert result['role']==role and result['root']==str(root)
 assert sha(target)==result['candidate_adapter_sha256'],'Refuse foreign adapter mutation'
 assert sha(registry)==result['registry_sha256'],'Refuse foreign registry mutation'
 assert sha(stage/'adapter.before.so')==result['original_adapter_sha256']
 for name,expected in result['protected'].items():assert sha(Path(name))==expected,name
 atomic_copy(stage/'adapter.before.so',target,result['adapter_metadata'])
 if result['registry_before']:
  atomic_copy(stage/'registry.before.json',registry,result['registry_metadata'])
 else:registry.unlink()
 assert sha(target)==result['original_adapter_sha256']
 result.update(status='rolled_back_rf_off',restored_sha256=sha(target))
 (stage/'rollback.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));raise SystemExit()
plan=json.loads((stage/'plan.json').read_text())
assert plan['role']==role and plan['root']==str(root)
candidate=Path(plan['candidate'])
assert candidate.resolve()==candidate and candidate.is_relative_to(root/'private') and not candidate.is_symlink()
assert sha(candidate)==plan['candidate_adapter_sha256']
assert sha(target)==plan['original_adapter_sha256']
for name,expected in plan['protected'].items():assert sha(Path(name))==expected,name
result=dict(plan,adapter_metadata=metadata(target),registry_before=registry.exists())
shutil.copyfile(target,stage/'adapter.before.so')
if registry.exists():
 assert registry.is_file() and not registry.is_symlink()
 result['registry_metadata']=metadata(registry);shutil.copyfile(registry,stage/'registry.before.json')
exe=root/('ran/build-dpdkrf/nr-softmodem' if role=='gnb' else 'ran/build-dpdkrf/nr-uesoftmodem')
lower=root/('driver-source/OAI_IF/libdpdkrf.so' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so')
record=dict(schema=1,mode='bounded-adapter-capture-v1',role=role,root=str(root),candidate_adapter_sha256=sha(candidate),
 files={str(target):sha(candidate),str(exe):sha(exe),str(lower):sha(lower)},build_receipt_sha256=plan['build_receipt_sha256'])
raw=(json.dumps(record,indent=2)+'\n').encode();result['registry_sha256']=hashlib.sha256(raw).hexdigest()
(stage/'prepared.json').write_text(json.dumps(result,indent=2)+'\n')
changed=False
try:
 idle();atomic_copy(candidate,target,result['adapter_metadata']);changed=True
 (stage/'registry.new.json').write_bytes(raw);os.chmod(stage/'registry.new.json',0o600);os.replace(stage/'registry.new.json',registry)
 assert sha(target)==plan['candidate_adapter_sha256'] and sha(registry)==result['registry_sha256']
 for name,expected in plan['protected'].items():assert sha(Path(name))==expected,name
 result['status']='installed_rf_off';(stage/'installed.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
except BaseException:
 if changed:
  assert sha(target)==plan['candidate_adapter_sha256']
  atomic_copy(stage/'adapter.before.so',target,result['adapter_metadata'])
 if result['registry_before']:
  atomic_copy(stage/'registry.before.json',registry,result['registry_metadata'])
 elif registry.exists():
  assert sha(registry)==result['registry_sha256'];registry.unlink()
 raise
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback', action='store_true')
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    receipt_path = Path('audit_validity_20261114/prach-capture-install.json')
    if not args.execute:
        print('Use --execute for reviewed temporary adapter installation or --rollback --execute')
        return
    roles = ('gnb', 'ue')
    clients = {role: connect(role) for role in roles}
    receipt = json.loads(receipt_path.read_text()) if args.rollback else {'roles': {}, 'rf_started': False}
    def command(role, code):
        _, out, err = clients[role].exec_command('sudo -n python3 -B -c ' + shlex.quote(code), timeout=35)
        text, error = out.read().decode(), err.read().decode()
        assert out.channel.recv_exit_status() == 0, error
        return json.loads(text)
    def script(role, root, stage, rollback):
        return REMOTE.replace('ROOT', repr(root)).replace('STAGE', repr(stage)).replace('ROLE', repr(role)).replace('ROLLBACK', repr(rollback))
    try:
        for role in roles:
            root = '/home/' + ('yuzhuo' if role == 'gnb' else 'kong') + '/fix_oran/hardware_migration_20261113'
            if args.rollback:
                stage = receipt['roles'][role]['stage']
                receipt['roles'][role]['rollback'] = command(role, script(role, root, stage, True))
                continue
            source = Path('audit_resync_20261114/timing/prach_rx_capture/built-manifest.json' if role == 'gnb' else 'audit_validity_20261114/ue-tx-capture-build.json')
            build = json.loads(source.read_text())
            candidate = build.get('adapter', build['stage'] + '/liboai_dpdkrfdevif.so')
            protected = dict(build['protected_before'])
            target = root + '/ran/build-dpdkrf/liboai_dpdkrfdevif.so'
            alias = root + '/ran/build-dpdkrf/liboai_device.so'
            if target not in protected:
                protected[target] = protected.pop(alias)
            elif alias in protected:
                assert protected.pop(alias) == protected[target]
            plan = dict(role=role, root=root, candidate=candidate, candidate_adapter_sha256=build['adapter_sha256'],
                        original_adapter_sha256=protected.pop(target), protected=protected,
                        build_receipt_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            stage = root + '/control/prach-capture-install-' + str(time.time_ns())
            user = 'yuzhuo' if role == 'gnb' else 'kong'
            _, out, err = clients[role].exec_command('sudo -n mkdir -m 700 ' + shlex.quote(stage) +
                ' && sudo -n chown ' + user + ':' + user + ' ' + shlex.quote(stage))
            out.read(); error = err.read(); assert out.channel.recv_exit_status() == 0, error
            sftp = clients[role].open_sftp()
            sftp.putfo(io.BytesIO(json.dumps(plan).encode()), stage + '/plan.json'); sftp.close()
            receipt['roles'][role] = {'stage': stage, 'install': command(role, script(role, root, stage, False))}
            receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
        receipt['status'] = 'rolled_back_both_rf_off' if args.rollback else 'installed_both_rf_off'
        print(json.dumps({'status': receipt['status'], 'roles': {role: receipt['roles'][role]['stage'] for role in roles}}))
    except BaseException:
        if not args.rollback:
            for role in reversed(tuple(receipt['roles'])):
                entry = receipt['roles'][role]
                if 'install' not in entry: continue
                try:
                    root = entry['install']['root']
                    entry['rollback_after_failure'] = command(role, script(role, root, entry['stage'], True))
                except Exception as error:
                    entry['rollback_error'] = type(error).__name__ + ': ' + str(error)
        raise
    finally:
        receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
        for client in clients.values(): client.close()


if __name__ == '__main__':
    main()
