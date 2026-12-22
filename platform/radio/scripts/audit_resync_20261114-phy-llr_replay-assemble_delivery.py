"""Assemble pinned offline tool provenance and check the local source patch."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
read=lambda name:json.loads((HERE/name).read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
san=read('sanitizer-results.json');roundtrip=read('roundtrip-results.json');capture=read('capture-test-results.json')
runner=read('runner-test-results.json') if (HERE/'runner-test-results.json').exists() else None
registry={'format':'oai-offline-ldpc-registry-v1','adapters':{}}
for name in ('own','vendor'):
    b=next(x for x in san['builds'] if x['name']==name and not x['sanitize'])
    flags=['avx2','pclmulqdq','gfni']
    if name=='vendor':flags+=['avx512f','avx512bw','avx512vl','avx512vbmi','avx512_vbmi2','avx512_vnni','vpclmulqdq']
    registry['adapters'][name]={'adapter_sha256':b['sha256'],'library_sha256':roundtrip['library_sha256'][name],
      'adapter_source_sha256':sha(HERE/'decoder_adapter.c'),'required_cpu_flags':flags,
      'header_inventory_sha256':sha(HERE/(name+'_snapshot/inventory.json')),
      'native_build_record_sha256':sha(HERE/(name+'_snapshot/'+('inventory.json' if name=='own' else 'buildflags.json'))),
      'ABI':'own_contiguous_E_E2' if name=='own' else 'vendor_per_segment',
      'source_head':'5d592b3fb3c46ab53d5ee45b32a034b769777886' if name=='own' else 'cac483cf60f796435ee8865799e088213746f6b8',
      'source_head_note':'Owned tree has recorded local modifications; the actual library SHA is authoritative. HEAD from long170 manifest.' if name=='own' else 'Native supplier tree head from read-only inventory.',
      'ISA_note':'Actual owned AVX2/GFNI library' if name=='own' else 'Actual supplier native AVX512 library; no ISA-normalized rebuild',
      'serial_pool':'Exact zero-worker inline-task behavior; original task_ans.c; no realtime scheduling'}
(HERE/'offline-registry.json').write_text(json.dumps(registry,indent=2)+'\n',encoding='utf-8')
relative='openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
baseline=ROOT/'audit_vendor_rf/quantization_own_ue_source'/relative
with tempfile.TemporaryDirectory(prefix='oai-capture-patch-check-') as temp:
    target=Path(temp)/relative;target.parent.mkdir(parents=True);shutil.copyfile(baseline,target)
    p=subprocess.run(['git','-C',temp,'apply','--check',str(HERE/'private-llr-capture-candidate.patch')],capture_output=True,text=True)
patchcheck={'baseline_sha256':sha(baseline),'patch_sha256':sha(HERE/'private-llr-capture-candidate.patch'),
            'exit':p.returncode,'stderr':p.stderr,'scope':'Offline cached source only; not a production apply or translation-unit compile'}
copytimes=[r['copy_duration_ns'] for x in capture['tests'] for r in x.get('finalized',{}).get('records',[])]
report={'status':'Offline decoder executable and tested; capture source remains undeployed review candidate',
 'production_operations':{'writes':0,'RF_starts':0,'own_UE_connection_after_RF_started':0},
 'scratch':san['scratch'],'adapter_registry_sha256':sha(HERE/'offline-registry.json'),
 'actual_libraries':roundtrip['library_sha256'],
 'full_roundtrip':{'passed':roundtrip['all_passed'],'runs':len(roundtrip['replays']),
   'MCS':[19,20,21],'TBS_bits':[118896,131176,143400],'G':235872,'CB_counts':[15,16,18],
   'input':'Synthetic nonzero payload, real own/vendor segmentation+encoding, ideal signed LLR +/-32',
   'checks':['Real coding-wrapper and LDPC kernel calls','Every CB CRC','Full reconstructed TB CRC',
     'Nonzero PDU acceptance','Output SHA equals original generated TB+CRC','Input LLR unchanged',
     'Own/vendor encoded bitstream equality','Whole-TB shared and per-CB independent abort replay'],
   'scope':'Three selected RV0 fresh-history configurations, not complete PHY/LDPC conformance or real RF proof'},
 'adapter_sanitizers':{'passed':san['all_passed'],'tests':len(san['tests']),
   'scope':san['scope']},
 'registered_runner':{'passed':runner['all_passed'],'tests':len(runner['tests']),
   'scope':'Actual own/vendor execution with exact executable/library SHA gate; wrong SHA and retransmission rejected'} if runner else None,
 'capture_queue':{'passed':capture['all_passed'],'tests':len(capture['tests']),
   'max_records':12,'preallocated_input_bytes':3200000,'max_disk_llr_bytes':9600000,
   'max_synthetic_copy_ns':max(copytimes),'scope':'Standalone normal/disabled/invalid/private-directory and four-producer stress; ASan/UBSan; not a realtime performance guarantee',
   'queue_drops':'Explicitly counted; stress intentionally produced queue_full>0 without blocking',
   'sampling':'First two success/failure outcomes per MCS19/20/21; deterministic biased sample'},
 'source_patch_check':patchcheck,
 'remaining':['No real RF LLR sample captured yet.',
   'Full production nr_dlsch_decoding.c translation-unit build and actual-source apply check remain required before capture deployment.',
   'Future launcher must strictly bind own executable, source, mapped decoder library, process identity and private directory provenance.',
   'Copy is after CRC decision but can delay ACK; capture trials must not be clean throughput acceptance.',
   'Both actual libraries use different SIMD ISA; compare shared intermediates before claiming source-only decoder causality.'],
 'files':{p.name:sha(p) for p in [HERE/n for n in ['decoder_adapter.c','fixture_encoder.c','nr_private_llr_capture.h','private-llr-capture-candidate.patch','metadata.py','finalize_capture.py','run_replay.py']]}}
(HERE/'tool-readiness.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'roundtrip':roundtrip['all_passed'],'sanitizers':san['all_passed'],'capture':capture['all_passed'],'patch_check':p.returncode,'copy_max_ns':max(copytimes)}))
