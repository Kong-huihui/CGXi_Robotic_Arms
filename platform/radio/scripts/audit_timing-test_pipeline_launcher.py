"""Local verifier/CLI/forwarding checks with an in-memory filesystem and SSH stub."""
from pathlib import Path, PurePosixPath
import ast,copy,hashlib,json,os,sys,time,types
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
checks=[]
registry={}

class P:
 def __init__(self,x):self.p=PurePosixPath(str(x))
 def __str__(self):return str(self.p)
 def __truediv__(self,x):return P(self.p/str(x))
 def __eq__(self,x):return isinstance(x,P) and self.p==x.p
 def __hash__(self):return hash(self.p)
 @property
 def name(self):return self.p.name
 @property
 def parent(self):return P(self.p.parent)
 def resolve(self):
  rec=registry.get(str(self),{})
  return (self.parent/rec['link']).resolve() if 'link' in rec else self
 def is_symlink(self):return 'link' in registry.get(str(self),{})
 def is_file(self):return 'data' in registry.get(str(self.resolve()),{})
 def is_absolute(self):return self.p.is_absolute()
 def is_relative_to(self,x):return self.p.is_relative_to(PurePosixPath(str(x)))
 def read_bytes(self):return registry[str(self.resolve())]['data']
 def read_text(self):return self.read_bytes().decode()
 def exists(self):return str(self) in registry or self.is_file()
 def stat(self):return types.SimpleNamespace(st_size=len(self.read_bytes()))
 def iterdir(self):return iter(P(x) for x in registry if PurePosixPath(x).parent==self.p)

def extract(path):
 s=path.read_text();tree=ast.parse(s)
 node=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='verified_ue_pipeline_variant')
 return ast.get_source_segment(s,node)

function=extract(ROOT/'radio_session.py')
assert function==extract(ROOT/'audit_timing/owned_thread_tuning.py')
ns={'Path':P,'json':json,'hashlib':hashlib,'re':__import__('re'),
    'os':types.SimpleNamespace(readlink=lambda p:registry[str(p)]['link'])}
exec(function,ns)
verify=ns['verified_ue_pipeline_variant']
r=P('/owned');operation=r/'variants/test5';package=operation/'pipeline5'
sha=lambda b:hashlib.sha256(b).hexdigest()
def put(path,value):registry[str(path)]={'data':value if isinstance(value,bytes) else json.dumps(value).encode()}
files={}
for name in ['nr-uesoftmodem','liboai_dpdkrfdevif.so','libdfts.so']:
 payload=(name+' compiled actual5').encode();put(package/name,payload)
 files[name]={'kind':'file','sha256':sha(payload),'bytes':len(payload),'mode':0o755}
registry[str(package/'liboai_device.so')]={'link':'liboai_dpdkrfdevif.so'}
files['liboai_device.so']={'kind':'symlink','target':'liboai_dpdkrfdevif.so',
 'resolved':str(package/'liboai_dpdkrfdevif.so'),'resolved_sha256':files['liboai_dpdkrfdevif.so']['sha256']}
cache=b'NRUE_RX_TO_TX_SLOTS:STRING=5\nAVX512:BOOL=OFF\n'
put(operation/'pipeline5-proof/CMakeCache.txt',cache)
external={}
for name in ['driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so','deps-haswell/lib/librte_eal.so.21.0']:
 payload=name.encode();put(r/name,payload);external[str(r/name)]={'sha256':sha(payload),'in_build':False}
baseline={'build':str(r/'ran/build-dpdkrf'),'source':{'head':'source-at-build'},
 'runtime_dependencies':dict(external,**{str(r/'ran/build-dpdkrf'/n):{'in_build':True,'sha256':'old3'}
                                      for n in ['liboai_dpdkrfdevif.so','libdfts.so']})}
state={'phase':'complete','main_build_restored':True,'baseline_outputs_exact':True,'variant_ready':True}
manifest={'actual_binary_pipeline_slots':5,'launch_ready':True,'requires_explicit_variant_aware_launcher':True,
 'main_build_cache_after_restore':3,'source_snapshot':'../baseline.json','build_proof':'../pipeline5-proof',
 'executable':str(package/'nr-uesoftmodem'),'runtime_ld_library_path_prefix':str(package),
 'executable_sha256':files['nr-uesoftmodem']['sha256'],'saved_cache_sha256':sha(cache),
 'runtime_outputs':files,'external_runtime_dependencies':external}
