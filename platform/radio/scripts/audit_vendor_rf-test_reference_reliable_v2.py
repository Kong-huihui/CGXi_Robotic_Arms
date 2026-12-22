"""Offline exact-path/package/process/mapping/thread rejection tests. No SSH/RF."""
from pathlib import Path,PurePosixPath
import argparse,ast,copy,hashlib,io,json,os,re,sys,types,unittest,time,contextlib
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
sys.path.insert(0,str(HERE));sys.path.insert(0,str(ROOT))
import reference_reliable_v2 as guard
import patch_reference_v2_launchers as changes

class GuardTests(unittest.TestCase):
 def setUp(self):
  self.files={};self.links={};self.tasks={};self.saved={k:getattr(guard,k)for k in ['Path','ROOT','sha','os','REGISTRATION_SHA256']}
  files=self.files;links=self.links;tasks=self.tasks
  class P(PurePosixPath):
   def resolve(self):return P(links.get(str(self),str(self)))
   def is_symlink(self):return str(self)in links
   def read_text(self,*a,**kw):return files[str(self.resolve())]['data'].decode()
   def read_bytes(self):return files[str(self.resolve())]['data']
   def stat(self):
    ident=files[str(self.resolve())].get('identity',[1,99,100,1000])
    return types.SimpleNamespace(st_dev=ident[0],st_ino=ident[1],st_size=ident[2],st_mtime_ns=ident[3])
   def iterdir(self):return iter(P(x)for x in set(files)|set(links)if P(x).parent==self)
  self.P=P;guard.Path=P;guard.ROOT=P('/home/kong/fix_oran/hardware_migration_20261113');self.root=guard.ROOT
  guard.sha=lambda path:files[str(path.resolve())].get('sha',hashlib.sha256(path.read_bytes()).hexdigest())
  guard.os=types.SimpleNamespace(SCHED_RR=2,readlink=lambda p:links[str(p)],sched_getaffinity=lambda tid:tasks[tid]['affinity'],
   sched_getscheduler=lambda tid:tasks[tid]['scheduler'],sched_getparam=lambda tid:types.SimpleNamespace(sched_priority=tasks[tid]['priority']))
  def put(path,data=b'payload',sha=None):
   files[str(path)]={'data':data}
   if sha:files[str(path)]['sha']=sha
  self.put=put
  package=self.root/'reference-current-io'/guard.NAME;self.package=package;loader=package/'loader'
  self.adapter=loader/'liboai_dpdkrfdevif.so';put(self.adapter,sha='a'*64)
  links[str(loader/'liboai_device.so')]=str(self.adapter)
  # os.readlink must return relative alias, while resolve uses absolute target.
  guard.os.readlink=lambda p:'liboai_dpdkrfdevif.so'if str(p)==str(loader/'liboai_device.so')else links[str(p)]
  for name,h in guard.REF.items():put(self.root/'reference-ue-bin'/name,sha=h)
  put(self.root/guard.LOWER,sha=guard.LOWER_SHA)
  deps={}
  for name in ('librte_eal.so.21.0','librte_ethdev.so.21.0'):
   rel='deps-haswell/lib/'+name;put(self.root/rel,sha='d'*64)
   deps[rel]={'sha256':'d'*64,'identity':[1,99,100,1000]}
  self.reg={'version':1,'role':'ue','name':guard.NAME,'abi':guard.ABI,'source_hashes':guard.SOURCE_HASHES,
   'reference_hashes':guard.REF,'lower_sha256':guard.LOWER_SHA,'adapter_sha256':'a'*64,'protected_reference_unchanged':True,'dpdk_dependencies':deps}
  self.registry=package/'registration.json';put(self.registry,json.dumps(self.reg).encode())
  guard.REGISTRATION_SHA256=guard.sha(self.registry)
  info=guard.verify_package(self.root)
  self.work=self.root/'private/testv2';self.proc=P('/proc/99');self.exe=P(info['executable'])
  command=['taskset','-c','6-11',str(self.exe),'--thread-pool','6,8,10,13,14,15','--loader.oai_device.shlibpath',info['loader']]
  self.manifest={'role':'ue','reference_reliable_v2':dict(info,case='testv2',pid=99,start_ticks=12345,runtime_verified=True),
   'command':command,'files':{str(self.exe):guard.REF['nr-uesoftmodem'],str(self.root/guard.LOWER):guard.LOWER_SHA},
   'env':{'DPDKRF_UE_CTRL_RELIABLE':'1'},'experiment_options':{'ue_worker_profile':'e6'}}
  put(self.work/'radio.pid',b'99');put(self.proc/'stat',('99 (modem name) '+' '.join(['S']+['0']*18+['12345'])).encode())
  put(self.proc/'cmdline',b'\0'.join(x.encode()for x in command[3:])+b'\0')
  links[str(self.proc/'cwd')]=str(self.work);links[str(self.proc/'exe')]=str(self.exe)
  maps=[self.exe,self.adapter,self.root/guard.LOWER,self.root/'reference-ue-bin/libldpc.so',self.root/'reference-ue-bin/libdfts.so']+[self.root/p for p in deps]
  put(self.proc/'maps','\n'.join('0-1 r-xp 0 00:00 0 '+str(p)for p in maps).encode())
  names=[('Tpool'+str(i)+'_'+str(cpu),[cpu])for i,cpu in enumerate([6,8,10,13,14,15])]+[('DL__actor',list(range(6,12)))]*4+[('UL__actor',list(range(6,12)))]*2
  for i,(name,affinity)in enumerate(names,100):
   tid=i;task=self.proc/'task'/str(tid);put(task,b'');put(task/'comm',name.encode())
   tasks[tid]={'tid':tid,'comm':name,'affinity':affinity,'scheduler':2,'priority':97}
 def tearDown(self):
  for k,v in self.saved.items():setattr(guard,k,v)
 def live(self):return guard.verify_live(self.root,self.work,self.manifest)
 def test_valid(self):self.assertTrue(self.live()['verified'])
 def test_package_mutations(self):
  for path in [self.registry,self.adapter,self.root/guard.LOWER,self.exe,self.root/'reference-ue-bin/libldpc.so']:
   with self.subTest(path=str(path)):
    old=copy.deepcopy(self.files[str(path)]);self.files[str(path)]['sha']='bad'
    with self.assertRaises(AssertionError):self.live()
    self.files[str(path)]=old
 def test_unsealed(self):
  guard.REGISTRATION_SHA256='UNBUILT'
  with self.assertRaises(AssertionError):self.live()
 def test_trusted_builder_wrong_abi_still_rejected(self):
  self.reg['abi']=dict(guard.ABI,device_size=3145)
  self.files[str(self.registry)]['data']=json.dumps(self.reg).encode()
  guard.REGISTRATION_SHA256=guard.sha(self.registry)
  with self.assertRaises(AssertionError):self.live()
 def test_manifest_mutations(self):
  for field,value in [('runtime_verified',False),('case','other'),('pid',100),('start_ticks',12346),('adapter_sha256','bad'),('registration_sha256','bad')]:
   with self.subTest(field=field):
    old=self.manifest['reference_reliable_v2'][field];self.manifest['reference_reliable_v2'][field]=value
    with self.assertRaises(AssertionError):self.live()
    self.manifest['reference_reliable_v2'][field]=old
 def test_missing_registration(self):
  self.manifest.pop('reference_reliable_v2')
  with self.assertRaises(AssertionError):self.live()
 def test_mapping_rejections(self):
  path=str(self.proc/'maps');old=self.files[path]['data']
  variants=[old.replace(str(self.adapter).encode(),b'/tmp/adapter.so'),old+b' (deleted)',old+b'\n0-1 r-xp 0 00:00 0 '+str(self.root/'ran/build-dpdkrf/libldpc.so').encode(),
   old+b'\n0-1 r-xp 0 00:00 0 /tmp/librte_eal.so.21.0',old+b'\n0-1 r-xp 0 00:00 0 /tmp/liboai_device.so']
  for value in variants:
   self.files[path]['data']=value
   with self.assertRaises(AssertionError):self.live()
  self.files[path]['data']=old
 def test_worker_rejections(self):
  for field,value in [('affinity',[0]),('scheduler',0),('priority',96)]:
   old=self.tasks[100][field];self.tasks[100][field]=value
   with self.assertRaises(AssertionError):self.live()
   self.tasks[100][field]=old
  self.files[str(self.proc/'task/100/comm')]['data']=b'TpoolX_6'
  with self.assertRaises(AssertionError):self.live()
 def test_actor_rejection(self):
  self.tasks[106]['affinity']=[6]
  with self.assertRaises(AssertionError):self.live()
 def test_dpdk_identity_change(self):
  self.files[str(self.root/'deps-haswell/lib/librte_eal.so.21.0')]['identity']=[1,88,100,1000]
  with self.assertRaises(AssertionError):self.live()

