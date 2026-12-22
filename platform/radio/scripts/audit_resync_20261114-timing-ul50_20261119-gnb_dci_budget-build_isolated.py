"""RF-off exact-baseline relink and one-object DCI candidate build. No installation."""
from pathlib import Path
import hashlib,json,shlex,shutil,subprocess,time
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf';A=Path(__file__).resolve().parent
MAIN='c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43'
SOURCE=R/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'
OVERRIDES={'libL2_NR.a':(R/'private/gnb-ul-outcome-20261116T082042/stage/libL2_NR.a','9f94abc4cbd4a28fb4f9f7e490b5a128c55061240f1a36e436a29e6aa4a02afe')}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   assert (p/'comm').read_text().strip() not in ('nr-uesoftmodem','nr-softmodem'),'Radio active'
   assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),'Supervisor active'
  except (FileNotFoundError,ProcessLookupError):pass
def run(args,label):
 p=subprocess.run(list(map(str,args)),cwd=B,capture_output=True,text=True,timeout=180)
 receipt.setdefault('commands',[]).append({'label':label,'exit':p.returncode,'stdout':p.stdout[-4000:],'stderr':p.stderr[-8000:]})
 assert p.returncode==0,label+' '+p.stderr[-2000:]
 return p.stdout
idle();plan=json.loads((A/'source-plan.json').read_bytes())
assert sha(SOURCE)==plan['source_before_sha256'] and sha(B/'nr-softmodem')==MAIN
assert sha(A/'gNB_scheduler_ulsch.c')==plan['source_candidate_sha256']
for p,h in OVERRIDES.values():assert sha(p)==h
lines=subprocess.check_output(['ninja','-t','commands','nr-softmodem'],cwd=B,text=True).splitlines()
compile_lines=[x for x in lines if ' -c '+str(SOURCE) in x];assert len(compile_lines)==1
ca=shlex.split(compile_lines[0]);assert ca[:2]==['/usr/bin/ccache','/usr/bin/cc'];ca=ca[1:]
link_lines=[x for x in lines if ' -o nr-softmodem ' in x];assert len(link_lines)==1
la=shlex.split(link_lines[0]);assert la[:3]==[':','&&','/usr/bin/c++'] and la[-2:]==['&&',':'];la=la[2:-2]
assert not set(la)&{'&&',';','|','>','<'}
protected={p for p in B.rglob('*') if p.is_file() and (p.suffix in ('.a','.o','.so') or p.name in ('build.ninja','CMakeCache.txt','nr-softmodem'))}
protected|={SOURCE,*[p for p,h in OVERRIDES.values()],*[p for p in (R/'configs').glob('*registry*.json')],*[p for p in (R/'scripts').glob('*.py')]}
before={str(p):{'sha256':sha(p),'mtime_ns':p.stat().st_mtime_ns,'mode':p.stat().st_mode&0o777} for p in protected}
receipt={'operation':str(A),'status':'building','active_main':MAIN,'RF_started':False,'production_changes':False,'protected':before,**plan,'started_unix':time.time()}
S=A/'stage';S.mkdir(mode=0o700,exist_ok=False)
try:
 run(['/usr/bin/cc','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-g',A/'budget_test.c','-o',S/'test_duplicate'],'compile-unit')
 run([S/'test_duplicate'],'unit-checks')
 link=[str(OVERRIDES[x][0]) if x in OVERRIDES else x for x in la]
 link[link.index('-o')+1]=str(S/'baseline-nr-softmodem')
 run(['nice','-n','19','taskset','-c','0',*link],'baseline-link')
 receipt['baseline_link_sha256']=sha(S/'baseline-nr-softmodem');assert receipt['baseline_link_sha256']==MAIN,'Baseline relink mismatch'
 obj=S/'gNB_scheduler_ulsch.c.o';ca[1:1]=['-iquote',str(SOURCE.parent)]
 for flag,value in (('-c',A/'gNB_scheduler_ulsch.c'),('-o',obj),('-MF',S/'gNB_scheduler_ulsch.c.o.d'),('-MT',obj)):
  assert ca.count(flag)==1;ca[ca.index(flag)+1]=str(value)
 run(['nice','-n','19','taskset','-c','0',*ca],'candidate-compile')
 archive=S/'libL2_NR.a';shutil.copy2(OVERRIDES['libL2_NR.a'][0],archive)
 members=run(['ar','t',archive],'archive-before').splitlines();assert members.count('gNB_scheduler_ulsch.c.o')==1
 run(['ar','r',archive,obj],'archive-replace');run(['ranlib',archive],'archive-index')
 assert run(['ar','t',archive],'archive-after').splitlines()==members
 link=[str(archive) if x==str(OVERRIDES['libL2_NR.a'][0]) else x for x in link]
 link[link.index('-o')+1]=str(S/'nr-softmodem')
 run(['nice','-n','19','taskset','-c','0',*link],'candidate-link')
 deps=run(['ldd','-r',S/'nr-softmodem'],'candidate-dependencies');assert 'not found' not in deps and 'undefined symbol' not in deps
 receipt.update(status='isolated_built_not_installed',candidate_main_sha256=sha(S/'nr-softmodem'),candidate_archive_sha256=sha(archive),changed_archive_members=['gNB_scheduler_ulsch.c.o'])
except BaseException as e:
 receipt.update(status='failed_not_installed',error=repr(e));raise
finally:
 receipt['protected_unchanged']=all(sha(p)==v['sha256'] and Path(p).stat().st_mtime_ns==v['mtime_ns'] and Path(p).stat().st_mode&0o777==v['mode'] for p,v in before.items())
 receipt['finished_unix']=time.time();(A/'built-manifest.json').write_text(json.dumps(receipt,indent=2)+'\n');assert receipt['protected_unchanged']
print(json.dumps({k:v for k,v in receipt.items() if k not in ('commands','protected')}))
