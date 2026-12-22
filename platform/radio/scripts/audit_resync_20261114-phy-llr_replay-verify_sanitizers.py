"""Instrument the offline adapter/CRC/task shim, not the unchanged OAI DSOs."""
from pathlib import Path
import hashlib
import json
import shlex
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]))
import remote_ops

build=json.loads((HERE/'scratch-build.json').read_text())
scratch=build['scratch']
assert scratch.startswith('/tmp/oai-llr-replay-') and '..' not in scratch
record={'scope':'ASan/UBSan instrument host adapter, original CRC and task_ans only; DSO cores unchanged and not instrumented; leak checking off',
        'scratch':scratch,'adapter_source_sha256':hashlib.sha256((HERE/'decoder_adapter.c').read_bytes()).hexdigest()}
client=remote_ops.connect('vendor_gnb')
try:
    sftp=client.open_sftp();sftp.put(str(HERE/'decoder_adapter.c'),scratch+'/decoder_adapter.c');sftp.chmod(scratch+'/decoder_adapter.c',0o600);sftp.close()
    script=r'''
import hashlib,json,pathlib,subprocess,os
s=pathlib.Path(SCRATCH);previous=BUILD
out={'builds':[],'tests':[]}
env=dict(os.environ,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
def run(cmd):
 p=subprocess.run(['nice','-n','19','taskset','-c','0',*cmd],capture_output=True,text=True,timeout=60,env=env)
 return {'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
for name in ['own','vendor']:
 base=next(x['command'] for x in previous['builds'] if x['name']==name).copy()
 for sanitize in [False,True]:
  cmd=base.copy()
  if sanitize:
   cmd[cmd.index('-O2')]='-O1';cmd[1:1]=['-fsanitize=address,undefined','-fno-omit-frame-pointer'];cmd[-1]+='-asan'
  b=run(cmd);b.update(name=name,sanitize=sanitize,command=cmd)
  if not b['exit']:b['sha256']=hashlib.sha256(pathlib.Path(cmd[-1]).read_bytes()).hexdigest()
  out['builds'].append(b)
  if b['exit']:continue
  lib=next((s/(name+'_snapshot/ran')).rglob('libldpc.so'))
  for mcs in [19,20,21]:
   prefix=s/('nonzero-own-'+str(mcs))
   for mode in ['shared','independent']:
    r=run([cmd[-1],str(lib),str(prefix)+'.txt',str(prefix)+'.llr16',mode]);lines=[x for x in r['stdout'].splitlines() if x.startswith('{')]
    obj=json.loads(lines[-1]) if len(lines)==1 else None
    out['tests'].append({'name':name,'sanitize':sanitize,'fixture':mcs,'mode':mode,'passed':r['exit']==0 and bool(obj and obj['accepted']),'exit':r['exit'],'stderr':r['stderr']})
  # Invalid parameters must exit before invoking library or reading oversized data.
  good=(s/'nonzero-own-19.txt').read_text();words=good.split()
  malformed={}
  for key,index,value in [('C',4,'33'),('K',5,'8440'),('F',7,'495'),('Z',6,'383'),('R',15,'255'),('A',2,'118897'),('E',14,'15714')]:
   changed=words.copy();changed[index]=value;malformed[key]=' '.join(changed)
  malformed['trailing']=good+'garbage\n'
  for label,content in malformed.items():
   path=s/('bad-'+label+'.txt');path.write_text(content)
   r=run([cmd[-1],str(lib),str(path),str(s/'nonzero-own-19.llr16'),'shared'])
   out['tests'].append({'name':name,'sanitize':sanitize,'fixture':'reject_'+label,'passed':r['exit']==2 and 'adapter:' in r['stderr'] and 'Sanitizer' not in r['stderr'],'exit':r['exit'],'stderr':r['stderr']})
out['all_passed']=len(out['tests'])==56 and all(x['passed'] for x in out['tests'])
print(json.dumps(out))
'''.replace('SCRATCH',repr(scratch)).replace('BUILD',repr(build))
    _,stdout,stderr=client.exec_command('python3 -c '+shlex.quote(script),timeout=240)
    raw=stdout.read().decode();record['exit']=stdout.channel.recv_exit_status();record['stderr']=stderr.read().decode()
    if record['exit']==0:record.update(json.loads(raw))
    else:record['stdout']=raw
finally:
    client.close();(HERE/'sanitizer-results.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'exit':record.get('exit'),'all_passed':record.get('all_passed'),'test_count':len(record.get('tests',[])),
    'failed_builds':[x for x in record.get('builds',[]) if x['exit']], 'failed_tests':[x for x in record.get('tests',[]) if not x['passed']]}))