class PatchTests(unittest.TestCase):
 def test_default_preparation_byte_identical(self):
  harness=(HERE/'check_reference_launcher.py').read_text(encoding='utf-8')
  function=ast.get_source_segment(harness,next(n for n in ast.parse(harness).body if isinstance(n,ast.FunctionDef)and n.name=='simulate'))
  ns={'PurePosixPath':PurePosixPath,'argparse':argparse,'ast':ast,'hashlib':hashlib,'json':json,'re':re,'sys':sys,'types':types,
   'sha':{'gnb':'660c7664237e91d0762501941e5968c15a20f1aeb5b94b8d7350eaa4462ed22a','ue':'1743127e566b660d8249b6c7012c8b012cdd4c0a4647bb60a11842f6b17de30f'}}
  exec(function,ns)
  original=(ROOT/'radio_session.py').read_text(encoding='utf-8');new=changes.radio(original)
  for role in ('gnb','ue'):
   for flags in ([],['--driver','rebuilt','--dpdk-haswell','--burst-tx'],['--'+role+'-reference','--reference-current-io','--driver','rebuilt','--dpdk-haswell']):
    with self.subTest(role=role,flags=flags):self.assertEqual(ns['simulate'](original,role,flags),ns['simulate'](new,role,flags))
 def test_platform_default_remote_commands_identical(self):
  original=(ROOT/'platform_control.py').read_text(encoding='utf-8');new=changes.platform(original)
  def run(source):
   calls=[];tunnel=0
   def fake(role,cmd,timeout):
    nonlocal tunnel
    calls.append((role,cmd));out=''
    if 'test ! -e'in cmd:out='NEW'
    elif cmd.startswith('nohup'):out='1234'
    elif 'ip -o -4 addr'in cmd:
     tunnel+=1;out=''if tunnel==1 else'inet 10.45.0.2/24'
    elif 'verify_ue_control.py'in cmd:out='{"state_verified":true}'
    return {'exit':0,'stdout':out,'stderr':''}
   with patch.dict(sys.modules,{'remote_ops':types.SimpleNamespace(run=fake)}),patch.object(time,'sleep'),patch.object(sys,'argv',['platform_control.py','start','defaultcheck','--driver','rebuilt','--ue-control-reliable']),contextlib.redirect_stdout(io.StringIO()):
    exec(compile(source,'<platform>','exec'),{'__file__':str(ROOT/'platform_control.py')})
   return calls
  self.assertEqual(run(original),run(new))
 def test_all_transforms_parse_idempotently(self):
  for name,fn in changes.TRANSFORMS.items():
   path=ROOT/name if name!='owned_thread_tuning.py'else HERE.parent/'audit_timing'/name
   old=path.read_text(encoding='utf-8');new=fn(old);ast.parse(new);self.assertEqual(fn(new),new)
 def test_cli(self):
  a=types.SimpleNamespace(reference_reliable_v2=True,ue_reference=True,gnb_reference=False,reference_current_io=False,
   role='ue',driver='rebuilt',ue_driver=None,dpdk_haswell=True,ue_control_reliable=True,ue_worker_profile='e6',ue_wide_cpus=True,
   pcore_workers=False,cont_fo_comp=0,ue_pipeline_variant=None,harq_link_diag=False,pdcp_reordering_ms=None,
   ue_ldpc_input_shift=None,ue_ldpc_iterations=None,burst_tx=True)
  for platform in (False,True):guard.validate_cli(a,platform)
  for key,value in [('ue_reference',False),('reference_current_io',True),('ue_control_reliable',False),('driver','installed'),
   ('dpdk_haswell',False),('ue_worker_profile','e4'),('harq_link_diag',True),('cont_fo_comp',1),('ue_ldpc_input_shift',0),('ue_ldpc_input_shift',1),('burst_tx',False)]:
   old=getattr(a,key);setattr(a,key,value)
   with self.assertRaises(AssertionError):guard.validate_cli(a)
   setattr(a,key,old)

if __name__=='__main__':unittest.main()
