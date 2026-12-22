"""Exact reversible install. No process start, global build, or RF request."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113');A=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   assert (p/'comm').read_text().strip() not in ('nr-uesoftmodem','nr-softmodem'),'Radio active'
   assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),'Supervisor active'
  except (FileNotFoundError,ProcessLookupError):pass
def atomic(dst,src,meta):
 assert not dst.is_symlink() and dst.resolve()==dst and src.resolve()==src
 tmp=dst.with_name(dst.name+'.sync-headroom-new');assert not tmp.exists()
 with tmp.open('xb') as f:f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
 os.chmod(tmp,meta['mode']);os.chown(tmp,meta['uid'],meta['gid']);os.replace(tmp,dst)
def current(rel,expected):
 p=R/rel
 assert not p.is_symlink() and p.resolve()==p
 assert (sha(p)==expected) if expected else not p.exists(),rel
ap=argparse.ArgumentParser();ap.add_argument('--plan-sha',required=True);ap.add_argument('--execute',action='store_true');ap.add_argument('--restore',action='store_true');args=ap.parse_args()
assert A==R/'private/so101-online-ssb-20261119-v2';assert sha(A/'install-plan.json')==args.plan_sha
plan=json.loads((A/'install-plan.json').read_bytes());assert plan['operation']==str(A) and len(plan['files'])==16
assert sha(A/'built-manifest.json')==plan['build_manifest_sha256'];build=json.loads((A/'built-manifest.json').read_bytes())
assert build['protected_unchanged'] and build['baseline_link_sha256']==build['active_main'] and build['changed_archive_members']==['nr_initial_sync.c.o']
idle();backup=A/'installed-before';receipt=A/'installation.json'
for rel,row in plan['files'].items():
 assert '..' not in Path(rel).parts and not Path(rel).is_absolute()
 asset=Path(row['asset']);assert asset.resolve()==asset and A in asset.parents and sha(asset)==row['after']
def restore(state):
 for rel,row in plan['files'].items():
  p=R/rel
  if row['before']:
   assert sha(backup/rel)==row['before'];atomic(p,backup/rel,state['metadata'][rel])
   os.utime(p,ns=(state['metadata'][rel]['atime_ns'],state['metadata'][rel]['mtime_ns']))
  elif p.exists():
   current(rel,row['after']);p.unlink()
 for rel,row in plan['files'].items():current(rel,row['before'])
if args.restore:
 assert args.execute;state=json.loads(receipt.read_bytes());assert state['status']=='installed_RF_OFF'
 for rel,row in plan['files'].items():current(rel,row['after'])
 restore(state);state.update(status='restored_RF_OFF',finished_unix=time.time());receipt.write_text(json.dumps(state,indent=2)+'\n')
else:
 for rel,row in plan['files'].items():current(rel,row['before'])
 for path,meta in build['protected'].items():assert sha(path)==meta['sha256'],'Protected input changed '+path
 if not args.execute:print(json.dumps({'status':'verified_no_changes','targets':len(plan['files'])}));raise SystemExit
 backup.mkdir(mode=0o700,exist_ok=False);assert not receipt.exists()
 state={'status':'backing_up','plan_sha256':args.plan_sha,'metadata':{},'RF_started':False}
 for rel,row in plan['files'].items():
  if row['before']:
   src=R/rel;dst=backup/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst);assert sha(dst)==row['before'];st=src.stat()
  else:st=(R/'configs/ue-sync-iq-gain2-registry.json').stat()
  state['metadata'][rel]={'mode':st.st_mode&0o777,'uid':st.st_uid,'gid':st.st_gid,'atime_ns':st.st_atime_ns,'mtime_ns':st.st_mtime_ns}
 receipt.write_text(json.dumps(state,indent=2)+'\n')
 try:
  idle()
  for rel,row in plan['files'].items():current(rel,row['before']);atomic(R/rel,Path(row['asset']),state['metadata'][rel])
  for rel,row in plan['files'].items():current(rel,row['after'])
  idle();state.update(status='installed_RF_OFF',candidate_main=build['candidate_main_sha256'],finished_unix=time.time())
 except BaseException:
  restore(state);state['status']='failed_restored_RF_OFF';raise
 finally:receipt.write_text(json.dumps(state,indent=2)+'\n')
print(json.dumps({k:v for k,v in state.items() if k!='metadata'}))
