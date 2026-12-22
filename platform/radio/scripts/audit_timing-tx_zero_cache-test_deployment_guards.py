"""Local temporary fixture tests for replacement/rollback safety, no SSH/RF."""
from pathlib import Path
import hashlib,importlib.util,json,tempfile

BASE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('deploy',BASE/'apply_zero_cache_candidate.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
tests=[]
def check(name,partial=False,unknown=False,active=False,protect_change=False):
 with tempfile.TemporaryDirectory(prefix='mbuf-deploy-guard-') as temp:
  root=Path(temp);driver=root/'driver-source';(driver/'OAI_IF').mkdir(parents=True)
  m.ROOT=root;m.DRIVER=driver;m.SOURCE=driver/'dpdkrf_lib.c';m.LIB=driver/'OAI_IF/libdpdkrf.so';m.HEADER=driver/'vendor_rf_tx_zero_cache.h'
  op=root/'backups/gnb-tx-zero-cache-test';(op/'before').mkdir(parents=True)
  old_s=b'original source\n';old_l=b'original ELF fixture\n';new_s=b'new source\n';new_l=b'new ELF fixture\n';header=b'new header\n'
  h=lambda b:hashlib.sha256(b).hexdigest()
  m.OLD_SOURCE=h(old_s);m.OLD_LIB=h(old_l)
  m.SOURCE.write_bytes(old_s);m.LIB.write_bytes(old_l)
  state={'root':str(root),'before':{str(p):m.metadata(p) for p in [m.SOURCE,m.LIB]},
         'after_source':h(new_s),'candidate_lib_sha256':h(new_l),'new_header_sha256':h(header),
         'protected_before':{'protected':'same'}}
  (op/'before/dpdkrf_lib.c').write_bytes(old_s);(op/'before/libdpdkrf.so').write_bytes(old_l)
  m.SOURCE.write_bytes(new_s if not unknown else b'unrelated concurrent modification')
  if not partial:m.LIB.write_bytes(new_l);m.HEADER.write_bytes(header)
  m.save(op/'manifest.json',state)
  def no_rf():
   if active:raise RuntimeError('active_owned_RF_fixture')
  m.no_owned_rf=no_rf;m.protected=lambda:{'protected':'changed' if protect_change else 'same'}
  before={str(p):p.read_bytes() for p in [m.SOURCE,m.LIB]}
  blocked=unknown or active or protect_change
  try:
   result=m.rollback(op)
   assert not blocked
   assert result['status']=='rolled_back' and m.SOURCE.read_bytes()==old_s and m.LIB.read_bytes()==old_l
   assert not m.HEADER.exists()
  except (AssertionError,RuntimeError):
   assert blocked
   assert {str(p):p.read_bytes() for p in [m.SOURCE,m.LIB]}==before
  tests.append({'case':name,'pass':True,'blocked_as_expected':blocked})

check('complete_apply_rollback')
check('partial_source_only_apply_rollback',partial=True)
check('unknown_source_never_overwritten',unknown=True)
check('owned_RF_blocks_rollback',active=True)
check('protected_change_blocks_rollback',protect_change=True)
result={'scope':'Local temporary fixtures only; no production/SSH/RF','cases':tests,'all_pass':True,
        'limitation':'Does not replace actual candidate ELF link/DPDK runtime test; those remain pending root maintenance.'}
(BASE/'deployment-guard-test-results.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
