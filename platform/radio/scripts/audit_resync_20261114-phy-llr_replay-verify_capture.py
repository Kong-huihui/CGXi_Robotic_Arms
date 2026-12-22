"""Test candidate capture queue only in supplier scratch, no OAI process/RF."""
from pathlib import Path
import hashlib
import json
import shlex
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]))
import remote_ops

scratch=json.loads((HERE/'scratch-build.json').read_text())['scratch']
assert scratch.startswith('/tmp/oai-llr-replay-') and '..' not in scratch
record={'scratch':scratch,'scope':'Synthetic standalone capture producer/collector, no OAI source deployment or RF', 'source_sha256':{}}
client=remote_ops.connect('vendor_gnb')
try:
    sftp=client.open_sftp()
    for leaf in ('nr_private_llr_capture.h','capture_selftest.c','metadata.py','finalize_capture.py'):
        p=HERE/leaf;sftp.put(str(p),scratch+'/'+leaf);sftp.chmod(scratch+'/'+leaf,0o600);record['source_sha256'][leaf]=hashlib.sha256(p.read_bytes()).hexdigest()
    sftp.close()
    script=r'''
import hashlib,json,pathlib,subprocess,tempfile,os,sys
s=pathlib.Path(SCRATCH);out={'builds':[],'tests':[]};sys.path.insert(0,str(s))
from finalize_capture import finalize
env=dict(os.environ,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
for sanitize in [False,True]:
 exe=s/('capture-selftest'+('-asan' if sanitize else ''))
 cmd=['gcc','-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror',str(s/'capture_selftest.c'),'-pthread','-o',str(exe)]
 if sanitize:cmd[1:1]=['-fsanitize=address,undefined','-fno-omit-frame-pointer']
 p=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
 out['builds'].append({'sanitize':sanitize,'command':cmd,'exit':p.returncode,'stderr':p.stderr})
 if p.returncode:continue
 for kind in ['disabled','bad_directory','normal','invalid','stress']:
  directory=pathlib.Path(tempfile.mkdtemp(prefix='capture-'+kind+'-',dir=s));directory.chmod(0o755 if kind=='bad_directory' else 0o700)
  p=subprocess.run(['nice','-n','19',str(exe),kind,str(directory)],capture_output=True,text=True,env=env,timeout=30)
  t={'sanitize':sanitize,'kind':kind,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'passed':p.returncode==0}
  if kind in ('normal','stress') and p.returncode==0:
   (directory/'provenance.json').write_text(json.dumps({'synthetic':True,'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256((s/'capture_selftest.c').read_bytes()).hexdigest(),'decoder_library_sha256':'0'*64}))
   t['finalized']=finalize(directory,True)
   t['summary']=json.loads((directory/'summary.json').read_text())
   expected=hashlib.sha256(b''.join(int((i%61)-30).to_bytes(2,'little',signed=True) for i in range(235872))).hexdigest()
   t['passed']=t['passed'] and all(x['llr_sha256']==expected for x in t['finalized']['records']) and t['summary']['pending']==0 and t['summary']['io_errors']==0
   if kind=='normal':t['passed']=t['passed'] and t['finalized']['finalized']==12
   if kind=='stress':t['passed']=t['passed'] and 0<t['finalized']['finalized']<=12
  out['tests'].append(t)
out['all_passed']=len(out['tests'])==10 and all(x['passed'] for x in out['tests'])
print(json.dumps(out))
'''.replace('SCRATCH',repr(scratch))
    _,stdout,stderr=client.exec_command('python3 -c '+shlex.quote(script),timeout=180)
    raw=stdout.read().decode();record['exit']=stdout.channel.recv_exit_status();record['stderr']=stderr.read().decode()
    if record['exit']==0:record.update(json.loads(raw))
    else:record['stdout']=raw
finally:
    client.close();(HERE/'capture-test-results.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'exit':record.get('exit'),'all_passed':record.get('all_passed'),'count':len(record.get('tests',[])),
                 'failed_builds':[x for x in record.get('builds',[]) if x['exit']], 'failed_tests':[x for x in record.get('tests',[]) if not x['passed']]}))
