"""Offline execution of actual launch-preparation code against an in-memory FS.

Never runs RF, SSH, subprocess, real mkdir or scheduling/system operations.
Stops before the launcher signal/tuning/spawn section. Compares old/new own and
legacy-reference manifests, then verifies overlay role guards and final argv.
"""
from pathlib import Path,PurePosixPath
import argparse,ast,hashlib,json,re,sys,types
b=Path(__file__).parent;w=b.parent
before=(b/'radio_session_before_reference_current_io.py').read_text(encoding='utf-8')
after=(w/'radio_session.py').read_text(encoding='utf-8')
sha={'gnb':'660c7664237e91d0762501941e5968c15a20f1aeb5b94b8d7350eaa4462ed22a',
     'ue':'1743127e566b660d8249b6c7012c8b012cdd4c0a4647bb60a11842f6b17de30f'}

def simulate(source,role,options,corruption=None):
 root='/home/'+('yuzhuo' if role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113'
 files={};links={};dirs=set()
 class P(PurePosixPath):
  def resolve(self,*args,**kwargs):return P(links.get(str(self),str(self)))
  def mkdir(self,*args,**kwargs):dirs.add(str(self))
  def exists(self):return str(self) in files or str(self) in links or str(self) in dirs
  def is_file(self):return str(self.resolve()) in files
  def is_symlink(self):return str(self) in links
  def glob(self,pattern):
   if str(self)=='/proc':return []
   return [P(x) for x in files if P(x).parent==self and P(x).match(pattern)]
  def read_bytes(self):return files[str(self.resolve())]
  def read_text(self,*args,**kwargs):return self.read_bytes().decode()
  def write_text(self,text,*args,**kwargs):files[str(self)]=text.encode()
 for build in ['ran/build-dpdkrf','reference-gnb/build-reference','reference-ue-bin']:
  for name in ['nr-softmodem','nr-uesoftmodem','liboai_dpdkrfdevif.so']:
   files[root+'/'+build+'/'+name]=(build+'/'+name).encode()
  files[root+'/'+build+'/source_manifest.json']=b'{"source_head":"reference-head","files":{}}'
 files[root+'/evidence/reference-gnb-source-manifest.json']=b'{"source_head":"reference-head","files":{}}'
 for path in ['deps/lib/libdpdkrf.so','driver-source/OAI_IF/libdpdkrf.so','driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so','deps-haswell/lib/librte_eal.so.21']:
  files[root+'/'+path]=path.encode()
 files[root+'/configs/gnb-273-nea2.conf']=b'min_rxtxtime = 6;\n#tx_amp_backoff_dB =30;\n  ul_max_mcs = 28;\n'
 files['/opt/oranlab/private/nrue-ota.conf']=b'UE CONFIG'
 loader=root+'/reference-current-io/'+role+'-current-v1/loader'
 adapter=loader+'/liboai_dpdkrfdevif.so';alias=loader+'/liboai_device.so'
 files[adapter]=('SHA:'+sha[role]).encode();links[alias]=adapter
 build=root+('/reference-gnb/build-reference' if role=='gnb' else '/reference-ue-bin')
 if corruption=='hash':files[adapter]=b'wrong'
 if corruption=='symlink':links[alias]=root+'/ran/build-dpdkrf/liboai_dpdkrfdevif.so'
 if corruption=='shadow-driver':files[build+'/libdpdkrf.so']=b'wrong driver'
 if corruption=='shadow-dpdk':files[build+'/librte_eal.so.21']=b'wrong dpdk'
 def digest(value):
  if value.startswith(b'SHA:'):return types.SimpleNamespace(hexdigest=lambda:value[4:].decode())
  return hashlib.sha256(value)
 def git(args,text=False):
  result='reference-head\n' if args[-1]=='HEAD' else ''
  return result if text else result.encode()
 code=source[:source.index('\nstop=False')]
 tree=ast.parse(code)
 tree.body=[node for node in tree.body if not isinstance(node,(ast.Import,ast.ImportFrom))]
 fakeos=types.SimpleNamespace(geteuid=lambda:0,umask=lambda value:None,environ={})
 env={'Path':P,'argparse':argparse,'hashlib':types.SimpleNamespace(sha256=digest),'json':json,'os':fakeos,
      're':re,'subprocess':types.SimpleNamespace(check_output=git),'time':types.SimpleNamespace(time=lambda:1000.0),
      'shutil':types.SimpleNamespace(copyfile=lambda src,dst:files.update({str(dst):files[str(src)]})),
      '__file__':root+'/scripts/radio_session.py'}
 saved=sys.argv;sys.argv=['radio_session.py',role,'offlinecheck',*options]
 try:exec(compile(tree,'actual-launcher-preparation','exec'),env)
 finally:sys.argv=saved
 return env['manifest']

checked=[]
for role in ['gnb','ue']:
 baseline=['--driver','rebuilt','--dpdk-haswell','--tx-backoff','30','--rx-shift','2','--rx-after-sync-shift','1','--burst-tx']
 for options in [[],baseline,baseline+['--'+role+'-reference']]:
  original=simulate(before,role,options);new=simulate(after,role,options)
  assert original==new,'Existing launch behavior changed: '+str((role,options))
  checked.append({'role':role,'case':'existing-startup-exact-match','options':options})
 options=baseline+['--'+role+'-reference','--reference-current-io']
 manifest=simulate(after,role,options)
 root='/home/'+('yuzhuo' if role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113'
 build=root+('/reference-gnb/build-reference' if role=='gnb' else '/reference-ue-bin')
 driver=root+('/driver-source/OAI_IF' if role=='gnb' else '/driver-source/dpdkrf_v4/linux_drv/OAI_IF')
 assert manifest['env']['LD_LIBRARY_PATH']==':'.join([build,root+'/deps-haswell/lib',driver,root+'/deps/lib'])
 assert manifest['command'][-2:]==['--loader.oai_device.shlibpath',root+'/reference-current-io/'+role+'-current-v1/loader']
 assert manifest['radio_loader']['adapter_sha256']==sha[role]
 assert root+'/ran/build-dpdkrf' not in manifest['env']['LD_LIBRARY_PATH']
 checked.append({'role':role,'case':'overlay-success','command':manifest['command'],'env':manifest['env'],'radio_loader':manifest['radio_loader']})
 bad=[(['--reference-current-io'],None),
      (['--reference-current-io','--'+('ue' if role=='gnb' else 'gnb')+'-reference','--driver','rebuilt','--dpdk-haswell'],None),
      (['--reference-current-io','--gnb-reference','--ue-reference','--driver','rebuilt','--dpdk-haswell'],None),
      (['--reference-current-io','--'+role+'-reference','--dpdk-haswell'],None),
      (['--reference-current-io','--'+role+'-reference','--driver','rebuilt'],None)]
 bad += [(options,x) for x in ['hash','symlink','shadow-driver','shadow-dpdk']]
 for argv,corruption in bad:
  try:simulate(after,role,argv,corruption)
  except AssertionError as exc:checked.append({'role':role,'case':'rejected','corruption':corruption,'reason':str(exc),'options':argv})
  else:raise AssertionError('Invalid overlay launch accepted')
out={'status':'passed','checks':len(checked),'remote_actions':False,'radio_execution':False,'cases':checked}
(b/'reference_launcher_dry_run.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print('PASS',len(checked),'offline actual-launcher preparation cases; existing manifests exact; no real filesystem/SSH/RF actions')
