"""Owned gNB RF-off TX-zero-cache candidate build/apply/rollback. Default is read-only inspect.

Upload this folder's prototype, header and current_source/manifest.json beside
this script only during the root agent's maintenance window. This script never
starts RF or changes scheduling, NIC settings, or another user's process.
"""
from pathlib import Path
import argparse,datetime,hashlib,json,os,shutil,subprocess,time

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
DRIVER=ROOT/'driver-source'
LIB=DRIVER/'OAI_IF/libdpdkrf.so'
SOURCE=DRIVER/'dpdkrf_lib.c'
HEADER=DRIVER/'vendor_rf_tx_zero_cache.h'
ASSETS=Path(__file__).resolve().parent
OLD_SOURCE='d862b3ae6cf8da953bee7a8b6a80d563bae4a167778e87595935a35355be54f2'
OLD_LIB='997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'
NEW_SOURCE='54e29621ba291cae7647779b89a3934c7fb8fb018654c393511c9e8a8057df41'

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(path,data):
 temp=path.with_suffix(path.suffix+'.tmp')
 temp.write_text(json.dumps(data,indent=2)+'\n')
 os.replace(temp,path)
def metadata(p):
 st=Path(p).stat()
 return {'sha256':sha(p),'mode':st.st_mode&0o777,'uid':st.st_uid,'gid':st.st_gid,
         'atime_ns':st.st_atime_ns,'mtime_ns':st.st_mtime_ns}
def no_owned_rf():
 found=[]
 for proc in Path('/proc').glob('[0-9]*'):
  try:
   exe=Path(os.readlink(proc/'exe'))
   if exe.name in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem') and str(exe).startswith(str(ROOT)+'/'):
    found.append({'pid':proc.name,'exe':str(exe)})
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
 if found:raise RuntimeError({'owned_RF_active':found})
def command(argv,env=None):
 r=subprocess.run(argv,capture_output=True,text=True,env=env,timeout=30)
 if r.returncode:raise RuntimeError({'argv':argv,'exit':r.returncode,'stderr':r.stderr})
 return r.stdout
def current_sources():
 expected=json.loads((ASSETS/'current_source/manifest.json').read_text())
 assert expected['root']==str(DRIVER)
 for rel,data in expected['files'].items():
  assert sha(DRIVER/rel)==data['sha256'],('source_guard',rel)
 return expected['files']
def build_env():
 env=os.environ.copy();env['PKG_CONFIG_PATH']=str(ROOT/'deps-haswell/lib/pkgconfig')
 assert command(['pkg-config','--modversion','libdpdk'],env).strip()=='20.11.10'
 return env
def symbols(path):
 return sorted(' '.join(line.split()[:2]) for line in command(['nm','-D','--defined-only','--format=posix',str(path)]).splitlines())
def protected():
 paths=[ROOT/'ran/build-dpdkrf/nr-softmodem',ROOT/'ran/build-dpdkrf/liboai_dpdkrfdevif.so',
        DRIVER/'drv_if.c',DRIVER/'OAI_IF/oai_if.c',DRIVER/'OAI_IF/Makefile']
 return {str(p):sha(p) for p in paths}
def atomic_install(src,dst,meta):
 temp=dst.with_name(dst.name+'.tx-zero-cache-new')
 assert not temp.exists(),str(temp)
 try:
  shutil.copyfile(src,temp)
  os.chmod(temp,meta['mode'])
  st=temp.stat()
  if (st.st_uid,st.st_gid)!=(meta['uid'],meta['gid']):os.chown(temp,meta['uid'],meta['gid'])
  os.replace(temp,dst)
  os.utime(dst,ns=(meta['atime_ns'],meta['mtime_ns']))
 finally:
  if temp.exists():temp.unlink()

def rollback(operation):
 operation=operation.resolve()
 assert operation.is_relative_to(ROOT/'backups') and operation.name.startswith('gnb-tx-zero-cache-')
 state=json.loads((operation/'manifest.json').read_text())
 assert state['root']==str(ROOT)
 no_owned_rf()
 assert protected()==state['protected_before'],'Protected input changed; stop instead of overwriting concurrent work'
 targets={SOURCE:operation/'before/dpdkrf_lib.c',LIB:operation/'before/libdpdkrf.so'}
 for dst,backup in targets.items():
  old=state['before'][str(dst)]
  assert sha(backup)==old['sha256'],('backup_corrupt',str(backup))
  allowed={old['sha256'],state['after_source'] if dst==SOURCE else state.get('candidate_lib_sha256')}
  assert sha(dst) in allowed,('refuse_unknown_current',str(dst))
 if HEADER.exists():assert sha(HEADER)==state['new_header_sha256'],'Refuse unknown added header'
 for dst,backup in targets.items():atomic_install(backup,dst,state['before'][str(dst)])
 if HEADER.exists():HEADER.unlink() # Only the exact added file, proven above.
 assert sha(SOURCE)==OLD_SOURCE and sha(LIB)==OLD_LIB and not HEADER.exists()
 state.update(status='rolled_back',rollback_unix=time.time(),RF_started=False)
 save(operation/'manifest.json',state)
 return state

