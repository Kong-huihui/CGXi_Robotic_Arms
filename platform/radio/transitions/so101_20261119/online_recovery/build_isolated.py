"""RF-off exact-baseline relink and one-object DCI candidate build. No installation."""
from pathlib import Path
import hashlib,json,shlex,shutil,subprocess,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf';A=Path(__file__).resolve().parent
MAIN='5199439e09ed58c4097b56d35722c3c56c80fb358e8c7100605271da0fd4391d'
SOURCE=R/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'
F=R/'private/ue-fo-llr-20261116T074934/stage'
X=R/'private/reestab-xer-20261116T095107/stage'
OVERRIDES={
 'CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o':(F/'nr-ue.c.o','5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d'),
 'libPHY_NR_UE.a':(R/'private/so101-online-ssb-20261119-v2/stage/libPHY_NR_UE.a','8a9680534d00f490420fe75c8e0ea95ca44d77870f77bdd9a78c34b57c26ff99'),
 'libNR_L2_UE.a':(R/'private/invalid-ul-config-20261119/stage/libNR_L2_UE.a','89848d2f532ff149732fe75c614d632c66cf1467b7b55b021b226b75deb9e1ae'),
 'openair1/PHY/nr_phy_common/libnr_phy_common.a':(F/'libnr_phy_common.a','eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164'),
 'libnr_rrc.a':(X/'libnr_rrc.a','552ec0dd93250e71719855f9116d546844576f21be847ccc7caabea51c3c735e')}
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
assert sha(SOURCE)==plan['source_before_sha256'] and sha(B/'nr-uesoftmodem')==MAIN
assert sha(A/'nr_initial_sync.c')==plan['source_candidate_sha256']
assert sha(SOURCE.with_name('oai_sync_private_iq.h'))==plan['header_before_sha256']
assert sha(A/'oai_sync_private_iq.h')==plan['header_candidate_sha256']
for p,h in OVERRIDES.values():assert sha(p)==h
lines=subprocess.check_output(['ninja','-t','commands','nr-uesoftmodem'],cwd=B,text=True).splitlines()
compile_lines=[x for x in lines if ' -c '+str(SOURCE) in x];assert len(compile_lines)==1
ca=shlex.split(compile_lines[0]);assert ca[0]=='/usr/bin/cc'
link_lines=[x for x in lines if ' -o nr-uesoftmodem ' in x];assert len(link_lines)==1
la=shlex.split(link_lines[0]);assert la[:3]==[':','&&','/usr/bin/c++'] and la[-2:]==['&&',':'];la=la[2:-2]
assert not set(la)&{'&&',';','|','>','<'}
protected={p for p in B.rglob('*') if p.is_file() and (p.suffix in ('.a','.o','.so') or p.name in ('build.ninja','CMakeCache.txt','nr-uesoftmodem'))}
protected|={SOURCE,SOURCE.with_name('oai_sync_private_iq.h'),*[p for p,h in OVERRIDES.values()],*[p for p in (R/'configs').glob('*registry*.json')],*[p for p in (R/'scripts').glob('*.py')]}
before={str(p):{'sha256':sha(p),'mtime_ns':p.stat().st_mtime_ns,'mode':p.stat().st_mode&0o777} for p in protected}
receipt={'operation':str(A),'status':'building','active_main':MAIN,'RF_started':False,'production_changes':False,'protected':before,**plan,'started_unix':time.time()}
S=A/'stage';S.mkdir(mode=0o700,exist_ok=False)
try:
 run(['/usr/bin/cc','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-g',A/'test_scale.c','-lm','-o',S/'test_scale'],'compile-unit')
 run([S/'test_scale'],'unit-checks')
 link=[str(OVERRIDES[x][0]) if x in OVERRIDES else x for x in la]
 link[link.index('-o')+1]=str(S/'baseline-nr-uesoftmodem')
 run(['nice','-n','19','taskset','-c','0',*link],'baseline-link')
 receipt['baseline_link_sha256']=sha(S/'baseline-nr-uesoftmodem');assert receipt['baseline_link_sha256']==MAIN,'Baseline relink mismatch'
 obj=S/'nr_initial_sync.c.o';ca[1:1]=['-iquote',str(SOURCE.parent)]
 for flag,value in (('-c',A/'nr_initial_sync.c'),('-o',obj),('-MF',S/'nr_initial_sync.c.o.d'),('-MT',obj)):
  assert ca.count(flag)==1;ca[ca.index(flag)+1]=str(value)
 run(['nice','-n','19','taskset','-c','0',*ca],'candidate-compile')
 archive=S/'libPHY_NR_UE.a';shutil.copy2(OVERRIDES['libPHY_NR_UE.a'][0],archive)
 members=run(['ar','t',archive],'archive-before').splitlines();assert members.count('nr_initial_sync.c.o')==1
 run(['ar','r',archive,obj],'archive-replace');run(['ranlib',archive],'archive-index')
 assert run(['ar','t',archive],'archive-after').splitlines()==members
 link=[str(archive) if x==str(OVERRIDES['libPHY_NR_UE.a'][0]) else x for x in link]
 link[link.index('-o')+1]=str(S/'nr-uesoftmodem')
 run(['nice','-n','19','taskset','-c','0',*link],'candidate-link')
 deps=run(['ldd','-r',S/'nr-uesoftmodem'],'candidate-dependencies');assert 'not found' not in deps and 'undefined symbol' not in deps
 receipt.update(status='isolated_built_not_installed',candidate_main_sha256=sha(S/'nr-uesoftmodem'),candidate_archive_sha256=sha(archive),changed_archive_members=['nr_initial_sync.c.o'])
except BaseException as e:
 receipt.update(status='failed_not_installed',error=repr(e));raise
finally:
 receipt['protected_unchanged']=all(sha(p)==v['sha256'] and Path(p).stat().st_mtime_ns==v['mtime_ns'] and Path(p).stat().st_mode&0o777==v['mode'] for p,v in before.items())
 receipt['finished_unix']=time.time();(A/'built-manifest.json').write_text(json.dumps(receipt,indent=2)+'\n');assert receipt['protected_unchanged']
print(json.dumps({k:v for k,v in receipt.items() if k not in ('commands','protected')}))
