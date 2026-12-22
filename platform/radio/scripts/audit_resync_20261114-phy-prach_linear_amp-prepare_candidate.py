"""Local candidate only: no production edits, no RF or installation."""
import difflib,hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
rel='openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'
baseline=ROOT/'audit_resync_20261114/timing/source/ue'/rel
raw=baseline.read_bytes();original=raw.decode().replace('\r\n','\n')
guard=json.loads((ROOT/'audit_resync_20261114/timing/deployed-manifest.json').read_text(encoding='utf-8'))['source_hashes']
assert hashlib.sha256(raw).hexdigest()==guard[rel]
anchor='  const int16_t amp = prach_pdu->prach_tx_power;\n'
replacement='''  /* Keep requested dBm distinct from the controlled digital coefficient. */
  const int16_t amp = oai_prach_select_linear_amp(prach_pdu->prach_tx_power,
                                                frame, slot, prach_pdu->ra_PreambleIndex);
'''
assert original.count(anchor)==1
changed=original.replace('#include "T.h"','#include "T.h"\n#include "common/utils/oai_prach_linear_amp.h"',1).replace(anchor,replacement)
target=HERE/'private/preview'/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(changed,encoding='utf-8',newline='\n')
header=(HERE/'oai_prach_linear_amp.h').read_text(encoding='utf-8').replace('\r\n','\n')
patch=''.join(difflib.unified_diff(original.splitlines(True),changed.splitlines(True),fromfile='a/'+rel,tofile='b/'+rel))
patch+=''.join(difflib.unified_diff([],header.splitlines(True),fromfile='/dev/null',tofile='b/common/utils/oai_prach_linear_amp.h'))
(HERE/'prach-linear-amp.patch').write_text(patch,encoding='utf-8',newline='\n')
sha=lambda b:hashlib.sha256(b).hexdigest()
report={'schema':1,'status':'local candidate; no production build/install/RF','source':rel,'baseline_sha256':sha(raw),'baseline_matches_UE_guard':True,'candidate_lf_sha256':sha(changed.encode()),'header_sha256':sha(header.encode()),'patch_sha256':sha(patch.encode()),'default':'unset/empty keeps old pduPower coefficient bit for bit; no logs. Explicit string 0 is rejected, use unset for baseline.','controlled':'DPDKRF_PRACH_LINEAR_AMP=32|64|128; cached on first actual generator call; all other strings abort. At most one INIT and sixteen CALL records.','semantic_scope':['MAC requested dBm field unchanged','No FAPI/global struct/function signature ABI change','Only PRACH multiplier changes under explicit option','Other UL channels, RF gain/att, timing, scheduler, decoding, CRC and ACK logic unchanged','Controlled positive coefficient is fixed for all PRACH retries: intentionally tests a reference waveform amplitude, does not claim calibrated PRACH power-ramping behavior'],'primary_reference':'https://github.com/OPENAIRINTERFACE/openairinterface5g/commit/568ed052348947dc5ece1d408887c50afe3c8e6a','difference_from_upstream':'Upstream separates a new explicit tx_amp argument and uses AMP; this bounded diagnostic retains the existing ABI/default and only substitutes an explicit 32/64/128 coefficient inside the generator when enabled. A production fix should make interface units explicit separately.','validation':'Header/source compile and exact-generator comparisons pending. Production source guard, full target build, dependency hashes, init/actual-call/exe gates and rollback required before RF.'}
tests_path=HERE/'scratch-test-results.json'
if tests_path.exists():
 tests=json.loads(tests_path.read_text(encoding='utf-8'))
 if tests.get('candidate_header_sha256')==report['header_sha256'] and tests.get('all_passed'):
  report['validation']={'complete_actual_header_full_source_TU_compile':tests['builds']['full_source_object']['exit']==0,'actual_ABI_DFT_generator_cases':tests['cases'],'normal_and_ASan_UBSan':True,'leak_check':False,'full_waveform_exact_comparisons':tests['full_waveform_comparisons'],'OFF':'Requested -32 and 0 match original generator in all 64 preambles, no added logs.','ON':'32/64/128 each tested with requested -34,-15,0,20; all 64 outputs match corresponding fixed-amplitude reference. One INIT and sixteen CALL records.','invalid':'0,-32,31,129,2048,32-space,space-32,64x rejected in both normal and sanitized builds.','receipt_sha256':sha(tests_path.read_bytes()),'remaining_before_RF':'Current source/exe/dependency guards, isolated main link and exact baseline reproduction, installation/rollback, actual argv/env/init/call gates; no production build or RF performed by this test.'}
(HERE/'candidate-manifest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,indent=2))
