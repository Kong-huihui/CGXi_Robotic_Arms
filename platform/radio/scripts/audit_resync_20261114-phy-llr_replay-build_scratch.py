"""Copy snapshots to a fresh supplier scratch directory and build offline adapters.
Never writes the supplier checkout or starts a radio.
"""
from pathlib import Path
import hashlib
import json
import shlex
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import remote_ops

HERE = Path(__file__).resolve().parent
client = remote_ops.connect('vendor_gnb')
record = {'role': 'vendor_gnb', 'scope': 'fresh scratch compilation only; no production writes or RF'}
try:
    _, stdout, stderr = client.exec_command("python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix=\"oai-llr-replay-\",dir=\"/tmp\"))'", timeout=15)
    scratch = stdout.read().decode().strip()
    assert stdout.channel.recv_exit_status() == 0 and scratch.startswith('/tmp/oai-llr-replay-'), stderr.read().decode()
    record['scratch'] = scratch
    sftp = client.open_sftp()
    directories = {scratch}
    uploads = []
    selected = [HERE / 'decoder_adapter.c']
    selected += list((HERE/'own_snapshot/ran').rglob('*'))
    selected += list((HERE/'vendor_snapshot/ran').rglob('*'))
    for path in selected:
        if not path.is_file():
            continue
        relative = path.relative_to(HERE).as_posix()
        remote = scratch + '/' + relative
        remote_parent = remote.rsplit('/', 1)[0]
        components = [] if remote_parent == scratch else remote_parent.removeprefix(scratch + '/').split('/')
        parent = scratch
        for component in components:
            parent += '/' + component
            if parent not in directories:
                sftp.mkdir(parent, 0o700); directories.add(parent)
        sftp.put(str(path), remote)
        sftp.chmod(remote, 0o600)
        uploads.append({'relative': relative, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                        'bytes': path.stat().st_size})
    sftp.close()
    record['uploads'] = uploads
    script = r'''
import json,pathlib,subprocess,hashlib
s=pathlib.Path(SCRATCH)
vendor=s/'vendor_snapshot/ran';own=s/'own_snapshot/ran'
results=[]
for name,primary,flag in [('own',own,'0'),('vendor',vendor,'1')]:
 inc=[]
 for root in [primary,vendor]:
  inc += ['-I'+str(root),'-I'+str(root/'build-dpdkrf'),'-I'+str(root/'cmake_targets/ran_build/build'),'-I'+str(root/'openair1'),'-I'+str(root/'openair1/PHY'),'-I'+str(root/'radio/COMMON'),'-I'+str(root/'common/utils'),'-I'+str(root/'common/utils/LOG'),'-I'+str(root/'common/utils/T'),'-I'+str(root/'cmake_targets/ran_build/build/common/utils/T'),'-I'+str(root/'openair1/PHY/CODING')]
  inc += ['-I'+str(p) for p in sorted({p.parent for p in root.rglob('*.h')})]
 cmd=['gcc','-std=gnu11','-O2','-g','-mavx2','-mpclmul','-DMAX_NUM_CCs=1','-DT_TRACER','-DREPLAY_VENDOR='+flag,*inc,str(s/'decoder_adapter.c'),str(vendor/'common/utils/threadPool/task_ans.c'),str(vendor/'openair1/PHY/CODING/crc_byte.c'),'-rdynamic','-ldl','-lpthread','-lm','-lcrypto','-o',str(s/('adapter-'+name))]
 p=subprocess.run(['nice','-n','10',*cmd],capture_output=True,text=True,timeout=75)
 results.append({'name':name,'command':cmd,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'sha256':hashlib.sha256((s/('adapter-'+name)).read_bytes()).hexdigest() if p.returncode==0 else None})
print(json.dumps({'builds':results,'lscpu':subprocess.check_output(['lscpu'],text=True)}))
'''.replace('SCRATCH', repr(scratch))
    _, stdout, stderr = client.exec_command('python3 -c ' + shlex.quote(script), timeout=180)
    text = stdout.read().decode(); error = stderr.read().decode()
    record['exit'] = stdout.channel.recv_exit_status()
    record['stderr'] = error
    if record['exit'] == 0:
        record.update(json.loads(text))
    else:
        record['stdout'] = text
finally:
    client.close()
    (HERE/'scratch-build.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
print(json.dumps({'scratch':record.get('scratch'), 'exit':record.get('exit'),
                  'builds':[{k:v for k,v in b.items() if k not in ('command','stdout')}
                            for b in record.get('builds',[])]}))
