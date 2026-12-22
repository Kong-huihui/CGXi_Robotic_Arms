"""Run the registered GET-only gNB observer; never invoke its restart mode."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import sys
import time
from remote_ops import connect

case = sys.argv[1]
assert re.fullmatch(r'[A-Za-z0-9_-]+', case)
root = '/home/yuzhuo/fix_oran/hardware_migration_20261113'
registration = json.loads(Path('audit_validity_20261114/gnb-restart-scratch-build.json').read_text())
target = registration['executable']
assert target == root + '/private/gnb-rf-restart-bounded-v1/gnb_rf_restart_bounded'
output = Path('evidence') / (case + '-gnb-state-control')
output.mkdir(exist_ok=False)
private = Path('private_snapshots/rf_state') / case
private.mkdir(parents=True, exist_ok=False)
result = dict(case=case, operation='GET-only startup with zero IQ heartbeat; no restart or SET', start_unix=time.time())
clients = {}

def checked(role, command, timeout=30):
    _, out, err = clients[role].exec_command(command, timeout=timeout)
    data = out.read()
    error = err.read()
    assert out.channel.recv_exit_status() == 0, error.decode(errors='replace')
    return data

try:
    for role in ('gnb', 'ue'):
        clients[role] = connect(role)
        assert not checked(role, 'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true').strip()
    checks = dict(registration['deps'])
    checks.update(registration['protected_sha256'])
    checks[target] = registration['executable_sha256']
    code = '''from pathlib import Path
import hashlib
checks=CHECKS
for path,digest in checks.items():assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest,path
prefixes=('own-gnbmap_','gnbobservemap_')
for p in Path('/proc').glob('[0-9]*'):
 try:
  assert not any('/dev/hugepages/'+x in (p/'maps').read_text() for x in prefixes),'Mapped radio/probe memory'
 except (FileNotFoundError,ProcessLookupError):pass
for prefix in prefixes:
 for f in Path('/dev/hugepages').glob(prefix+'*'):
  if f.name[len(prefix):].isdigit():
   assert f.is_file() and not f.is_symlink();f.unlink()
print('PREFLIGHT_OK')
'''.replace('CHECKS', repr(checks))
    assert checked('gnb', 'sudo -n python3 -c ' + shlex.quote(code)).strip() == b'PREFLIGHT_OK'
    checked('gnb', f'mkdir -m 700 {root}/private/{case}')
    libraries = f'{root}/deps-haswell/lib:{root}/driver-source/OAI_IF:{root}/deps/lib'
    args = [target, '--observe', '--', '-l', '2,4,6', '--main-lcore', '2', '-a', '0000:05:00.0', '--file-prefix', 'gnbobserve', '--socket-mem', '2048', '--force-max-simd-bitwidth=256']
    command = f'cd {root}/private/{case} && sudo -n timeout -s INT -k 3 25 env LD_LIBRARY_PATH={libraries} ' + shlex.join(args) + ' > observe.log 2>&1'
    _, out, err = clients['gnb'].exec_command(command, timeout=35)
    out.read(); err.read()
    result['exit'] = out.channel.recv_exit_status()
    inspection = '''from pathlib import Path
target=TARGET
for p in Path('/proc').glob('[0-9]*'):
 try:assert str((p/'exe').resolve())!=target,'Probe remains active'
 except (FileNotFoundError,ProcessLookupError):pass
print('EXITED')
'''.replace('TARGET', repr(target))
    assert checked('gnb', 'sudo -n python3 -c ' + shlex.quote(inspection)).strip() == b'EXITED'
    result['probe_exited'] = True
    data = checked('gnb', f'sudo -n cat {root}/private/{case}/observe.log')
    (private / 'observe.log').write_bytes(data)
    result['log_sha256'] = hashlib.sha256(data).hexdigest()
    text = data.decode(errors='replace')
    result['states'] = [json.loads(line.removeprefix('RF_RESTART_STATE ')) for line in text.splitlines() if line.startswith('RF_RESTART_STATE ')]
    assert 'RF_RESTART_REQUEST' not in text
    result['restart_submitted'] = False
    result['executable_sha256'] = checks[target]
    assert result['exit'] == 0 and len(result['states']) == 1
    assert result['states'][0]['board_hw_fpga_eth'][:3] == [82605, 4, 20260907]
    result['observed'] = True
    print(json.dumps(result))
finally:
    result['end_unix'] = time.time()
    (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    for client in clients.values(): client.close()
