"""Authorized RF-off, header-only update; guarded full target and rollback."""
import argparse, hashlib, json, os, shutil, signal, stat, subprocess, time
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('role',choices=['gnb','ue']);p.add_argument('package');a=p.parse_args()
os.umask(0o077);os.environ['GIT_OPTIONAL_LOCKS']='0'
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113' if a.role=='gnb' else '/home/kong/fix_oran/hardware_migration_20261113')
ran=root/'ran';build=ran/'build-dpdkrf';target='nr-softmodem' if a.role=='gnb' else 'nr-uesoftmodem';exe=build/target
header=ran/'common/utils/nr/nr_harq_link_diag.h';package=Path(a.package)
patch=package/'harq-stride31-header.patch'
before='d73262ae1a1b6524bd99e4643231577643e2441a607188788bcf12f75f4f4d63'
after='0a33d3eeddd85c0aa76bb544fd0bac94795865849c48f5ea559f9d545f9e500a'
def digest(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def meta(path):
 s=path.stat();return {'sha256':digest(path),'uid':s.st_uid,'gid':s.st_gid,'mode':stat.S_IMODE(s.st_mode),'mtime_ns':s.st_mtime_ns}
def restore_meta(path,m):
 os.chown(path,m['uid'],m['gid']);os.chmod(path,m['mode'])
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   comm=(p/'comm').read_text().strip()
   if comm in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('RF active '+p.name)
   if comm in {'ninja','make','cmake','cc1','cc1plus','ld','lto1'}:
    cwd=(p/'cwd').resolve(strict=True)
    if cwd==ran or ran in cwd.parents:raise RuntimeError('Concurrent build '+p.name)
  except (FileNotFoundError,ProcessLookupError):pass
def rf_off():
 for p in Path('/proc').glob('[0-9]*'):
  try:assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'),'RF active'
  except (FileNotFoundError,ProcessLookupError):pass
def run(argv):
 c=subprocess.run(argv,cwd=ran,text=True,capture_output=True,timeout=90)
 assert c.returncode==0,(argv,c.returncode,c.stderr[-2000:]);return c.stdout
assert os.geteuid()==0;idle()
assert digest(header)==before and digest(package/'nr_harq_link_diag.h')==after
assert digest(patch)=='355aa716248f5ebebd765e15d4027db895ffff83bdda91d2bcc3ac9b2ab6c103'
run(['git','apply','--check',str(patch)])
reference=json.loads((root/'private/worker138/manifest.json').read_text())
assert reference['files'][str(exe)]==digest(exe),'Current executable is not latest tested baseline'
dependencies={path:sha for path,sha in reference['mapped_libraries'].items() if Path(path).resolve()!=exe.resolve()};assert dependencies
assert all(digest(path)==sha for path,sha in dependencies.items()),'Dependency drift before update'
cache=(build/'CMakeCache.txt').read_bytes();assert b'NRUE_RX_TO_TX_SLOTS:STRING=3' in cache
protected=['CMakeLists.txt','openair1/PHY/impl_defs_top.h','executables/nr-ue.c','radio/DPDKRF/dpdkrf_oai.c',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c','openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c',
 'openair1/SCHED_NR_UE/pucch_uci_ue_nr.c','openair1/PHY/NR_TRANSPORT/pucch_rx.c',
 'openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_uci.c']
protected={name:digest(ran/name) for name in protected}
out=root/'backups'/('harq-stride31-'+a.role+'-'+time.strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True)
(out/'outputs').mkdir();(out/'dependencies').mkdir()
inventory={str(x):meta(x) for x in sorted({exe,*[x.resolve() for x in build.glob('*.so*') if x.is_file()]})}
state={'role':a.role,'backup':str(out),'phase':'preflight','rf_started':False,'default_stride':128,'default_enabled':False,
 'header_before':meta(header),'header_after_sha256':after,'protected_sources':protected,'before_outputs':inventory,
 'mapped_dependencies_before':dependencies,'build_settings':[x for x in cache.decode().splitlines() if x.startswith(('NRUE_RX_TO_TX_SLOTS:','CMAKE_BUILD_TYPE:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:','AVX512:'))]}
def update(phase,**kw):
 state.update(phase=phase,updated_unix=time.time(),**kw);(out/'deployment.json').write_text(json.dumps(state,indent=2)+'\n')
shutil.copy2(header,out/'nr_harq_link_diag.h');shutil.copy2(patch,out/patch.name)
shutil.copy2(build/'CMakeCache.txt',out/'CMakeCache.txt');shutil.copy2(build/'build.ninja',out/'build.ninja')
for name in inventory:shutil.copy2(name,out/'outputs'/Path(name).name)
state['dependency_metadata']={name:meta(Path(name)) for name in dependencies}
for name,sha in dependencies.items():
 dest=out/'dependencies'/sha
 if not dest.exists():shutil.copy2(name,dest)
update('backup_complete')
def compile_target(label):
 idle();command=['taskset','-c','6,8' if a.role=='gnb' else '0,6','nice','-n','10','cmake','--build',str(build),'--target',target,'-j2']
 begin=time.monotonic();update(label+'_running',last_command=command)
 with (out/(label+'.log')).open('wb') as log:
  child=subprocess.Popen(command,cwd=ran,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  try:
   while child.poll() is None:
    if time.monotonic()-begin>600:raise TimeoutError('Full target exceeded 600 seconds')
    rf_off();time.sleep(1)
  except BaseException:
   os.killpg(child.pid,signal.SIGTERM)
   try:child.wait(timeout=8)
   except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
   raise
 state.setdefault('builds',{})[label]={'exit':child.returncode,'elapsed_seconds':time.monotonic()-begin,'command':command}
 update(label+'_finished');assert child.returncode==0,('Build failed',str(out/(label+'.log')))
applied=False
try:
 run(['git','apply',str(patch)]);applied=True;assert digest(header)==after
 restore_meta(header,state['header_before']);update('header_applied',header_after=meta(header))
 compile_target('stride31_default128')
 assert (build/'CMakeCache.txt').read_bytes()==cache,'CMake option changed'
 assert all(digest(ran/name)==sha for name,sha in protected.items()),'Protected source changed'
 assert all(digest(path)==sha for path,sha in dependencies.items()),'Runtime dependency changed'
 for path,m in inventory.items():
  if path!=str(exe):assert digest(path)==m['sha256'],('Output library changed',path)
  restore_meta(Path(path),m)
 symbols=run(['nm','-a',str(exe)])
 assert sum(x.split()[-1]=='nr_hq_collector' for x in symbols.splitlines() if x.split())==(2 if a.role=='gnb' else 3)
 assert 'sample_stride=%d sample_offset=0' in run(['strings',str(exe)]),'New status format absent from executable'
 state['after_outputs']={name:meta(Path(name)) for name in inventory}
 state['mapped_dependencies_after']={name:digest(name) for name in dependencies}
 state['changed_outputs']=[name for name,m in inventory.items() if state['after_outputs'][name]['sha256']!=m['sha256']]
 assert state['changed_outputs']==[str(exe)],state['changed_outputs']
 rf_off();update('complete_default128_off')
except BaseException as exc:
 update('failure',error=repr(exc))
 if applied:
  assert digest(header)==after,'Unexpected concurrent header edit; refusing overwrite'
  shutil.copy2(out/'nr_harq_link_diag.h',header);restore_meta(header,state['header_before'])
  try:compile_target('rollback_original')
  except BaseException as rollback:state['rollback_build_error']=repr(rollback)
  for name,m in inventory.items():
   shutil.copy2(out/'outputs'/Path(name).name,name);restore_meta(Path(name),m)
  assert digest(header)==before and all(digest(name)==m['sha256'] for name,m in inventory.items())
  assert all(digest(name)==sha for name,sha in dependencies.items())
  update('rolled_back_original',requires_build_review='rollback_build_error' in state)
 print(json.dumps(state));raise
print(json.dumps(state))
