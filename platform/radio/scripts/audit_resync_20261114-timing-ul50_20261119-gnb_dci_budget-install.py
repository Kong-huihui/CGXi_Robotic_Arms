from pathlib import Path
import argparse,hashlib,json,os,shutil,time
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');A=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def idle():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   assert (p/'comm').read_text().strip() not in ('nr-uesoftmodem','nr-softmodem'),'Radio active'
   assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (p/'cmdline').read_bytes().split(b'\0') if x),'Supervisor active'
  except (FileNotFoundError,ProcessLookupError):pass
def atomic(dst,src,meta):
 assert not dst.is_symlink() and dst.resolve()==dst
 tmp=dst.with_name(dst.name+'.dci-budget-new');assert not tmp.exists()
 with tmp.open('xb') as f:f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
 os.chmod(tmp,meta['mode']);os.chown(tmp,meta['uid'],meta['gid']);os.replace(tmp,dst)
ap=argparse.ArgumentParser();ap.add_argument('--plan-sha',required=True);ap.add_argument('--execute',action='store_true');ap.add_argument('--restore',action='store_true');args=ap.parse_args()
assert A==R/'private/gnb-dci-budget-20261119' and sha(A/'install-plan.json')==args.plan_sha
p=json.loads((A/'install-plan.json').read_bytes());assert len(p['files'])==6 and p['operation']==str(A)
assert sha(A/'built-manifest.json')==p['build_manifest_sha256'];b=json.loads((A/'built-manifest.json').read_bytes())
assert b['protected_unchanged'] and b['baseline_link_sha256']==b['active_main'] and b['changed_archive_members']==['gNB_scheduler_ulsch.c.o']
idle();backup=A/'installed-before';receipt=A/'installation.json'
for rel,row in p['files'].items():
 assert not Path(rel).is_absolute() and '..' not in Path(rel).parts and (R/rel).resolve()==R/rel
 assert A in Path(row['asset']).parents and Path(row['asset']).resolve()==Path(row['asset']) and sha(row['asset'])==row['after']
def restore(state):
 for rel,row in p['files'].items():
  if row['before'] is None:
   if (R/rel).exists():assert sha(R/rel)==row['after'];(R/rel).unlink()
  else:assert sha(backup/rel)==row['before'];atomic(R/rel,backup/rel,state['metadata'][rel])
if args.restore:
 assert args.execute;state=json.loads(receipt.read_bytes());assert state['status']=='installed_RF_OFF'
 for rel,row in p['files'].items():assert sha(R/rel)==row['after']
 restore(state);state.update(status='restored_RF_OFF',finished_unix=time.time());receipt.write_text(json.dumps(state,indent=2)+'\n')
else:
 for rel,row in p['files'].items():assert (not (R/rel).exists()) if row['before'] is None else sha(R/rel)==row['before'],'Target changed '+rel
 for path,meta in b['protected'].items():
  if path not in {str(R/rel) for rel in p['files']}:assert sha(path)==meta['sha256'],'Build input changed '+path
 if not args.execute:print(json.dumps({'status':'verified_no_changes','targets':6}));raise SystemExit
 backup.mkdir(mode=0o700,exist_ok=False);assert not receipt.exists();state={'status':'prepared','metadata':{},'plan_sha256':args.plan_sha,'RF_started':False}
 for rel,row in p['files'].items():
  if row['before'] is not None:
   src=R/rel;dst=backup/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst);assert sha(dst)==row['before'];st=src.stat()
  else:
   assert rel=='candidates/rlc-poll-highest-v2-ul-dci-budget01/state.json';(R/rel).parent.mkdir(mode=0o755,exist_ok=False);st=(R/'candidates').stat()
  state['metadata'][rel]={'mode':st.st_mode&0o777 if row['before'] is not None else 0o644,'uid':st.st_uid,'gid':st.st_gid}
 receipt.write_text(json.dumps(state,indent=2)+'\n')
 try:
  idle()
  for rel,row in p['files'].items():atomic(R/rel,Path(row['asset']),state['metadata'][rel])
  for rel,row in p['files'].items():assert sha(R/rel)==row['after']
  idle();state.update(status='installed_RF_OFF',candidate_main=b['candidate_main_sha256'],finished_unix=time.time())
 except BaseException:
  restore(state);state['status']='failed_restored_RF_OFF';raise
 finally:receipt.write_text(json.dumps(state,indent=2)+'\n')
print(json.dumps({k:v for k,v in state.items() if k!='metadata'}))
