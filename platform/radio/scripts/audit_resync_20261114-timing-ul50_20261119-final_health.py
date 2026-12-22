"""Cold readback of owned radio binaries and absence of leftover test processes."""
import json
from pathlib import Path
import shlex
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from remote_ops import run

expected = {
    'gnb':('yuzhuo', 'nr-softmodem', '6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7',
           '2f48671646ebc11118857f57bac33eb0193240b1405307e0f47ae0476e14b32c'),
    'ue':('kong', 'nr-uesoftmodem', '4c91fc157a2cdbb3932c728b6bbd3f9dc60135d77d298491a82549f24971e20b',
          '5001cd76c54cb11b6bd844f88b66f8752bc9338e88b742606f233af300e1fe95')}
answer = {}
for role, (user, binary, main_sha, adapter_sha) in expected.items():
    code = '''import hashlib,json,subprocess
from pathlib import Path
root=Path('/home/USER/fix_oran/hardware_migration_20261113/ran/build-dpdkrf')
exe=root/'BINARY'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
active=[]
for proc in Path('/proc').iterdir():
 if not proc.name.isdigit():continue
 try:
  if (proc/'exe').resolve()==exe:active.append(int(proc.name))
 except OSError:pass
port=subprocess.run(['ss','-H','-ltn','sport','=',':55231'],text=True,capture_output=True,check=True).stdout.strip()
udp=subprocess.run(['ss','-H','-lun','sport','=',':55231'],text=True,capture_output=True,check=True).stdout.strip()
print(json.dumps({'main_sha256':sha(exe),'adapter_sha256':sha(root/'liboai_dpdkrfdevif.so'),'active_owned_radio_PIDs':active,'test_TCP_listener_present':bool(port),'test_UDP_listener_present':bool(udp)}))
'''.replace('USER',user).replace('BINARY',binary)
    result = run(role, 'sudo -n python3 -c '+shlex.quote(code), 30)
    assert result.get('exit') == 0, role+' cold readback failed'
    data = json.loads(result['stdout'])
    assert data['main_sha256'] == main_sha and data['adapter_sha256'] == adapter_sha, role+' binary mismatch'
    assert not data['active_owned_radio_PIDs'] and not data['test_TCP_listener_present'] and not data['test_UDP_listener_present'], role+' test still active'
    answer[role] = data
answer['verified'] = True
(Path(__file__).parent/'final-health.json').write_text(json.dumps(answer, indent=2)+'\n')
print(json.dumps(answer))
