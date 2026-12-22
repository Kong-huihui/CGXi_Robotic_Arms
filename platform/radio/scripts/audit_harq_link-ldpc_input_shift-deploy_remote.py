"""Bounded RF-off UE libldpc update/rollback. Parent must explicitly open maintenance window."""
import argparse,hashlib,json,os,re,shlex,shutil,signal,stat,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('action',choices=['inspect','deploy','rollback']);p.add_argument('--package',required=True);p.add_argument('--baseline-case');p.add_argument('--backup');a=p.parse_args()
os.umask(0o077);os.environ['GIT_OPTIONAL_LOCKS']='0'
root=Path('/home/kong/fix_oran/hardware_migration_20261113');ran=root/'ran';build=ran/'build-dpdkrf';exe=build/'nr-uesoftmodem';lib=(build/'libldpc.so').resolve()
name='openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_decoder.c';source=ran/name
package=Path(a.package);patch=package/'ldpc-input-shift.patch'
before='f5790b9022b0082f6a91b8ed3a941f6c0535f702ce96a3d63aa9ee13591dc11c'
after='0f87fcad5af3f6ecccd905abd1c6efe3bd4531f8f6d5dcdd512d6a7d09ff230f'
patch_sha='ce39c2c644e67bd07283dc01bafd88e4c19a74298eca26c4824620eb5bc5fd5c'
obj='openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/CMakeFiles/ldpc_segment.dir/nrLDPC_coding_segment_decoder.c.o'
def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb')as f:
  for data in iter(lambda:f.read(1048576),b''):h.update(data)
 return h.hexdigest()
def metadata(path):
 s=path.stat();return {'sha256':sha(path),'uid':s.st_uid,'gid':s.st_gid,'mode':stat.S_IMODE(s.st_mode),'mtime_ns':s.st_mtime_ns,'atime_ns':s.st_atime_ns}
def restore_meta(path,item,times=False):
 os.chown(path,item['uid'],item['gid']);os.chmod(path,item['mode'])
 if times:os.utime(path,ns=(item['atime_ns'],item['mtime_ns']))
