"""Explicit read-only gNB source receipt; refuses any nr-* radio process."""
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from remote_ops import run

SCRIPT = r'''
from pathlib import Path
import hashlib,json,subprocess,time
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
active=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  comm=(p/'comm').read_text().strip()
  if comm in ('nr-softmodem','nr-uesoftmodem'): active.append({'pid':int(p.name),'comm':comm})
 except (FileNotFoundError,PermissionError,ProcessLookupError):pass
assert not active,'RADIO_ACTIVE'
protected={}
for rel,expected in {
 'ran/build-dpdkrf/nr-softmodem':'8caa7fc67ffd2a29686c7ceced9878a3efc619877ce6a581fa259f87ad9c57a8',
 'ran/build-dpdkrf/liboai_device.so':'947fdd6efcdbb321702601b409ab73ae7071a95f1eca4d0c0747b074e036a633',
 'driver-source/OAI_IF/libdpdkrf.so':'997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8',
}.items():
 p=R/rel; actual=hashlib.sha256(p.read_bytes()).hexdigest();assert actual==expected,(rel,actual)
 protected[rel]=actual
files={}
for rel in ['ran/radio/DPDKRF/dpdkrf_oai.c','ran/radio/DPDKRF/dpdkrf_oai.h','ran/radio/DPDKRF/dpdkrf_timestamp.h','driver-source/OAI_IF/dpdkrf_if.h']:
 p=R/rel; raw=p.read_bytes();files[rel]={'sha256':hashlib.sha256(raw).hexdigest(),'text':raw.decode()}
print(json.dumps({'unix':time.time(),'active_radio':active,'protected':protected,'files':files}))
'''

if __name__ == '__main__':
    result = run('gnb', 'sudo -n python3 -B -c ' + shlex.quote(SCRIPT), 45)
    if result.get('exit') != 0:
        raise RuntimeError({k: result.get(k) for k in ('exit', 'error', 'stderr')})
    receipt = json.loads(result['stdout'])
    for rel, item in receipt['files'].items():
        raw = item.pop('text').encode()
        assert hashlib.sha256(raw).hexdigest() == item['sha256']
        dest = HERE / 'baseline' / Path(rel).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
    (HERE/'baseline-receipt.json').write_text(json.dumps(receipt, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))
