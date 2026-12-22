from pathlib import Path
import ast,hashlib,json,sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT));import remote_ops
R='/home/yuzhuo/fix_oran/hardware_migration_20261113';MAIN='ran/build-dpdkrf/nr-softmodem';SOURCE='ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'
b=json.loads((A/'built-manifest.json').read_bytes());D=b['operation'];helpers=['gnb_ul_outcome_diag.py','ul_mcs_table_guard.py','verify_gnb_rx_burst.py']
def sha(raw):return hashlib.sha256(raw).hexdigest()
def rep(raw,a,b):assert raw.count(a.encode())==1;return raw.replace(a.encode(),b.encode())
c=remote_ops.connect('gnb');sf=c.open_sftp();before={};after={}
try:
 for name in helpers:
  rel='scripts/'+name
  with sf.open(R+'/'+rel,'rb') as f:raw=f.read()
  assert raw.replace(b'\r\n',b'\n')==(ROOT/name).read_bytes().replace(b'\r\n',b'\n')
  before[rel]=raw;after[rel]=rep(raw,b['active_main'],b['candidate_main_sha256'])
  if name=='gnb_ul_outcome_diag.py':after[rel]=rep(after[rel],b['source_before_sha256'],b['source_candidate_sha256'])
finally:sf.close();c.close()
stage='candidates/rlc-poll-highest-v2-ul-dci-budget01'
state={'phase':'complete','stage':R+'/'+stage,'rf_restart_forbidden':False,'source_sha256':'c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4','main_sha256':b['candidate_main_sha256'],'current':{R+'/'+MAIN:{'sha256':b['candidate_main_sha256']}},'derived_from_stage':'rlc-poll-highest-v2-ul-outcome01','build_receipt':D+'/built-manifest.json','build_receipt_sha256':sha((A/'built-manifest.json').read_bytes()),'changed_archive_members':['gNB_scheduler_ulsch.c.o'],'rlc_source_changed':False,'per_UE_UL_DCI_budget':{'TDD':2,'FDD':1}}
after[stage+'/state.json']=(json.dumps(state,indent=2)+'\n').encode()
plan={'schema':1,'operation':D,'build_manifest_sha256':sha((A/'built-manifest.json').read_bytes()),'files':{},'RF_started':False}
for rel,raw in after.items():
 if rel.startswith('scripts/'):ast.parse(raw)
 p=A/'assets'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
 if rel in before:
  q=A/'before'/rel;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(before[rel])
 plan['files'][rel]={'before':sha(before[rel]) if rel in before else None,'after':sha(raw),'asset':D+'/assets/'+rel}
plan['files'][SOURCE]={'before':b['source_before_sha256'],'after':b['source_candidate_sha256'],'asset':D+'/gNB_scheduler_ulsch.c'}
plan['files'][MAIN]={'before':b['active_main'],'after':b['candidate_main_sha256'],'asset':D+'/stage/nr-softmodem'}
(A/'install-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n');print(json.dumps({'targets':len(plan['files']),'new_stage':stage,'RF_started':False}))
