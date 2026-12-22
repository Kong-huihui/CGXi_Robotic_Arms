"""Guarded UE single-TU rebuild and exact main link. Default is read-only inspect.

No Ninja build, configuration, RF startup, process signalling or DSO mutation.
Only --execute installs the reviewed source and validated executable. Compiler
outputs stay in the operation directory; production object/dependency caches
are preserved. The pre-existing pending libldpc_orig.so link is NOT executed.
"""
from pathlib import Path
import argparse,base64,datetime,hashlib,json,os,re,shlex,shutil,subprocess,time

ROOT=Path('/home/kong/fix_oran/hardware_migration_20261113')
REPO=ROOT/'ran';BUILD=REPO/'build-dpdkrf'
SOURCE=REPO/'executables/nr-ue.c';EXE=BUILD/'nr-uesoftmodem'
ASSETS=Path(__file__).resolve().parent
OLD_SOURCE='30c6d15d28b1bb1a5264b652573633ef3d0492320e1049c655296253a492e8e7'
NEW_SOURCE='90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461'
OLD_EXE='5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7'
OBJECT='CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o'

def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def asset(name):
 if 'INLINE_ASSETS' in globals():return base64.b64decode(INLINE_ASSETS[name])
 return (ASSETS/name).read_bytes()
def save(path,obj):
 tmp=path.with_suffix('.json.tmp');tmp.write_text(json.dumps(obj,indent=2)+'\n');os.replace(tmp,path)
