"""Seal the nine-file XER correction transaction locally. No network actions."""
from pathlib import Path, PurePosixPath
import argparse, ast, json
import transaction as tx
HERE=Path(__file__).resolve().parent
UP=HERE.parent
R=PurePosixPath(tx.ROOT.as_posix())
def replace_once(raw, old, new):
 tx.need(raw.count(old.encode())==1,'Non-unique sealed substitution '+old)
 return raw.replace(old.encode(),new.encode())
def seal(output):
 output=Path(output);tx.need(not output.exists(),'Fresh output directory required')
 bpath=UP/'built-manifest.json';b=json.loads(bpath.read_bytes())
 tx.need(b['status']=='isolated_built_not_installed' and b['protected_unchanged'] is True and b['production_changes'] is False and b['RF_started'] is False,'Build failed')
 tx.need(b['active_main']==tx.BASE_MAIN and b['baseline_link_sha256']==tx.BASE_MAIN,'Wrong baseline')
 tx.need(b['source_before_sha256']==tx.SOURCE_OLD and b['source_candidate_sha256']==tx.SOURCE_NEW and b['changed_archive_members']==['asn1_msg.c.o'],'Wrong source delta')
 op=PurePosixPath(b['operation']);tx.need(op.parent==R/'private' and op.name.startswith('reestab-xer-'),'Operation path')
 invpath=UP/'rrc-build-readonly-inventory-complete.json';tx.need(tx.sha(invpath)==b['inventory_sha256'],'Inventory not bound to build')
 inv=json.loads(invpath.read_bytes());old={}
 # The read-only inventory used text decoding, which normalizes CRLF. Recover
 # only the exact byte representation matching the independently measured hash;
 # never refresh the expected digest to accommodate a mismatch.
 for rel,text in inv['bindings'].items():
  expected=b['protected'][str(R/rel)]['sha256']
  candidates={text.encode(),text.replace('\n','\r\n').encode()}
  matched=[raw for raw in candidates if tx.digest(raw)==expected]
  tx.need(len(matched)==1,'Cannot reconstruct exact before bytes '+rel);old[rel]=matched[0]
 tx.need(set(old)==set(tx.OLD_BINDINGS),'Exactly four registries and three current helpers required')
 for rel,raw in old.items():tx.need(tx.digest(raw)==b['protected'][str(R/rel)]['sha256'],'Before snapshot mismatch '+rel)
 main=b['candidate_main_sha256'];new={};preserved={}
 for rel in tx.OLD_BINDINGS:
  if rel.startswith('configs/'):
   item=json.loads(old[rel]);tx.need(item['schema']==1 and item['files'][str(R/tx.MAIN)]==tx.BASE_MAIN,'Registry baseline')
   for path,digest in item['files'].items():
    if path!=str(R/tx.MAIN):preserved[path]=digest
   item['files'][str(R/tx.MAIN)]=main;new[rel]=tx.encoded(item)
 pr='scripts/ue_prach_linear_amp.py';fo='scripts/ue_fo_phase_continuous.py';llr='scripts/private_llr_runtime.py'
 new[pr]=replace_once(old[pr],tx.BASE_MAIN,main)
 new[fo]=replace_once(replace_once(old[fo],tx.BASE_MAIN,main),tx.digest(old[pr]),tx.digest(new[pr]))
 new[llr]=replace_once(replace_once(replace_once(old[llr],tx.BASE_MAIN,main),tx.digest(old[pr]),tx.digest(new[pr])),tx.digest(old[fo]),tx.digest(new[fo]))
 for rel in (pr,fo,llr):ast.parse(new[rel])
 output.mkdir()
 for rel,raw in new.items():
  p=output/'assets'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
 plan={'schema':1,'mode':'receipt-sealed-reestab-xer-v1','operation':str(op),'build_receipt_sha256':tx.sha(bpath),
  'main_before':tx.BASE_MAIN,'candidate_main':main,'source_delta':{'path':tx.SOURCE,'before':tx.SOURCE_OLD,'after':tx.SOURCE_NEW,'meaning':'Correct only XER diagnostic descriptor; UPER encoder unchanged'},
  'main_files':{tx.MAIN:{'before':tx.BASE_MAIN,'after':main,'asset':str(op/'stage/nr-uesoftmodem')},tx.SOURCE:{'before':tx.SOURCE_OLD,'after':tx.SOURCE_NEW,'asset':str(op/'stage/asn1_msg.c')}},
  'bindings':{rel:{'before':tx.digest(old[rel]),'after':tx.digest(raw),'asset':str(op/'xer-delivery/assets'/rel)} for rel,raw in new.items()},
  'preserved_files':preserved,'rollback_order':['rollback-bindings','rollback-main'],'RF_started':False}
 (output/'transaction-plan.json').write_bytes(tx.encoded(plan));(output/'transaction.py').write_bytes((HERE/'transaction.py').read_bytes())
 (output/'bindings-before.json').write_bytes(tx.encoded({k:tx.digest(v) for k,v in old.items()}))
 delivery={'status':'sealed_local_not_installed','operation':str(op),'candidate_main_sha256':main,'source_sha256':tx.SOURCE_NEW,
  'plan_sha256':tx.sha(output/'transaction-plan.json'),'transaction_sha256':tx.sha(output/'transaction.py'),
  'files':{p.relative_to(output).as_posix():tx.sha(p) for p in output.rglob('*') if p.is_file()},
  'production_mutations':list(plan['main_files'])+list(plan['bindings']),
  'controller_helper_updates_required':[pr,fo,llr],
  'rollback_order':['rollback-bindings','rollback-main'],
  'rollback_command_prefix':'sudo -n python3 '+str(op/'xer-delivery/transaction.py')+' --plan '+str(op/'xer-delivery/transaction-plan.json')+' --plan-sha256 '+tx.sha(output/'transaction-plan.json')}
 (output/'delivery.json').write_bytes(tx.encoded(delivery));return delivery
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--seal',action='store_true');p.add_argument('--output',type=Path);a=p.parse_args()
 if a.seal:tx.need(a.output is not None,'Output required');print(json.dumps(seal(a.output),indent=2))
 else:print(json.dumps({'status':'plan_only_no_network','requires':'Explicit --seal, then root review before any installation','baseline':tx.BASE_MAIN}))