put(operation/'baseline.json',baseline);put(operation/'state.json',state);put(package/'variant-manifest.json',manifest)
gold=copy.deepcopy(registry)
def test(name,fn,fail=False):
 global registry
 registry=copy.deepcopy(gold)
 try:fn()
 except (AssertionError,KeyError,FileNotFoundError):
  if not fail:raise
 else:
  if fail:raise AssertionError('Expected rejection: '+name)
 checks.append({'name':name,'pass':True})
def change_json(path,key,value):
 item=json.loads(P(path).read_text());item[key]=value;put(P(path),item)
def mutate_then(path,key,value):
 change_json(path,key,value);verify(r,'test5')
test('valid package uses saved5 even though main restored3',lambda:verify(r,'test5'))
for key,value in [('main_build_restored',False),('phase','RESTORE_FAILED_DO_NOT_LAUNCH_RF'),('baseline_outputs_exact',False)]:
 test('reject state '+key,lambda k=key,v=value:mutate_then(operation/'state.json',k,v),True)
for key,value in [('actual_binary_pipeline_slots',3),('launch_ready',False),('executable','/other/nr-uesoftmodem')]:
 test('reject manifest '+key,lambda k=key,v=value:mutate_then(package/'variant-manifest.json',k,v),True)
def corrupt(path):put(path,b'changed');verify(r,'test5')
for path in [package/'nr-uesoftmodem',package/'libdfts.so',r/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so',operation/'pipeline5-proof/CMakeCache.txt']:
 test('reject changed '+str(path),lambda p=path:corrupt(p),True)
def extra():put(package/'unregistered.so',b'x');verify(r,'test5')
test('reject extra package library',extra,True)
def escape():registry[str(package/'liboai_device.so')]={'link':'../../other.so'};verify(r,'test5')
test('reject escaping alias',escape,True)
test('reject variant path traversal',lambda:verify(r,'../test5'),True)

radio_ast=ast.parse((ROOT/'radio_session.py').read_text())
map_if=next(x for x in ast.walk(radio_ast) if isinstance(x,ast.If) and
            isinstance(x.test,ast.Name) and x.test.id=='pipeline_variant' and
            any(isinstance(y,ast.Name) and y.id=='actual_maps' for y in ast.walk(x)))
map_code=compile(ast.fix_missing_locations(ast.Module(body=map_if.body,type_ignores=[])),'<runtime mapping gate>','exec')
def mapping_gate(mode):
 info=verify(r,'test5')
 exe=package/'nr-uesoftmodem';registry['/proc/99/exe']={'link':str(exe)}
 loaded=info['expected_package_maps']+list(info['external_dependencies'])+[str(exe)]
 if mode=='missing':loaded.remove(str(package/'libdfts.so'))
 if mode=='main':loaded.append(str(r/'ran/build-dpdkrf/libdfts.so'))
 if mode=='wrongexe':registry['/proc/99/exe']={'link':str(r/'ran/build-dpdkrf/nr-uesoftmodem')}
 if mode=='otherdpdk':loaded.append('/system/lib/librte_ethdev.so.21.0')
 if mode=='nohaswell':loaded.remove(str(r/'deps-haswell/lib/librte_eal.so.21.0'))
 text='\n'.join('000-111 r-xp 00 00:00 0 '+x for x in loaded)
 if mode=='deleted':text+='\n000-111 r-xp 00 00:00 0 '+str(package/'libdfts.so')+' (deleted)'
 env=dict(ns,verified_ue_pipeline_variant=verify,root=r,a=types.SimpleNamespace(ue_pipeline_variant='test5'),
          pipeline_variant=info,exe=exe,build=package,driverdir=r/'driver-source/dpdkrf_v4/linux_drv/OAI_IF',
          proc=types.SimpleNamespace(pid=99),map_text=text,libraries=[],time=time,
          manifest={'ue_pipeline_variant':dict(info,runtime_verified=False)})
 exec(map_code,env)
 assert env['manifest']['ue_pipeline_variant']['runtime_verified'] is True
test('runtime mapping gate accepts actual bundled libraries',lambda:mapping_gate('valid'))
for mode in ['missing','main','wrongexe','deleted','otherdpdk','nohaswell']:
 test('runtime mapping gate rejects '+mode,lambda mode=mode:mapping_gate(mode),True)

helper_ast=ast.parse((ROOT/'audit_timing/owned_thread_tuning.py').read_text())
helper_if=next(x for x in helper_ast.body if isinstance(x,ast.If) and isinstance(x.test,ast.Name) and x.test.id=='variant_record')
helper_code=compile(ast.fix_missing_locations(ast.Module(body=[helper_if],type_ignores=[])),'<thread executable guard>','exec')
def helper_gate(mode):
 info=verify(r,'test5');record=dict(info,runtime_verified=True)
 actual=P(info['executable'])
 session={'files':{str(actual):info['executable_sha256']},'command':['taskset','-c','6-11',str(actual)]}
 if mode=='wrongexe':actual=r/'ran/build-dpdkrf/nr-uesoftmodem'
 if mode=='unverified':record['runtime_verified']=False
 if mode=='badprovenance':record['saved_cache_sha256']='altered'
 if mode=='unregistered':record=None
 env=dict(ns,a=types.SimpleNamespace(role='ue'),root=r,variant_record=record,runtime_exe=actual,
          verified_ue_pipeline_variant=verify,session_manifest=session,executable_identity={'path':str(actual)})
 exec(helper_code,env)
test('thread tuning accepts only registered verified variant process',lambda:helper_gate('valid'))
for mode in ['wrongexe','unverified','badprovenance','unregistered']:
 test('thread tuning rejects '+mode,lambda mode=mode:helper_gate(mode),True)

def cli_prefix(file,argv,radio=False):
 text=file.read_text()
 cut="os.umask(0o077)" if radio else "if a.action!='status':"
 text=text[:text.index(cut)]
 with patch.object(sys,'argv',[str(file)]+argv),patch.object(os,'geteuid',return_value=0,create=True):
  exec(compile(text,str(file),'exec'),{'__file__':str(file)})
base=['start','sample','--ue-pipeline-variant','test5','--ue-control-reliable','--driver','rebuilt','--dpdk-haswell','--min-rxtxtime','8']
test('valid platform variant constraints',lambda:cli_prefix(ROOT/'platform_control.py',base))
for missing in ['--ue-control-reliable','--dpdk-haswell']:
 test('reject missing '+missing,lambda flag=missing:cli_prefix(ROOT/'platform_control.py',[x for x in base if x!=flag]),True)
test('reject platform min6',lambda:cli_prefix(ROOT/'platform_control.py',base[:-1]+['6']),True)
test('reject reference combination',lambda:cli_prefix(ROOT/'platform_control.py',base+['--gnb-reference']),True)
test('valid radio variant constraints',lambda:cli_prefix(ROOT/'radio_session.py',['ue']+base[1:],True))
test('reject gNB role variant',lambda:cli_prefix(ROOT/'radio_session.py',['gnb']+base[1:],True),True)

def platform_run(file,argv):
 calls=[];tunnel=0
 def fake_run(role,command,timeout):
  nonlocal tunnel
  calls.append((role,command))
  output=''
  if 'test ! -e' in command:output='NEW'
  elif command.startswith('nohup'):output='1234'
  elif 'ip -o -4 addr show oaitun_ue1' in command:
   tunnel+=1;output='' if tunnel==1 else 'inet 10.45.0.2/24'
  elif 'runtime_verified' in command:output='1'
  elif 'verify_ue_control.py' in command:output='{"state_verified":true}'
  return {'exit':0,'stdout':output,'stderr':''}
 module=types.SimpleNamespace(run=fake_run)
 with patch.dict(sys.modules,{'remote_ops':module}),patch.object(sys,'argv',[str(file)]+argv),patch.object(time,'sleep'):
  exec(compile(file.read_text(),str(file),'exec'),{'__file__':str(file)})
 return calls
registry=copy.deepcopy(gold)
old=ROOT/'audit_timing/pipeline_launcher_review/platform_control.py.before'
normal=['start','sample','--ue-control-reliable','--driver','rebuilt','--dpdk-haswell','--harq-link-diag']
assert platform_run(old,normal)==platform_run(ROOT/'platform_control.py',normal)
checks.append({'name':'default/HARQ platform remote commands byte-identical before and after','pass':True})
calls=platform_run(ROOT/'platform_control.py',base)
launch={role:cmd for role,cmd in calls if cmd.startswith('nohup')}
assert '--ue-pipeline-variant test5' in launch['ue'] and '--min-rxtxtime 8' in launch['ue']
assert '--ue-pipeline-variant' not in launch['gnb'] and '--min-rxtxtime 8' in launch['gnb']
checks.append({'name':'variant only forwarded UE; min8 is forwarded both roles','pass':True})
result={'status':'PASS','checks':checks,'count':len(checks),'scope':'No SSH, RF, files on UE, or builds; fake filesystem and SSH process only.'}
(ROOT/'audit_timing/pipeline_launcher_review/validation.json').write_text(json.dumps(result,indent=2))
print(json.dumps({'status':'PASS','count':len(checks)}))
