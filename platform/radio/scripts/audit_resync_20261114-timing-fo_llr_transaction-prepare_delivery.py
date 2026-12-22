"""Prepare a local, receipt-sealed FO+LLR transaction; no network or deployment.

Run only after the RF-off isolated build has a real receipt and the five current
FO registry/helper files have been fetched read-only. No candidate main hash is
invented. Default prints the required inputs; --seal writes a fresh local bundle.
"""
from pathlib import Path, PurePosixPath
import argparse, ast, copy, hashlib, importlib.util, json, re, sys
import transaction as tx

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
PHY=WORKSPACE/'audit_resync_20261114/phy/llr_replay'
R=PurePosixPath('/home/kong/fix_oran/hardware_migration_20261113')
PRACH_SHA='f33a2bef93362405404fcd96ffcf38b942a40659b0bde7d1db9ffd044f493f03'
FO_SHA='33a1e7b319efa41b3638649fa1c7b4df71f57f71d4176d1df99bf11a8feb454b'
RUNTIME_TEMPLATE_SHA='8c5b57bab2a78c6d8859c0b79a65ba486fa2eae26b695c3b82383ca0d23af50c'
RUNTIME_SEALER_SHA='2da6eae549ba1fcaca8f4d0ed0078db9796994d778f8b04e2e517857810db041'
MODES=('sync-private-copy-x2-business-rx1','prach-digital-reference-v1','phase-continuous-block-fo-v1')

def sha(p):return tx.digest(Path(p).read_bytes())
def need(ok,why):tx.need(ok,why)

def constants(raw):
    result={}
    for node in ast.parse(raw).body:
        if isinstance(node,ast.Assign):
            for name in node.targets:
                if isinstance(name,ast.Name) and name.id in ('EXPECTED_FILES','PRACH_HELPER_SHA256'):
                    result[name.id]=ast.literal_eval(node.value)
    return result

def validate_receipt(b):
    need(b['status']=='isolated_built_not_installed' and b['protected_unchanged'] is True,'Invalid build completion')
    need(b['production_changes'] is False and b['RF_started'] is False,'Build affected production/RF')
    need(b['active_main']==tx.FO_MAIN and b['baseline_link_sha256']==tx.FO_MAIN,'Build/install requires current FO baseline f249')
    need(re.fullmatch('[0-9a-f]{64}',b['candidate_main_sha256']) and b['candidate_main_sha256']!=tx.FO_MAIN,'No real candidate main')
    op=PurePosixPath(b['operation']);need(op.parent==R/'private' and op.name.startswith('ue-fo-llr-'),'Build operation path')
    need(b['source_before_sha256']==tx.SOURCE_OLD and b['source_candidate_sha256']==tx.SOURCE_NEW and b['header_sha256']==tx.HEADER_NEW,'Capture source mismatch')
    need(b['decoder_library_sha256']=='1d44cd37714273e53a18428654c776df945536c8ccf40e6f91f1656223a53af5','Actual decoder changed')
    need(b['full_ninja_executed'] is False and b['default_capture_enabled'] is False,'Unexpected build/default mode')
    need(b['changed_archive_members']==['nr_dlsch_decoding.c.o'] and len(b['archive_members'])==43,'Unexpected member set')
    need(all(v['before']==v['after'] for k,v in b['archive_members'].items() if k!='nr_dlsch_decoding.c.o'),'Other PHY members changed')
    preserved={'nr-ue.c.o':'5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d',
               'libnr_phy_common.a':'eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164'}
    for name,h in preserved.items():need(b['link_overrides'][str(op/'stage'/name)]==h,'Preserved link input changed')
    return op

def rebind(old,main):
    need(set(old)==set(tx.OLD_BINDINGS),'Exactly three registry and two helper snapshots required')
    prach=old['scripts/ue_prach_linear_amp.py']; fo=old['scripts/ue_fo_phase_continuous.py']
    need(tx.digest(prach)==PRACH_SHA and tx.digest(fo)==FO_SHA,'Current FO gate helper is not sealed baseline')
    pconst=constants(prach);fconst=constants(fo)
    need(pconst['EXPECTED_FILES'][tx.MAIN]==tx.FO_MAIN and fconst['EXPECTED_FILES'][tx.MAIN]==tx.FO_MAIN,'Old gate main')
    need(fconst['PRACH_HELPER_SHA256']==PRACH_SHA,'Old FO dependency')
    need(prach.count(tx.FO_MAIN.encode())==1 and fo.count(tx.FO_MAIN.encode())==1 and fo.count(PRACH_SHA.encode())==1,'Non-unique helper binding')
    newp=prach.replace(tx.FO_MAIN.encode(),main.encode());newph=tx.digest(newp)
    newf=fo.replace(tx.FO_MAIN.encode(),main.encode()).replace(PRACH_SHA.encode(),newph.encode())
    out={'scripts/ue_prach_linear_amp.py':newp,'scripts/ue_fo_phase_continuous.py':newf}
    expected=[{k:v for k,v in fconst['EXPECTED_FILES'].items() if k in
               (tx.MAIN,'ran/executables/nr-ue.c','ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c','ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h')},
              pconst['EXPECTED_FILES'],fconst['EXPECTED_FILES']]
    for rel,mode,files in zip(tx.OLD_BINDINGS[:3],MODES,expected):
        item=json.loads(old[rel]);want={str(R/k):v for k,v in files.items()}
        need(type(item['schema']) is int and item['schema']==1 and item['mode']==mode and item['files']==want,'Unexpected existing registry '+rel)
        new=copy.deepcopy(item);new['files'][str(R/tx.MAIN)]=main
        # Keep dependency metadata honest, in addition to the mandatory main edit.
        if rel==tx.OLD_BINDINGS[2]:
            need(new['prach_helper_sha256']==PRACH_SHA,'Old FO registry dependency')
            new['prach_helper_sha256']=newph
        proof=copy.deepcopy(new);proof['files'][str(R/tx.MAIN)]=tx.FO_MAIN
        if rel==tx.OLD_BINDINGS[2]:proof['prach_helper_sha256']=PRACH_SHA
        need(proof==item,'Registry change exceeded the reviewed bindings')
        out[rel]=tx.encoded(new)
    return out,{str(R/k):v for k,v in fconst['EXPECTED_FILES'].items() if k!=tx.MAIN}

