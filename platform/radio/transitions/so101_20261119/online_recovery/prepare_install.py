"""Seal a reversible install against the currently installed sync4 candidate."""
from pathlib import Path
import ast,hashlib,json,sys
A=Path(__file__).resolve().parent;W=A.parents[1];sys.path.insert(0,str(W));from remote_ops import connect
R='/home/kong/fix_oran/hardware_migration_20261113';S='ran/openair1/PHY/NR_UE_TRANSPORT/';MAIN='ran/build-dpdkrf/nr-uesoftmodem'
b=json.loads((A/'built-manifest.json').read_bytes());sha=lambda x:hashlib.sha256(x).hexdigest()
replacements={b['active_main']:b['candidate_main_sha256'],b['source_before_sha256']:b['source_candidate_sha256'],b['header_before_sha256']:b['header_candidate_sha256']}
names=['ue_prach_linear_amp.py','ue_fo_phase_continuous.py','private_llr_runtime.py','ul_mcs_table_guard.py','ue_tx_observer.py','radio_session.py','ue_sync_iq_gain.py','verify_ue_control.py']
regs=['ue-sync-iq-gain2-registry.json','ue-sync-iq-gain4-registry.json','ue-prach-linear-amp-registry.json','ue-fo-phase-continuous-registry.json','private-llr-registry.json']
before={};after={};c=connect('ue');sf=c.open_sftp()
try:
 for rel in ['scripts/'+n for n in names]+['configs/'+n for n in regs]:
  with sf.open(R+'/'+rel,'rb') as f:before[rel]=f.read()
  assert hashlib.sha256(before[rel]).hexdigest()==b['protected'][R+'/'+rel]['sha256'],rel
finally:sf.close();c.close()
for n in regs:
 rel='configs/'+n;j=json.loads(before[rel])
 for p,h in j['files'].items():j['files'][p]=replacements.get(h,h)
 if n.startswith('ue-sync-iq-gain'):
  j.update(mode=f"sync-private-copy-headroom-x{j['gain']}-business-rx1",operation=b['operation'],build_manifest_sha256=sha((A/'built-manifest.json').read_bytes()),scope=b['change'])
 after[rel]=(json.dumps(j,indent=2)+'\n').encode()
for n in names:
 raw=before['scripts/'+n]
 for x,y in replacements.items():raw=raw.replace(x.encode(),y.encode())
 if n=='ue_sync_iq_gain.py':
  raw=raw.replace(b'Sync-private-copy integer gain only; unchanged business RX1, detection thresholds and CRC',b'Private-copy scaling and native blind acquisition; CRC verified by nr_pbch_decode')
 after['scripts/'+n]=raw
for n in ['ue_fo_phase_continuous.py','private_llr_runtime.py']:
 for dep in ['ue_prach_linear_amp.py','ue_fo_phase_continuous.py']:
  if n!=dep:after['scripts/'+n]=after['scripts/'+n].replace(sha(before['scripts/'+dep]).encode(),sha(after['scripts/'+dep]).encode())
plan={'schema':1,'operation':b['operation'],'build_manifest_sha256':sha((A/'built-manifest.json').read_bytes()),'files':{},'RF_started':False,'default_sync_gain_without_flag':'OFF'}
for rel,raw in after.items():
 if rel.startswith('scripts/'):ast.parse(raw)
 for folder,content in [('assets',raw),('before',before[rel])]:
  p=A/folder/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content)
 plan['files'][rel]={'before':sha(before[rel]),'after':sha(raw),'asset':b['operation']+'/assets/'+rel}
for rel,file,bh,ah in [(S+'nr_initial_sync.c','nr_initial_sync.c',b['source_before_sha256'],b['source_candidate_sha256']),(S+'oai_sync_private_iq.h','oai_sync_private_iq.h',b['header_before_sha256'],b['header_candidate_sha256']),(MAIN,'stage/nr-uesoftmodem',b['active_main'],b['candidate_main_sha256'])]:
 plan['files'][rel]={'before':bh,'after':ah,'asset':b['operation']+'/'+file}
(A/'install-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
print(json.dumps({'targets':len(plan['files']),'main':b['candidate_main_sha256'],'remote_changed':False}))
