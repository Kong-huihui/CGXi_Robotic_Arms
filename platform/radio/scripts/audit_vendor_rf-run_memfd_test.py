"""Run a standalone C test on idle supplier gNB without remote file/project edits."""
from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser()
p.add_argument('source',type=Path)
p.add_argument('output',type=Path)
p.add_argument('cases',nargs='*')
a=p.parse_args()
source64=base64.b64encode(a.source.read_bytes()).decode()
script='''import base64,json,os,resource,subprocess
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
fd=os.memfd_create('standalone-rf-layout-test',0)
path='/proc/self/fd/'+str(fd)
source=base64.b64decode(SOURCE64)
p=subprocess.run(['gcc','-x','c','-','-std=c11','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer','-no-pie','-o',path],input=source,stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(fd,),timeout=30)
out={'compile_exit':p.returncode,'compile_stderr':p.stderr.decode(),'tests':[]}
if p.returncode==0:
 os.fchmod(fd,0o700)
 for case in CASES:
  env=dict(os.environ,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1')
  t=subprocess.run([path]+([] if case=='normal' else [case]),stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(fd,),env=env,timeout=60)
  out['tests'].append({'case':case,'exit':t.returncode,'stdout':t.stdout.decode(),'stderr':t.stderr.decode()})
print(json.dumps(out))
'''.replace('SOURCE64',repr(source64)).replace('CASES',repr(['normal']+a.cases))
encoded=base64.b64encode(script.encode()).decode()
result=run('vendor_gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=100)
a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
if result.get('exit')==0:
 parsed=json.loads(result['stdout'])
 print(json.dumps(parsed,ensure_ascii=False,indent=2))
else:print(json.dumps(result,ensure_ascii=False,indent=2))