def rf_off():
 for proc in Path('/proc').glob('[0-9]*'):
  try:
   if (proc/'comm').read_text().strip()in('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('RF active '+proc.name)
  except (FileNotFoundError,ProcessLookupError):pass
def idle():
 rf_off()
 for proc in Path('/proc').glob('[0-9]*'):
  try:
   if (proc/'comm').read_text().strip()in('ninja','make','cmake','cc1','cc1plus','ld','lto1'):
    cwd=(proc/'cwd').resolve(strict=True)
    if cwd==ran or ran in cwd.parents:raise RuntimeError('Concurrent owned-tree build '+proc.name)
  except (FileNotFoundError,ProcessLookupError):pass
def run(argv,cwd=ran):
 c=subprocess.run(argv,cwd=cwd,capture_output=True,text=True,timeout=60)
 assert c.returncode==0,(argv,c.returncode,c.stderr[-3000:]);return c.stdout
def symbols(path):
 return sorted(' '.join(line.split()[-2:])for line in run(['nm','-D','--defined-only',str(path)]).splitlines())
def plan_commands(text):
 return [shlex.split(m[1])for line in text.splitlines()if(m:=re.match(r'^\[\d+/\d+\]\s+(.*)$',line))]
def allowed_checks():
 t=build/'common/utils/T';ldpc=build/'openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_tools/ldpc';bn=ldpc/'generator_bnProc';cn=ldpc/'generator_cnProc'
 return [
  ['cd',str(t),'&&',str(t/'_check_vcd'),str(ran/'common/utils/T/T_messages.txt'),str(ran/'common/utils/T/../LOG/vcd_signal_dumper.h')],
  ['cd',str(bn),'&&','/usr/bin/cmake','-E','make_directory','bnProc128','&&','/usr/bin/cmake','-E','make_directory','bnProcPc128','&&',str(bn/'bnProc_gen_128'),'.'],
  ['cd',str(cn),'&&','/usr/bin/cmake','-E','make_directory','cnProc128','&&',str(cn/'cnProc_gen_128'),'.']]
def generated_headers():
 ldpc=build/'openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_tools/ldpc';files={}
 for rel in('generator_bnProc/bnProc128','generator_bnProc/bnProcPc128','generator_cnProc/cnProc128'):
  entries=sorted((ldpc/rel).iterdir());assert len(entries)==6 and all(x.is_file()and not x.is_symlink()and x.suffix=='.h'for x in entries)
  files.update({str(x):metadata(x)for x in entries})
 return files
def verify_no_pending_compilation(text):
 commands=plan_commands(text)
 assert commands or 'no work to do'in text,'Unrecognized Ninja dry run'
 assert all(cmd in allowed_checks()for cmd in commands),'Unrelated pending compile/link or unknown recipe'
 assert len(commands)==len(set(tuple(x)for x in commands))
 return commands
assert os.geteuid()==0;assert lib.parent==build and lib.name=='libldpc.so';idle()
assert sha(patch)==patch_sha
state={};out=None
def update(phase,**kw):
 state.update(phase=phase,updated_unix=time.time(),**kw)
 if out:(out/'deployment.json').write_text(json.dumps(state,indent=2)+'\n')
def bounded_build(label):
 idle();cmd=['taskset','-c','0,6','nice','-n','10','cmake','--build',str(build),'--target','ldpc','-j2']
 update(label+'_running',last_command=cmd);start=time.monotonic()
 with (out/(label+'.log')).open('wb')as f:
  proc=subprocess.Popen(cmd,cwd=ran,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
  try:
   while proc.poll()is None:
    if time.monotonic()-start>300:raise TimeoutError('LDPC build exceeded300 seconds')
    rf_off();time.sleep(.5)
  except BaseException:
   os.killpg(proc.pid,signal.SIGTERM)
   try:proc.wait(timeout=8)
   except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
   raise
 state.setdefault('builds',{})[label]={'exit':proc.returncode,'elapsed_seconds':time.monotonic()-start,'command':cmd};update(label+'_finished')
 assert proc.returncode==0,('LDPC build failed',str(out/(label+'.log')))
def rollback():
 idle() # Never replace source/runtime files under an unexpectedly active modem.
 assert sha(source)in(before,after),'Unexpected concurrent source edit'
 shutil.copy2(out/'source.c',source);restore_meta(source,state['source_before'])
 # Force recompilation: copying the old source mtime alone can leave patched objects newer!
 os.utime(source,None)
 try:bounded_build('rollback_original_source')
 except BaseException as exc:state['rollback_build_error']=repr(exc)
 shutil.copy2(out/'libldpc.so',lib);restore_meta(lib,state['lib_before'],times=True)
 shutil.copy2(out/'nr-uesoftmodem',exe);restore_meta(exe,state['exe_before'],times=True)
 restore_meta(source,state['source_before'],times=True)
 assert sha(source)==before and sha(lib)==state['lib_before']['sha256'] and sha(exe)==state['exe_before']['sha256']
 assert all(sha(path)==value for path,value in state['mapped_dependencies_before'].items())
 update('rolled_back_exact_baseline',requires_build_review='rollback_build_error'in state)
if a.action=='rollback':
 assert a.backup and not a.baseline_case
 out=Path(a.backup);assert out.parent==root/'backups' and re.fullmatch(r'ldpc-input-shift-\d{8}T\d{6}',out.name)
 assert out.resolve()==out
 state=json.loads((out/'deployment.json').read_text());assert state['source_file']==name
 assert state['patch_sha256']==patch_sha
 assert sha(exe)==state['exe_before']['sha256'],'Main exe changed since this maintenance; refuse rollback overwrite'
 assert sha(lib)in{state['lib_before']['sha256'],state.get('lib_after',{}).get('sha256')},'Runtime library changed since this maintenance'
 assert all(sha(ran/path)==value for path,value in state['protected_sources'].items()),'Protected source changed since this maintenance'
 rollback();print(json.dumps(state));raise SystemExit(0)
assert a.baseline_case and re.fullmatch('[A-Za-z0-9_-]+',a.baseline_case)
reference=json.loads((root/'private'/a.baseline_case/'manifest.json').read_text())
assert reference['role']=='ue' and not reference.get('ue_pipeline_variant')
assert reference['files'][str(exe)]==sha(exe),'Main exe differs from tested baseline'
dependencies={path:value for path,value in reference['mapped_libraries'].items()if Path(path).resolve()!=exe.resolve()}
assert str(lib)in dependencies and all(sha(path)==value for path,value in dependencies.items()),'Runtime dependency drift'
assert sha(source)==before,'Unexpected decoder source baseline';run(['git','apply','--check',str(patch)])
cache=(build/'CMakeCache.txt').read_bytes();assert b'NRUE_RX_TO_TX_SLOTS:STRING=3'in cache
query=run(['ninja','-C',str(build),'-t','query',obj]);assert 'libldpc.so'in query,'Decoder object not linked into expected runtime module'
exports=symbols(lib);assert any(line.endswith(' nrLDPC_coding_init')for line in exports) and any(line.endswith(' nrLDPC_coding_decoder')for line in exports)
main_symbols=run(['nm','--defined-only',str(exe)]);assert not any(line.split()[-1]in('nrLDPC_coding_init','nrLDPC_coding_decoder')for line in main_symbols.splitlines()if line.split()),'Unexpected static backend in main exe'
plan_before=run(['ninja','-C',str(build),'-n','-v','libldpc.so'])
baseline_checks=verify_no_pending_compilation(plan_before)
all_commands=[shlex.split(line)for line in run(['ninja','-C',str(build),'-t','commands','libldpc.so']).splitlines()]
compile_commands=[cmd for cmd in all_commands if '-c'in cmd and str(source)in cmd]
link_commands=[cmd for cmd in all_commands if '-shared'in cmd and 'libldpc.so'in cmd]
assert len(compile_commands)==1 and len(link_commands)==1,(len(compile_commands),len(link_commands))
protected_names=['CMakeLists.txt','openair1/PHY/impl_defs_top.h','executables/nr-ue.c','common/utils/nr/nr_harq_link_diag.h','radio/DPDKRF/dpdkrf_oai.c']
state={'phase':'preflight_verified','baseline_case':a.baseline_case,'source_file':name,'source_before':metadata(source),'lib_before':metadata(lib),'exe_before':metadata(exe),
 'patch_sha256':patch_sha,'mapped_dependencies_before':dependencies,'protected_sources':{path:sha(ran/path)for path in protected_names},
 'cache_sha256':sha(build/'CMakeCache.txt'),'decoder_object_query':query,'dry_run_before':plan_before,'module_exports_before':exports,
 'build_target':'ldpc','default_input_shift':0,'RF_started':False,'evidence':['validation-vendor_gnb.json','validation-gnb.json'],
 'allowed_always_run_checks':baseline_checks,'generated_headers_before':generated_headers(),
 'expected_compile_command':compile_commands[0],'expected_link_command':link_commands[0],
 'all_build_libraries_before':{str(path):sha(path)for path in sorted({x.resolve()for x in build.glob('*.so*')if x.is_file()})}}
if a.action=='inspect':print(json.dumps(state));raise SystemExit(0)
out=root/'backups'/('ldpc-input-shift-'+time.strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True);state['backup']=str(out)
for src,dst in ((source,'source.c'),(lib,'libldpc.so'),(exe,'nr-uesoftmodem'),(build/'CMakeCache.txt','CMakeCache.txt'),(build/'build.ninja','build.ninja'),(patch,'ldpc-input-shift.patch')):shutil.copy2(src,out/dst)
for filename in ('validation-vendor_gnb.json','validation-gnb.json','design.json'):
 if(package/filename).exists():shutil.copy2(package/filename,out/filename)
update('backup_complete');applied=False
try:
 run(['git','apply',str(patch)]);applied=True;assert sha(source)==after;restore_meta(source,state['source_before'])
 plan=run(['ninja','-C',str(build),'-n','-v','libldpc.so']);state['dry_run_after']=plan
 actions=plan_commands(plan);allowed=allowed_checks()+compile_commands+link_commands
 assert all(cmd in allowed for cmd in actions),plan
 assert actions.count(compile_commands[0])==1 and actions.count(link_commands[0])==1,plan
 assert len(actions)==len(set(tuple(x)for x in actions)),plan
 bounded_build('shift_capable_default0')
 assert sha(source)==after and (build/'CMakeCache.txt').read_bytes()==cache
 assert all(sha(ran/path)==value for path,value in state['protected_sources'].items())
 assert sha(exe)==state['exe_before']['sha256'],'Main exe unexpectedly changed'
 assert all(sha(path)==value for path,value in dependencies.items()if Path(path).resolve()!=lib),'Unrelated runtime library changed'
 assert all(sha(path)==value for path,value in state['all_build_libraries_before'].items()if Path(path)!=lib),'Alternate build library changed'
 generated_after=generated_headers()
 assert set(generated_after)==set(state['generated_headers_before']) and all(generated_after[path]['sha256']==item['sha256']for path,item in state['generated_headers_before'].items()),'Generated LDPC table contents changed'
 for path,item in state['generated_headers_before'].items():restore_meta(Path(path),item)
 assert symbols(lib)==exports,'Public module export set changed'
 assert 'LDPC_INPUT_QUANT shift=%u'in run(['strings',str(lib)]),'Required startup state gate missing'
 restore_meta(lib,state['lib_before']);restore_meta(source,state['source_before']);restore_meta(exe,state['exe_before'])
 state['source_after']=metadata(source);state['lib_after']=metadata(lib);state['exe_after']=metadata(exe)
 state['mapped_dependencies_after']={path:sha(path)for path in dependencies};assert state['lib_after']['sha256']!=state['lib_before']['sha256']
 state['dry_run_complete']=run(['ninja','-C',str(build),'-n','-v','libldpc.so']);verify_no_pending_compilation(state['dry_run_complete'])
 rf_off();update('complete_default0_no_RF')
except BaseException as exc:
 update('failure',error=repr(exc))
 if applied:
  try:rollback()
  except BaseException as rollback_error:update('rollback_requires_review',rollback_error=repr(rollback_error))
 print(json.dumps(state));raise
print(json.dumps(state))