def meta(p):
 s=p.stat();return {'sha256':sha(p),'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'atime_ns':s.st_atime_ns,'mtime_ns':s.st_mtime_ns}
def capture(argv,cwd=BUILD,env=None):
 p=subprocess.run(argv,cwd=cwd,env=env,capture_output=True,text=True,timeout=45)
 if p.returncode:raise RuntimeError({'argv':argv,'exit':p.returncode,'stderr':p.stderr[-2000:]})
 return p.stdout
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   comm=(p/'comm').read_text().strip()
   if comm in ('nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem'):
    raise RuntimeError('Radio active: '+p.name)
   if comm.startswith('python'):
    args=(p/'cmdline').read_bytes().split(b'\0')
    if any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in args if a):
     raise RuntimeError('Radio supervisor active: '+p.name)
   if comm in ('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
    cwd=(p/'cwd').resolve(strict=True)
    if cwd==REPO or REPO in cwd.parents:raise RuntimeError('Concurrent owned build: '+p.name)
  except (FileNotFoundError,ProcessLookupError):pass
  except PermissionError:raise RuntimeError('Cannot inspect all process identities; use maintenance root')
def current_commands():
 commands=capture(['ninja','-t','commands','nr-uesoftmodem']).splitlines()
 compile=[];link=[]
 for command in commands:
  args=shlex.split(command)
  if '-c' in args and str(SOURCE) in args:compile.append(command)
  if '-o' in args and args[args.index('-o')+1]=='nr-uesoftmodem':link.append(command)
 assert len(compile)==len(link)==1,'Unexpected compile/link command multiplicity'
 return compile[0],link[0]
def commands_for_stage(compile,link,stage):
 ca=shlex.split(compile);la=shlex.split(link)
 assert ca[0]=='/usr/bin/cc' and all(x not in ca for x in ('&&',';','|','>','<'))
 assert ca.count('-c')==ca.count('-o')==ca.count('-MF')==ca.count('-MT')==1
 assert ca[ca.index('-c')+1]==str(SOURCE) and ca[ca.index('-o')+1]==OBJECT
 assert ca[ca.index('-MF')+1]==OBJECT+'.d' and ca[ca.index('-MT')+1]==OBJECT
 assert ca.count('-DNR_UE_CAPABILITY_SLOT_RX_TO_TX=3')==1
 assert la[:3]==[':','&&','/usr/bin/c++'] and la[-2:]==['&&',':']
 la=la[2:-2]
 assert la[0]=='/usr/bin/c++' and all(x not in la for x in ('&&',';','|','>','<'))
 assert la.count(OBJECT)==la.count('-o')==1 and la[la.index('-o')+1]=='nr-uesoftmodem'
 for flag,replacement in [('-c',stage/'nr-ue.c'),('-o',stage/'nr-ue.c.o'),('-MF',stage/'nr-ue.c.o.d'),('-MT',stage/'nr-ue.c.o')]:
  ca[ca.index(flag)+1]=str(replacement)
 la[la.index(OBJECT)]=str(stage/'nr-ue.c.o');la[la.index('-o')+1]=str(stage/'nr-uesoftmodem')
 return ca,la
def source_hashes():
 raw=capture(['git','-c','safe.directory='+str(REPO),'ls-files','-z','--cached','--others','--exclude-standard'],REPO)
 result={}
 for name in sorted(set(raw.split('\0'))-{''}):
  p=REPO/name
  if p==SOURCE:continue
  if p.is_symlink():result[name]={'symlink':os.readlink(p)}
  elif p.is_file():result[name]=sha(p)
  elif p.is_dir():result[name]={'gitlink':capture(['git','rev-parse','HEAD'],p).strip()}
  else:result[name]={'missing':True}
 return result
def protected_hashes(plan,link):
 paths={BUILD/'CMakeCache.txt',BUILD/'build.ninja',BUILD/'.ninja_log',BUILD/'.ninja_deps',BUILD/OBJECT}
 paths.update(p.resolve() for p in BUILD.glob('*.so*') if p.is_file())
 paths.update(Path(p) for p in plan['expected_current_runtime_files'] if Path(p)!=EXE)
 for arg in shlex.split(link):
  if arg.endswith(('.a','.o','.so')):
   p=Path(arg);p=p if p.is_absolute() else BUILD/p
   if p.is_file():paths.add(p)
 deps=capture(['ninja','-t','deps',OBJECT])
 for line in deps.splitlines():
  if line.startswith('    '):
   p=Path(line.strip());p=p if p.is_absolute() else BUILD/p
   if p!=SOURCE and p.is_file():paths.add(p)
 return {str(p):sha(p) for p in sorted(paths)}
def inspect():
 idle()
 plan=json.loads(asset('build-rollback-preview.json'))
 observed=json.loads(asset('ninja-readonly-plan.json'))
 assert sha(SOURCE)==OLD_SOURCE and sha(EXE)==OLD_EXE,'Baseline source/executable drift'
 assert hashlib.sha256(asset('candidate/executables/nr-ue.c')).hexdigest()==NEW_SOURCE
 for path,digest in plan['expected_current_runtime_files'].items():assert sha(path)==digest,('runtime_guard',path)
 assert sha(BUILD/'CMakeCache.txt')==observed['cache_sha256']
 assert sha(BUILD/'build.ninja')==observed['ninja_sha256']
 compile,link=current_commands()
 assert compile==observed['compile'] and link==observed['link'],'Actual build commands drifted'
 dry=capture(['ninja','-n','-v','nr-uesoftmodem'])
 assert dry==observed['baseline_ninja_dry_run'],'Pending work differs from reviewed baseline; do not execute'
 ca,la=commands_for_stage(compile,link,ROOT/'backups/ue-cell-search-PREVIEW/stage')
 return {'status':'inspected_read_only','source_before':OLD_SOURCE,'source_candidate':NEW_SOURCE,'main_before':OLD_EXE,
         'compile_command':compile,'link_command':link,'staged_compile_argv':ca,'staged_link_argv':la,
         'full_ninja_rejected':True,'pending_full_ninja':dry,'protected':protected_hashes(plan,link),
         'source_hashes':source_hashes(),'RF_started':False,'production_changes':False,
         'build_scope':'One exact existing compile and main link, with source/object/depfile/output destinations redirected to operation stage; no option changes.'}
def atomic(src,dst,m,preserve_mtime=True):
 tmp=dst.with_name(dst.name+'.resync-candidate-new');assert not tmp.exists()
 try:
  shutil.copyfile(src,tmp);os.chown(tmp,m['uid'],m['gid']);os.chmod(tmp,m['mode']);os.replace(tmp,dst)
  if preserve_mtime:os.utime(dst,ns=(m['atime_ns'],m['mtime_ns']))
 finally:
  if tmp.exists():tmp.unlink()
def assert_protected(state):
 assert source_hashes()==state['source_hashes'],'Other source changed'
 for p,h in state['protected'].items():assert sha(p)==h,('Protected input/cache/library changed',p)
def rollback(operation):
 operation=operation.resolve();assert operation.parent==ROOT/'backups' and operation.name.startswith('ue-cell-search-')
 state=json.loads((operation/'manifest.json').read_text());assert state['operation']==str(operation)
 idle();assert_protected(state)
 for dst,name in [(SOURCE,'nr-ue.c'),(EXE,'nr-uesoftmodem')]:
  m=state['before'][str(dst)];assert sha(operation/'before'/name)==m['sha256']
  allowed={m['sha256'],NEW_SOURCE if dst==SOURCE else state.get('candidate_main_sha256')}
  assert sha(dst) in allowed,('Refuse foreign current file',str(dst))
 for dst,name in [(SOURCE,'nr-ue.c'),(EXE,'nr-uesoftmodem')]:atomic(operation/'before'/name,dst,state['before'][str(dst)])
 assert sha(SOURCE)==OLD_SOURCE and sha(EXE)==OLD_EXE;assert_protected(state);idle()
 state.update(status='rolled_back_exact',rollback_unix=time.time(),RF_started=False)
 save(operation/'manifest.json',state);return state
def apply():
 assert 'INLINE_ASSETS' not in globals(),'Execution requires staged, reviewed assets on disk'
 before=inspect();idle()
 operation=ROOT/'backups'/('ue-cell-search-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
 operation.mkdir(exist_ok=False);(operation/'before').mkdir();stage=operation/'stage';stage.mkdir()
 state={**before,'status':'prepared','operation':str(operation),'before':{str(p):meta(p) for p in (SOURCE,EXE)}}
 for p in (SOURCE,EXE):shutil.copy2(p,operation/'before'/p.name)
 (stage/'nr-ue.c').write_bytes(asset('candidate/executables/nr-ue.c'))
 ca,la=commands_for_stage(before['compile_command'],before['link_command'],stage)
 state['build_commands']=[ca,la];save(operation/'manifest.json',state);mutated=False
 try:
  for label,args in [('compile',ca),('link',la)]:
   idle();assert_protected(state)
   with (operation/(label+'.log')).open('w') as log:
    r=subprocess.run(['taskset','-c','0,6','nice','-n','10','timeout','--kill-after=5','180',*args],cwd=BUILD,stdout=log,stderr=subprocess.STDOUT,timeout=195)
   state.setdefault('build_results',{})[label]={'exit':r.returncode}
   save(operation/'manifest.json',state);assert r.returncode==0,(label,'failed')
  assert_protected(state);assert sha(SOURCE)==OLD_SOURCE and sha(EXE)==OLD_EXE
  raw=(stage/'nr-uesoftmodem').read_bytes()
  assert b'SYNC REQ: cell selection keeps dl' in raw and b'Targeted synchronization requires configured DL/UL PointA' in raw
  env=dict(os.environ);env['LD_LIBRARY_PATH']=':'.join(map(str,[ROOT/'deps-haswell/lib',ROOT/'driver-source/dpdkrf_v4/linux_drv/OAI_IF',BUILD,ROOT/'deps/lib']))
  ldd=capture(['ldd','-r',str(stage/'nr-uesoftmodem')],env=env)
  assert 'not found' not in ldd and 'undefined symbol' not in ldd,ldd
  state.update(status='candidate_ready',candidate_main_sha256=sha(stage/'nr-uesoftmodem'),
               candidate_object_sha256=sha(stage/'nr-ue.c.o'),candidate_source_sha256=sha(stage/'nr-ue.c'),candidate_ldd_r=ldd)
  save(operation/'manifest.json',state);idle();assert_protected(state)
  mutated=True;state['status']='installing';save(operation/'manifest.json',state)
  # A new source mtime intentionally makes the untouched original object stale;
  # do not falsely mark the pre-candidate compilation cache current.
  atomic(stage/'nr-ue.c',SOURCE,state['before'][str(SOURCE)],preserve_mtime=False)
  atomic(stage/'nr-uesoftmodem',EXE,state['before'][str(EXE)],preserve_mtime=False)
  assert sha(SOURCE)==NEW_SOURCE and sha(EXE)==state['candidate_main_sha256'];assert_protected(state);idle()
  state.update(status='applied_rf_off',applied_unix=time.time(),production_changes=True,
               production_object_cache_preserved=True,full_ninja_executed=False,
               build_cache_note='Original object/dependency cache unchanged. A future full Ninja target still needs separate review of the pre-existing libldpc_orig link and rebuilding this changed source.',
               after={str(p):meta(p) for p in (SOURCE,EXE)})
  save(operation/'manifest.json',state);return state
 except BaseException as e:
  state.update(status='failure_after_install' if mutated else 'failure_production_unchanged',error=repr(e));save(operation/'manifest.json',state)
  if mutated:
   try:rollback(operation)
   except BaseException as re:
    state.update(status='rollback_blocked_review_required',rollback_error=repr(re));save(operation/'manifest.json',state)
  raise
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--rollback',type=Path);args=p.parse_args()
 if args.rollback:
  assert args.execute,'Rollback requires explicit --execute';result=rollback(args.rollback)
 else:result=apply() if args.execute else inspect()
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
