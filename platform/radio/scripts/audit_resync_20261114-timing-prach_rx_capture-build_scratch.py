"""Default local plan. --execute builds only a private gNB adapter and software tests."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import sys
import textwrap

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]))
from remote_ops import run

REMOTE=r'''
from pathlib import Path
import base64,hashlib,json,os,re,shlex,subprocess,time
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf'
stage=R/'private'/('gnb-rx-capture-'+time.strftime('%Y%m%dT%H%M%S',time.gmtime()))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_radio():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   if (p/'comm').read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('RADIO_ACTIVE')
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
no_radio()
receipt=json.loads(base64.b64decode(ASSETS['baseline-receipt.json']))
source=R/'ran/radio/DPDKRF/dpdkrf_oai.c'
original_obj=B/'radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/dpdkrf_oai.c.o'
protected=[R/x for x in receipt['protected']]+[R/x for x in receipt['files']]+[original_obj,B/'build.ninja',B/'.ninja_log',B/'.ninja_deps',B/'CMakeCache.txt']
before={str(p):sha(p) for p in protected}
for rel,h in receipt['protected'].items():assert sha(R/rel)==h,(rel,'SHA_DRIFT')
for rel,v in receipt['files'].items():assert sha(R/rel)==v['sha256'],(rel,'SOURCE_DRIFT')
commands=json.loads(base64.b64decode(ASSETS['build-inventory.json']))['commands']
assert len(commands)==2
live=subprocess.check_output(['ninja','-t','commands','oai_dpdkrfdevif'],cwd=B,text=True)
assert [l for l in live.splitlines() if 'dpdkrf_oai.c' in l or 'liboai_dpdkrfdevif.so' in l]==commands
stage.mkdir(mode=0o700)
result={'stage':str(stage),'RF_started':False,'production_installed':False,'status':'building','commands':[]}
try:
 for name,data in ASSETS.items():
  dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(base64.b64decode(data))
 (stage/'baseline').mkdir(exist_ok=True)
 (stage/'baseline/dpdkrf_oai.c').write_bytes(source.read_bytes())
 env=dict(os.environ,CCACHE_DISABLE='1',LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(R/'driver-source/OAI_IF')+':'+str(R/'deps/lib'))
 def execute(cmd,label,timeout=60):
  no_radio();result['commands'].append(cmd)
  p=subprocess.run(['taskset','-c','2','nice','-n','19']+cmd,cwd=B,env=env,capture_output=True,text=True,timeout=timeout)
  (stage/(label+'.log')).write_text(p.stdout+p.stderr)
  assert p.returncode==0,(label,p.returncode,(p.stdout+p.stderr)[-1600:])
  return p.stdout
 def compile_object(src,out,label):
  cmd=shlex.split(commands[0]);assert cmd[:2]==['/usr/bin/ccache','/usr/bin/cc'];cmd=cmd[1:]
  for flag in ['-o','-MF','-MT']:
   idx=cmd.index(flag);cmd[idx+1]=str(out if flag!='-MF' else out.with_suffix('.d'))
  assert cmd[-2]=='-c' and cmd[-1]==str(source);cmd[-1]=str(src)
  cmd+=['-iquote',str(source.parent)]
  execute(cmd,label)
 def link_object(obj,out,label):
  line=commands[1];assert line.startswith(': && ')
  line=line[5:].split(' && cd ',1)[0]
  cmd=shlex.split(line);assert cmd[0]=='/usr/bin/cc' and '-shared' in cmd
  cmd[cmd.index('-o')+1]=str(out)
  old='radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/dpdkrf_oai.c.o';assert cmd.count(old)==1
  cmd[cmd.index(old)]=str(obj)
  execute(cmd,label)
 base_obj=stage/'baseline.o';new_obj=stage/'capture.o'
 compile_object(stage/'baseline/dpdkrf_oai.c',base_obj,'baseline-compile')
 compile_object(stage/'dpdkrf_oai.c',new_obj,'capture-compile')
 for label,obj in [('original',original_obj),('baseline',base_obj)]:
  execute(['objcopy','--dump-section','.text='+str(stage/(label+'-text.bin')),str(obj),str(stage/(label+'-copy.o'))],label+'-text')
 assert (stage/'original-text.bin').read_bytes()==(stage/'baseline-text.bin').read_bytes(),'BASELINE_OBJECT_TEXT_MISMATCH'
 result['baseline_object_text_exact']=True
 link_object(base_obj,stage/'baseline.so','baseline-link')
 link_object(new_obj,stage/'liboai_dpdkrfdevif.so','capture-link')
 # Unresolved main-program imports must match the current adapter baseline.
 def ldd(path,label):
  p=subprocess.run(['ldd','-r',str(path)],env=env,capture_output=True,text=True,timeout=30)
  (stage/(label+'.log')).write_text(p.stdout+p.stderr)
  assert 'not found' not in p.stdout+p.stderr
  undefined=sorted(re.findall(r'undefined symbol: (\w+)',p.stdout+p.stderr))
  return undefined,p.stdout+p.stderr
 old_undefined,_=ldd(stage/'baseline.so','baseline-ldd-r')
 new_undefined,lddtext=ldd(stage/'liboai_dpdkrfdevif.so','capture-ldd-r')
 assert old_undefined==new_undefined,('NEW_UNRESOLVED',old_undefined,new_undefined)
 result['baseline_main_imports']=old_undefined
 result['dependencies']={}
 for line in lddtext.splitlines():
  m=re.search(r'=> (/\S+)',line)
  if m:
   path=Path(m[1]);result['dependencies'][str(path)]=sha(path)
   if path.name.startswith('librte_'):assert str(path).startswith(str(R/'deps-haswell/lib')+'/')
 result['software_tests']={}
 for variant,flags in [('normal',['-O2']),('asan-ubsan',['-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined'])]:
  exe=stage/('capture-fixture-'+variant)
  execute(['/usr/bin/cc','-std=gnu11','-Wall','-Wextra','-Werror','-march=haswell']+flags+[str(stage/'capture_fixture.c'),'-o',str(exe)],variant+'-compile')
  env['ASAN_OPTIONS']='detect_leaks=0:abort_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1'
  for mode in ['off','bad_mode','iq_conflict','bad_rate','full','gap','short','channels','origin','early']:
   folder=stage/(variant+'-'+mode);folder.mkdir()
   output=execute([str(exe),mode,str(folder)],variant+'-'+mode,20)
   if mode in ['off','bad_mode','iq_conflict','bad_rate']:assert not list(folder.iterdir())
   else:
    meta=json.loads((folder/'gnb-rx-40ms.json').read_text())
    data=folder/'gnb-rx-40ms.iq16'
    if mode=='full':
     assert meta['status']=='complete' and data.stat().st_size==19660800 and len(meta['records'])==80
     import struct
     block=struct.pack('<'+'h'*(61440*2),*[((i+8)*17+3)%65536-32768 for i in range(61440*2)])
     assert data.read_bytes()==block*80
    elif mode=='early':assert meta['status']=='incomplete' and data.stat().st_size==0 and not meta['records']
    else:assert meta['status']=='capture_error' and data.stat().st_size==0 and len(meta['records'])==2
   result['software_tests'][variant+'-'+mode]='pass'
 result['adapter_sha256']=sha(stage/'liboai_dpdkrfdevif.so')
 result['source_sha256']=sha(stage/'dpdkrf_oai.c');result['header_sha256']=sha(stage/'gnb_rx_capture.h')
 result['candidate_object_sha256']=sha(new_obj)
 result['status']='private_built_not_installed'
finally:
 after={str(p):sha(p) if p.exists() else None for p in protected}
 result['protected_before']=before;result['protected_after']=after;result['protected_unchanged']=before==after
 (stage/'build-manifest.json').write_text(json.dumps(result,indent=2)+'\n')
 assert before==after,'PROTECTED_FILES_CHANGED'
print(json.dumps(result))
'''

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');args=p.parse_args()
    names=['dpdkrf_oai.c','gnb_rx_capture.h','capture_fixture.c','capture.patch','candidate-manifest.json','baseline-receipt.json','build-inventory.json']
    assets={n:(HERE/n).read_bytes() for n in names}
    script='ASSETS='+repr({k:base64.b64encode(v).decode() for k,v in assets.items()})+'\n'+REMOTE
    compile(script,'<remote>','exec')
    if not args.execute:
        print(json.dumps({'mode':'plan','assets':{k:hashlib.sha256(v).hexdigest() for k,v in assets.items()},'RF':False,'install':False}));return
    result=run('gnb','sudo -n python3 -B -c '+shlex.quote(script),240)
    (HERE/'scratch-build-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    if result.get('exit')!=0:
        print(json.dumps({k:result.get(k) for k in ('exit','stderr','error')}));raise SystemExit(1)
    built=json.loads(result['stdout'])
    (HERE/'built-manifest.json').write_text(json.dumps(built,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:built[k] for k in ['stage','status','adapter_sha256','source_sha256','header_sha256','protected_unchanged','software_tests','baseline_object_text_exact','baseline_main_imports']},indent=2))

if __name__=='__main__':main()
