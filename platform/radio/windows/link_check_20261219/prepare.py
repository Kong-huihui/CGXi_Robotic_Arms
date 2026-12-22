"""Check or restore volatile RF NIC settings through the active SSH path."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from remote_ops import run

helper = ROOT / 'so101_migration_20261119/overrides/scripts/ensure_dpdk_ready.py'
digest = '109a1b27f4f6e2d86233b1caee07a2972659ad7201f3fc2a11d92e1f4abebf16'
source = helper.read_bytes()
if hashlib.sha256(source).hexdigest() != digest:
    raise RuntimeError('Review changed preflight before use')
check = """    route=json.loads(run('ip','-j','route','get','10.249.26.1'))[0]['dev']
    require(route=={'gnb':'enp4s0','ue':'enp5s0'}[role],'Unexpected management route: '+route)"""
actual = """    from ipaddress import IPv4Address
    peer,_,local,_=SSH_PATH.split()
    peer,local=str(IPv4Address(peer)),str(IPv4Address(local))
    route=json.loads(run('ip','-j','route','get',peer,'from',local))[0]['dev']
    require(route in {'gnb':('enp4s0',),'ue':('enp5s0','wlp0s20f3')}[role],'Unexpected SSH path: '+route)
    require((Path('/sys/class/net')/route/'device').resolve(strict=True).name not in PCI[role],'SSH on RF NIC')
    addresses=json.loads(run('ip','-j','-4','addr','show','dev',route))[0]['addr_info']
    require(any(a['local']==local for a in addresses),'SSH address not on management NIC')"""
assert source.decode().count(check) == 1
code = "import sys\nSSH_PATH=sys.argv.pop(1)\n" + source.decode().replace(check,actual)

def prepare(role, apply):
    cmd = 'sudo -n python3 -I -B -c ' + shlex.quote(code) + ' "$SSH_CONNECTION" ' + role
    result = run(role,cmd + (' --apply' if apply else ''),60)
    if result.get('exit') != 0:
        raise RuntimeError(result.get('stderr') or result.get('error'))
    return json.loads(result['stdout'])

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    for apply in ([False,True] if args.apply else [False]):
        for role in ['gnb','ue']:
            print(json.dumps(prepare(role,apply)),flush=True)
