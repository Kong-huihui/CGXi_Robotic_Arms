"""Read current bindings and seal candidate assets. RF-off; no production mutation."""
from pathlib import Path
import ast,hashlib,json,sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT));import remote_ops
R='/home/kong/fix_oran/hardware_migration_20261113';MAIN='ran/build-dpdkrf/nr-uesoftmodem';SOURCE='ran/openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c'
b=json.loads((A/'built-manifest.json').read_bytes());oldmain=b['active_main'];newmain=b['candidate_main_sha256']
def sha(raw):return hashlib.sha256(raw).hexdigest()
def rep(raw,a,b):
 assert raw.count(a.encode())==1,a;return raw.replace(a.encode(),b.encode())
helpers=['ue_prach_linear_amp.py','ue_fo_phase_continuous.py','private_llr_runtime.py','ul_mcs_table_guard.py','ue_tx_observer.py']
regs=['ue-sync-iq-gain2-registry.json','ue-prach-linear-amp-registry.json','ue-fo-phase-continuous-registry.json','private-llr-registry.json']
c=remote_ops.connect('ue');sf=c.open_sftp();before={}
try:
 for rel in ['scripts/'+x for x in helpers]+['configs/'+x for x in regs]:
  with sf.open(R+'/'+rel,'rb') as f:before[rel]=f.read()
  if rel.startswith('scripts/'):assert (ROOT/Path(rel).name).read_bytes().replace(b'\r\n',b'\n')==before[rel].replace(b'\r\n',b'\n'),'Local remote helper mismatch '+rel
finally:sf.close();c.close()
after={}
for name in regs:
 rel='configs/'+name;j=json.loads(before[rel]);assert j['files'][R+'/'+MAIN]==oldmain
 j['files'][R+'/'+MAIN]=newmain;after[rel]=(json.dumps(j,indent=2)+'\n').encode()
for name in helpers:
 rel='scripts/'+name;after[rel]=rep(before[rel],oldmain,newmain)
pr='scripts/ue_prach_linear_amp.py';fo='scripts/ue_fo_phase_continuous.py';ll='scripts/private_llr_runtime.py'
after[fo]=rep(after[fo],sha(before[pr]),sha(after[pr]))
after[ll]=rep(rep(after[ll],sha(before[pr]),sha(after[pr])),sha(before[fo]),sha(after[fo]))
plan={'schema':1,'operation':b['operation'],'build_manifest_sha256':sha((A/'built-manifest.json').read_bytes()),'files':{},'RF_started':False,'default_capture_changed':False}
for rel,raw in after.items():
 if rel.startswith('scripts/'):ast.parse(raw)
 p=A/'assets'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
 q=A/'before'/rel;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(before[rel])
 plan['files'][rel]={'before':sha(before[rel]),'after':sha(raw),'asset':b['operation']+'/assets/'+rel}
plan['files'][SOURCE]={'before':b['source_before_sha256'],'after':b['source_candidate_sha256'],'asset':b['operation']+'/nr_ue_scheduler.c'}
plan['files'][MAIN]={'before':oldmain,'after':newmain,'asset':b['operation']+'/stage/nr-uesoftmodem'}
(A/'install-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
print(json.dumps({'prepared':True,'targets':len(plan['files']),'candidate_main':newmain,'production_mutations':False}))