def inspect():
 assert ROOT.is_dir() and DRIVER.is_dir()
 sources=current_sources()
 assert sha(SOURCE)==OLD_SOURCE and sha(LIB)==OLD_LIB
 assert not HEADER.exists(),'New header already exists; inspect/rollback prior operation first'
 assert sha(ASSETS/'prototype-dpdkrf_lib.c')==NEW_SOURCE
 assert sha(ASSETS/'vendor_rf_tx_zero_cache.h')=='52ba2ec8eb62b9e8790ac8adf22fb3de05501b6dd615de6bcb10469578ba0522'
 env=build_env()
 return {'status':'inspected_read_only','root':str(ROOT),'RF_started':False,
         'source_count':len(sources),'source':sha(SOURCE),'binary':sha(LIB),
         'candidate_source':NEW_SOURCE,'candidate_header':sha(ASSETS/'vendor_rf_tx_zero_cache.h'),
         'runtime_flag':'DPDKRF_GNB_TX_ZERO_CACHE=1','default':'off','protected':protected(),
         'maintenance_required_for_execute':True}

def apply():
 plan=inspect();no_owned_rf()
 tag=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S')
 operation=ROOT/'backups'/('gnb-tx-zero-cache-'+tag)
 operation.mkdir(parents=True,exist_ok=False)
 before=operation/'before';before.mkdir()
 stage=operation/'stage/driver-source';stage.mkdir(parents=True)
 state={'root':str(ROOT),'operation':str(operation),'status':'prepared','RF_started':False,
        'default_flag':'off','before':{str(p):metadata(p) for p in (SOURCE,LIB)},
        'after_source':NEW_SOURCE,'new_header_sha256':plan['candidate_header'],
        'protected_before':plan['protected'],'original_exports':symbols(LIB)}
 shutil.copy2(SOURCE,before/'dpdkrf_lib.c');shutil.copy2(LIB,before/'libdpdkrf.so')
 save(operation/'manifest.json',state)
 mutated=False
 try:
  for rel in current_sources():
   target=stage/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(DRIVER/rel,target)
  shutil.copyfile(ASSETS/'prototype-dpdkrf_lib.c',stage/'dpdkrf_lib.c')
  shutil.copyfile(ASSETS/'vendor_rf_tx_zero_cache.h',stage/HEADER.name)
  no_owned_rf()
  env=build_env();log=operation/'build.log'
  argv=['taskset','-c','0','nice','-n','19','make','-B','-C',str(stage/'OAI_IF'),'libdpdkrf.so']
  with log.open('w') as f:
   r=subprocess.run(argv,stdout=f,stderr=subprocess.STDOUT,env=env,timeout=120)
  state['build']={'argv':argv,'exit':r.returncode,'log':str(log)}
  if r.returncode:raise RuntimeError('Candidate build failed; production unchanged')
  candidate=stage/'OAI_IF/libdpdkrf.so'
  assert symbols(candidate)==state['original_exports'],'Export set/type changed'
  syms=command(['nm','-D','-n',str(candidate)])
  for name in ['lastFrameIdxRx','lastFrameIdxTx','lastSeqRx']:
   lines=[line.split() for line in syms.splitlines() if line.split() and line.split()[-1]==name]
   assert len(lines)==1 and int(lines[0][0],16)%64==0,('counter_alignment',name)
  runtime=env.copy();runtime['LD_LIBRARY_PATH']=':'.join(map(str,[ROOT/'deps-haswell/lib',stage/'OAI_IF',ROOT/'deps/lib']))
  ldd=command(['ldd','-r',str(candidate)],runtime)
  assert 'not found' not in ldd and 'undefined symbol' not in ldd,ldd
  state.update(status='candidate_ready',candidate_lib_sha256=sha(candidate),candidate_ldd_r=ldd,
               candidate_exports=symbols(candidate),protected_after_build=protected())
  assert state['protected_after_build']==state['protected_before']
  assert sha(LIB)==OLD_LIB and sha(SOURCE)==OLD_SOURCE and not HEADER.exists()
  save(operation/'manifest.json',state)
  no_owned_rf();current_sources()
  state['status']='applying';save(operation/'manifest.json',state)
  mutated=True
  atomic_install(stage/'dpdkrf_lib.c',SOURCE,state['before'][str(SOURCE)])
  hmeta=dict(state['before'][str(SOURCE)])
  atomic_install(stage/HEADER.name,HEADER,hmeta)
  atomic_install(candidate,LIB,state['before'][str(LIB)])
  assert sha(SOURCE)==NEW_SOURCE and sha(LIB)==state['candidate_lib_sha256']
  assert sha(HEADER)==state['new_header_sha256'] and protected()==state['protected_before']
  no_owned_rf()
  state.update(status='applied_default_off',after={str(p):metadata(p) for p in (SOURCE,HEADER,LIB)},
               applied_unix=time.time(),same_binary_off_control_required=True)
  save(operation/'manifest.json',state)
  return state
 except BaseException as e:
  state.update(status='failure_after_mutation' if mutated else 'failure_production_unchanged',error=repr(e))
  save(operation/'manifest.json',state)
  if mutated:
   try:state=rollback(operation)
   except BaseException as re:
    state.update(status='rollback_blocked_review_required',rollback_error=repr(re));save(operation/'manifest.json',state)
  raise

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--execute',action='store_true')
 p.add_argument('--rollback',type=Path)
 args=p.parse_args()
 if args.rollback:
  if not args.execute:raise SystemExit('Rollback changes files: specify --execute after root review')
  result=rollback(args.rollback)
 else:result=apply() if args.execute else inspect()
 print(json.dumps(result,indent=2))