def seal(build_receipt,bindings_before,output):
    receipt=Path(build_receipt);b=json.loads(receipt.read_bytes());op=validate_receipt(b)
    old={rel:(Path(bindings_before)/rel).read_bytes() for rel in tx.OLD_BINDINGS}
    new,preserved=rebind(old,b['candidate_main_sha256'])
    need(sha(PHY/'private_llr_runtime.py')==RUNTIME_TEMPLATE_SHA and sha(PHY/'seal_runtime.py')==RUNTIME_SEALER_SHA,
         'Reviewed capture template/sealer changed; review before resealing')
    output=Path(output);need(not output.exists(),'Output must be a fresh directory')
    output.mkdir(mode=0o700)
    for rel,raw in new.items():
        p=output/'assets'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    # The independently reviewed PHY sealer binds its runtime helper to these
    # exact replacement helper bytes, never to the currently deployed old gates.
    sys.path.insert(0,str(PHY))
    import seal_runtime
    proof=seal_runtime.seal(receipt,output/'assets/scripts/ue_prach_linear_amp.py',
                            output/'assets/scripts/ue_fo_phase_continuous.py',output/'capture-seal')
    for rel,name in [('scripts/private_llr_runtime.py','private_llr_runtime.py'),('configs/private-llr-registry.json','private-llr-registry.json')]:
        raw=(output/'capture-seal'/name).read_bytes();new[rel]=raw
        path=output/'assets'/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    plan={'schema':1,'mode':'receipt-sealed-fo-llr-v1','operation':str(op),'build_receipt_sha256':sha(receipt),
          'main_before':tx.FO_MAIN,'candidate_main':b['candidate_main_sha256'],'preserved_files':preserved,
          'main_files':{
              tx.MAIN:{'before':tx.FO_MAIN,'after':b['candidate_main_sha256'],'asset':str(op/'stage/nr-uesoftmodem')},
              tx.SOURCE:{'before':tx.SOURCE_OLD,'after':tx.SOURCE_NEW,'asset':str(op/'stage/nr_dlsch_decoding.c')},
              tx.HEADER:{'before':None,'after':tx.HEADER_NEW,'asset':str(op/'stage/include/common/utils/nr/nr_private_llr_capture.h')}},
          'bindings':{rel:{'before':tx.digest(old[rel]) if rel in old else None,'after':tx.digest(raw),
                           'asset':str(op/'llr-delivery/assets'/rel)} for rel,raw in new.items()},
          'capture_seal':proof,'no_build_no_RF_in_transaction':True,'rollback_order':['rollback-bindings','rollback-main']}
    (output/'transaction-plan.json').write_bytes(tx.encoded(plan));(output/'transaction.py').write_bytes((HERE/'transaction.py').read_bytes())
    delivery={'status':'sealed_local_not_installed','operation':str(op),'main':b['candidate_main_sha256'],
              'plan_sha256':sha(output/'transaction-plan.json'),'transaction_sha256':sha(output/'transaction.py'),
              'files':{str(p.relative_to(output)).replace('\\','/'):sha(p) for p in output.rglob('*') if p.is_file()},
              'coordinate_local_and_gNB_helpers_before_launch':['ue_prach_linear_amp.py','ue_fo_phase_continuous.py','private_llr_runtime.py'],
              'required_postrollback_control_helpers':'Restore old PRACH f33 and FO 33a1 on every controller; main returns f249, not original465b.'}
    (output/'delivery.json').write_bytes(tx.encoded(delivery));return delivery

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seal',action='store_true');p.add_argument('--build-receipt');p.add_argument('--bindings-before');p.add_argument('--output');a=p.parse_args()
    if a.seal:
        need(all((a.build_receipt,a.bindings_before,a.output)),'Three sealed input paths required');result=seal(a.build_receipt,a.bindings_before,a.output)
    else:result={'status':'local_plan_no_network','baseline':tx.FO_MAIN,'requires':'Real RF-off build receipt plus three current FO registry files and two sealed helper snapshots','rollback_order':['bindings/helpers','main/source/header'],'candidate_main':'not yet built; never inferred'}
    print(json.dumps(result,indent=2))
