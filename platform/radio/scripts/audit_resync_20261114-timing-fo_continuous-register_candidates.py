"""RF-off FO registry/PRACH-helper transaction; default inspect only.

Install candidate source/header/main first. Then this transaction updates exactly
two existing registry main hashes, creates the FO registry and switches the UE
PRACH validation helper to its sealed new-main binding. It never starts RF.
For rollback, run --rollback --execute here FIRST while the exact new main/source
remain installed. Then restore main/source/header with the separate installer.
Root must coordinate the matching local/gNB helper copy before any later launch.
"""
from pathlib import Path
import argparse,copy,hashlib,json,os,shutil,time

ROOT=Path('/home/kong/fix_oran/hardware_migration_20261113')
OP=ROOT/'private/ue-fo-continuous-20261114T110659'
ASSETS=OP/'registry-assets'
SYNC=ROOT/'configs/ue-sync-iq-gain2-registry.json'
PRACH=ROOT/'configs/ue-prach-linear-amp-registry.json'
FO=ROOT/'configs/ue-fo-phase-continuous-registry.json'
HELPER=ROOT/'scripts/ue_prach_linear_amp.py'
MAIN=ROOT/'ran/build-dpdkrf/nr-uesoftmodem'
SOURCE=ROOT/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c'
HEADER=ROOT/'ran/common/utils/oai_fo_phase_continuous.h'
RECEIPT=OP/'registry-update-manifest.json';BACKUP=OP/'before-registry-update'
OLD_MAIN='465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a'
NEW_MAIN='f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38'
OLD_SOURCE='ee968ff9a711345d3984cfbaeab82c8e0e58e5b7353813e5d7077f0753ef1a5b'
BUILD_SHA='23416c56dd0a7a77285e9d18e777240fdc5ee4fa9ad79f1823b1a41cdf4d3d3e'
OLD_HASH={
 str(SYNC):'8b8615edb7b9bb839152fd903153453de767865598e0461f3505af06a6f21e49',
 str(PRACH):'d51df6dd54204517f0d18873d805d066aaecf4afa9b8e343dd9b952232350216',
 str(HELPER):'0cad608a4e1942540a0eb1f798dca45493094e122a7dabfd24a334cfe0162e13',
}
NEW_HELPER_SHA='f33a2bef93362405404fcd96ffcf38b942a40659b0bde7d1db9ffd044f493f03'
FILES={
 str(MAIN):NEW_MAIN,
 str(ROOT/'ran/executables/nr-ue.c'):'90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461',
 str(ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'):'40d8a6e3e2b4aa5f0893c19bfd351893d9b051f6a340b1436d020898c0c01391',
 str(ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h'):'5d6e637fc1921b603f2b379a367637eaebe6cc5aabbf2e7a1bc876161908a6f6',
 str(ROOT/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'):'4d5c1f4a13292ca14bd458931bc3d42c735439554275da383e12df6ba1ee6941',
 str(ROOT/'ran/common/utils/oai_prach_linear_amp.h'):'7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18',
 str(SOURCE):'feee4e24bb0ac589d9b602cbc1a7822fef4240f05bd08fa13771b70fba4a1d29',
 str(HEADER):'e9c99b599ceb47f4f146f94cf462a6e03cdd4fced8f9ee36be282e404b5c92eb',
}
def digest(data):return hashlib.sha256(data).hexdigest()
def sha(path):return digest(Path(path).read_bytes())
def encoded(data):return (json.dumps(data,indent=2)+'\n').encode()
def plain(path):assert path.resolve()==path and not path.is_symlink(),('Unsafe path',str(path))
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   assert (p/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem'),('Radio active',p.name)
   assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),('Supervisor active',p.name)
  except (FileNotFoundError,ProcessLookupError):pass
def metadata(path):
 s=path.stat();return {'sha256':sha(path),'mode':s.st_mode&0o777,'uid':s.st_uid,'gid':s.st_gid,'atime_ns':s.st_atime_ns,'mtime_ns':s.st_mtime_ns}
def files(mode):
 for name,expected in FILES.items():
  p=Path(name)
  if mode=='old' and p==HEADER:assert not p.exists() and not p.is_symlink();continue
  if mode=='old' and p==MAIN:expected=OLD_MAIN
  if mode=='old' and p==SOURCE:expected=OLD_SOURCE
  plain(p);assert p.is_file() and sha(p)==expected,('Candidate file changed',name)
def payloads(old):
 assert set(old)==set(OLD_HASH)
 for name,data in old.items():assert digest(data)==OLD_HASH[name]
 out={}
 for p,mode in [(SYNC,'sync-private-copy-x2-business-rx1'),(PRACH,'prach-digital-reference-v1')]:
  data=json.loads(old[str(p)]);assert data['schema']==1 and data['mode']==mode and data['files'][str(MAIN)]==OLD_MAIN
  after=copy.deepcopy(data);after['files'][str(MAIN)]=NEW_MAIN
  proof=copy.deepcopy(after);proof['files'][str(MAIN)]=OLD_MAIN;assert proof==data
  out[p]=encoded(after)
 helper=ASSETS/'ue_prach_linear_amp.py';plain(helper);new=helper.read_bytes();assert digest(new)==NEW_HELPER_SHA
 assert old[str(HELPER)].count(OLD_MAIN.encode())==1
 assert new==old[str(HELPER)].replace(OLD_MAIN.encode(),NEW_MAIN.encode()),'Helper change exceeds exact main binding'
 out[HELPER]=new
 item={'schema':1,'mode':'phase-continuous-block-fo-v1','files':FILES,'operation':str(OP),
       'build_manifest_sha256':BUILD_SHA,'default_without_flag':'OFF','enabled_value':'1',
       'prach_helper_sha256':NEW_HELPER_SHA,
       'scope':'Correct cumulative phase within each FO call; original sample_offset reference, estimator, timing and gain retained. Not global inter-call continuity or generic saturation protection.'}
 out[FO]=encoded(item)
 return out
def verify_installed():
 plain(OP);assert OP.parent==ROOT/'private' and sha(OP/'manifest.json')==BUILD_SHA
 built=json.loads((OP/'manifest.json').read_bytes());assert built['candidate_main_sha256']==NEW_MAIN and built['baseline_link_sha256']==OLD_MAIN
 installed=json.loads((OP/'install-manifest.json').read_bytes());assert installed['status']=='installed_default_off_RF_off' and installed['protected_unchanged']
def inspect():
 idle();verify_installed();files('new');plain(FO)
 old={}
 for name,h in OLD_HASH.items():
  p=Path(name);plain(p);assert sha(p)==h;old[name]=p.read_bytes()
 assert not FO.exists() and not FO.is_symlink()
 assert not RECEIPT.exists() and not BACKUP.exists(),'Already attempted registration'
 data=payloads(old)
 return {'status':'RF_off_registry_plan_verified','operation':str(OP),'build_manifest_sha256':BUILD_SHA,
         'before':{**OLD_HASH,str(FO):None},'after':{str(p):digest(raw) for p,raw in data.items()},
         'RF_started':False,'binary_changes':False,
         'coordinated_root_action':'Use the same sealed new PRACH helper locally and on any other deployed control host before launching; exact old helper remains in backups for rollback.'}
def atomic(path,data,meta,restore_time=False):
 temp=path.with_name(path.name+'.fo-registry-new');assert not temp.exists() and not temp.is_symlink();identity=None
 try:
  with temp.open('xb') as out:
   st=os.fstat(out.fileno());identity=(st.st_dev,st.st_ino);out.write(data)
  os.chown(temp,meta['uid'],meta['gid']);os.chmod(temp,meta['mode']);os.replace(temp,path)
  if restore_time:os.utime(path,ns=(meta['atime_ns'],meta['mtime_ns']))
 finally:
  if temp.exists() and identity:
   st=temp.stat();assert (st.st_dev,st.st_ino)==identity;temp.unlink()
def save(state):
 temp=RECEIPT.with_suffix('.tmp');assert not temp.exists();temp.write_bytes(encoded(state));os.replace(temp,RECEIPT)
def restore(state=None,internal=False):
 idle();plain(OP)
 if state is None:state=json.loads(RECEIPT.read_bytes())
 assert state['operation']==str(OP) and state['build_manifest_sha256']==BUILD_SHA
 # A normal rollback intentionally restores bindings before the binary. The
 # resulting temporary mismatch cannot pass launch gates; all work stays RF-off.
 if not internal and state.get('status')=='registries_and_helper_rolled_back_exact' and sha(MAIN)==OLD_MAIN:
  files('old')  # Idempotent verification after the complete two-phase rollback.
 else:files('new')
 old={}
 for name,h in OLD_HASH.items():
  p=BACKUP/Path(name).name;plain(p);assert sha(p)==h;old[name]=p.read_bytes()
 assert json.loads((BACKUP/(FO.name+'.absent.json')).read_bytes())=={'path':str(FO),'existed':False}
 data=payloads(old);assert state['after']=={str(p):digest(raw) for p,raw in data.items()}
 for path,new in data.items():
  plain(path)
  if path==FO:
   if path.exists():assert sha(path)==digest(new),'Foreign FO registry'
  else:assert sha(path) in (OLD_HASH[str(path)],digest(new)),('Foreign registry/helper',str(path))
 for name,raw in old.items():atomic(Path(name),raw,state['metadata_before'][name],True)
 if FO.exists():FO.unlink()
 for name,expected in state['metadata_before'].items():
  actual=metadata(Path(name));assert all(actual[k]==expected[k] for k in ('sha256','mode','uid','gid','mtime_ns'))
 assert not FO.exists();idle()
 state.update(status='registries_and_helper_rolled_back_exact',rollback_unix=time.time(),next_action='Restore main/source/header with install_candidate_runtime_paths.py --rollback --execute before any launch');save(state);return state
def apply():
 state=inspect();old={name:Path(name).read_bytes() for name in OLD_HASH};data=payloads(old)
 state.update(status='prepared',metadata_before={name:metadata(Path(name)) for name in OLD_HASH})
 BACKUP.mkdir(mode=0o700,exist_ok=False)
 for name in old:shutil.copy2(name,BACKUP/Path(name).name)
 (BACKUP/(FO.name+'.absent.json')).write_bytes(encoded({'path':str(FO),'existed':False}));save(state)
 try:
  idle();files('new');assert all(Path(name).read_bytes()==raw for name,raw in old.items()) and not FO.exists()
  for path,raw in data.items():atomic(path,raw,state['metadata_before'][str(SYNC if path==FO else path)])
  assert {str(p):sha(p) for p in data}==state['after'];files('new');idle()
  state.update(status='registered_RF_off',registered_unix=time.time());save(state);return state
 except BaseException as exc:
  state.update(status='failed',error=repr(exc));save(state)
  try:restore(state,internal=True)
  except BaseException as error:state['rollback_error']=repr(error);save(state)
  raise
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--rollback',action='store_true');a=p.parse_args()
 if a.rollback:assert a.execute;result=restore()
 else:result=apply() if a.execute else inspect()
 print(json.dumps(result,indent=2))
