"""Seal local capture helper/registry against reviewed isolated build and gates.

No installation. Supply the already re-registered candidate PRACH and FO helper
previews, whose exact main bindings must agree. Existing identity gate updates
are deliberately not guessed by this helper.
"""
from pathlib import Path,PurePosixPath
import argparse,ast,hashlib,json,re
from build_fo_llr_isolated import FO_MAIN,CANDIDATE_SHA,HEADER_SHA,LDPC_SHA,MEMBER

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def seal(receipt,prach,fo,out):
    state=json.loads(Path(receipt).read_text());main=state['candidate_main_sha256']
    assert state['status']=='isolated_built_not_installed' and state['protected_unchanged'] is True and state['production_changes'] is False
    assert state['baseline_link_sha256']==FO_MAIN and state['changed_archive_members']==[MEMBER]
    assert state['source_candidate_sha256']==CANDIDATE_SHA and state['header_sha256']==HEADER_SHA and state['decoder_library_sha256']==LDPC_SHA
    assert re.fullmatch('[0-9a-f]{64}',main)
    def binding(path):
        tree=ast.parse(Path(path).read_text());value=None
        for n in tree.body:
            if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='EXPECTED_FILES' for t in n.targets):value=ast.literal_eval(n.value)
        assert value and value['ran/build-dpdkrf/nr-uesoftmodem']==main,'Gate binds another main'
        return value
    pfiles=binding(prach);ffiles=binding(fo)
    assert all(ffiles[k]==v for k,v in pfiles.items()),'PRACH/FO registered sources disagree'
    out=Path(out);out.mkdir(mode=0o700,parents=False,exist_ok=False)
    here=Path(__file__).resolve().parent
    source=(here/'private_llr_runtime.py').read_text()
    for old,new in [('__SEALED_COMBINED_MAIN_SHA256__',main),('__SEALED_PRACH_HELPER_SHA256__',sha(prach)),('__SEALED_FO_HELPER_SHA256__',sha(fo))]:
        assert source.count(old)==1;source=source.replace(old,new)
    ast.parse(source);(out/'private_llr_runtime.py').write_bytes(source.encode())
    namespace={'__name__':'sealed_template'};exec(compile(source,'sealed_template','exec'),namespace)
    registry={'schema':1,'mode':namespace['MODE'],'files':namespace['expected_files'](PurePosixPath('/home/kong/fix_oran/hardware_migration_20261113'))}
    (out/'private-llr-registry.json').write_text(json.dumps(registry,indent=2)+'\n')
    proof={'candidate_main_sha256':main,'build_receipt_sha256':sha(receipt),'helper_sha256':sha(out/'private_llr_runtime.py'),
      'registry_sha256':sha(out/'private-llr-registry.json'),'prach_helper_sha256':sha(prach),'fo_helper_sha256':sha(fo),
      'installed':False,'RF':False,'must_register_all_prior_main_gates':True}
    (out/'seal.json').write_text(json.dumps(proof,indent=2)+'\n');return proof

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build-receipt',required=True);p.add_argument('--prach-helper',required=True)
    p.add_argument('--fo-helper',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(seal(a.build_receipt,a.prach_helper,a.fo_helper,a.output),indent=2))
