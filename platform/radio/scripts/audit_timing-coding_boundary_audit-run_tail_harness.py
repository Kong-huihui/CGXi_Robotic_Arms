"""Authorized isolated supplier-host C harness. Never loads RF or edits its source."""
import hashlib
import json
from pathlib import Path
import shlex
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import remote_ops
ROOT=Path(__file__).resolve().parent
subdir='/home/oi/fix_oran_audit/coding_tail_selftest_'+str(time.time_ns())
client=remote_ops.connect('vendor_gnb')
try:
    _,so,se=client.exec_command('mkdir -m 700 '+shlex.quote(subdir),timeout=10)
    assert so.channel.recv_exit_status()==0,se.read().decode()
    sf=client.open_sftp()
    sf.put(str(ROOT/'tail_transport_harness.c'),subdir+'/tail_transport_harness.c')
    sf.close()
    script=r'''import os,subprocess,json,time,pathlib,hashlib
p=pathlib.Path(SCRATCH)
os.chdir(p)
allowed=os.sched_getaffinity(0)
cpu=min(allowed)
os.sched_setaffinity(0,{cpu});os.nice(19)
ci=pathlib.Path('/proc/cpuinfo').read_text()
flags=set(next(x.split(':',1)[1].split() for x in ci.splitlines() if x.startswith('flags')))
model=next(x.split(':',1)[1].strip() for x in ci.splitlines() if x.startswith('model name'))
base=['gcc','-std=gnu11','-O2','-march=haswell','-mno-avx512f','tail_transport_harness.c']
checks=[base+['-o','tail_avx2'],['./tail_avx2'],
 ['gcc','-std=gnu11','-O1','-g','-march=haswell','-mno-avx512f','-fsanitize=address,undefined','-fno-omit-frame-pointer','tail_transport_harness.c','-o','tail_avx2_san'],['./tail_avx2_san']]
avx512=set(['avx512f','avx512bw','avx512vbmi','avx512_bitalg'])<=flags
if avx512:
 checks += [['gcc','-std=gnu11','-O2','-mavx512f','-mavx512bw','-mavx512vbmi','-mavx512bitalg','tail_transport_harness.c','-o','tail_avx512'],['./tail_avx512']]
r={'role':'vendor_gnb','scratch':str(p),'cpu':cpu,'nice':os.nice(0),'cpu_model':model,'avx512_supported':avx512,'source_sha256':hashlib.sha256((p/'tail_transport_harness.c').read_bytes()).hexdigest(),'RF':False,'supplier_source_changed':False,'checks':[]}
for argv in checks:
 start=time.monotonic()
 try:
  v=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=120)
  item={'argv':argv,'exit':v.returncode,'stdout':v.stdout[-8000:],'stderr':v.stderr[-8000:],'seconds':time.monotonic()-start}
 except subprocess.TimeoutExpired as e:
  item={'argv':argv,'timeout':120,'seconds':time.monotonic()-start}
 r['checks'].append(item)
 (p/'result.json').write_text(json.dumps(r,indent=2))
 print(json.dumps({'step':len(r['checks']),'exit':item.get('exit'),'seconds':item['seconds'],'stdout':item.get('stdout',''),'stderr':item.get('stderr','')}),flush=True)
 if item.get('exit')!=0: break
r['all_pass']=all(x.get('exit')==0 for x in r['checks']) and len(r['checks'])==len(checks)
(p/'result.json').write_text(json.dumps(r,indent=2))
'''.replace('SCRATCH',repr(subdir))
    _,so,se=client.exec_command("python3 - <<'PY'\n"+script+"\nPY",timeout=900)
    for line in iter(so.readline,''):
        print(line.rstrip(),flush=True)
    err=se.read().decode(errors='replace')
    exitcode=so.channel.recv_exit_status()
    sf=client.open_sftp()
    with sf.file(subdir+'/result.json','rb') as f:
        data=f.read()
    sf.close()
    (ROOT/'tail-harness-remote-result.json').write_bytes(data)
    r=json.loads(data)
    assert r['source_sha256']==hashlib.sha256((ROOT/'tail_transport_harness.c').read_bytes()).hexdigest()
    print(json.dumps({'runner_exit':exitcode,'all_pass':r.get('all_pass'),'result':str(ROOT/'tail-harness-remote-result.json'),'stderr':err}),flush=True)
finally:
    client.close()
