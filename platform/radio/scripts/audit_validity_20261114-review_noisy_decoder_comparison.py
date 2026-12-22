"""Local consistency/interpretation review; does not rerun decoder tests."""
from pathlib import Path
import hashlib,json,struct
ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
rtpath='audit_resync_20261114/phy/llr_replay/roundtrip-results.json'
rt=read(rtpath);fixtures={f['mcs']:f['result'] for f in rt['fixtures'] if f['origin']=='own'}
results=[];unique=set();hashes=set();meta=[]
for label in ('comparison','refinement'):
 path=f'audit_validity_20261114/noisy-decoder-{label}-20261116.json'
 script=f'audit_validity_20261114/run_noisy_decoder_{label}.py'
 j=read(path);assert j['exit']==0 and j['total_vectors']==len(j['vectors'])==72
 assert j['script_sha256']==sha(script) and j['protected_inputs_unchanged']
 assert j['registered_assets']==read('audit_resync_20261114/phy/llr_replay/offline-registry.json')
 assert j['affinity']==[0] and j['nice']==19
 percase=[]
 for v in j['vectors']:
  key=(v['mcs'],v['sigma'],v['seed']);assert key not in unique;unique.add(key)
  assert v['llr_sha256'] not in hashes;hashes.add(v['llr_sha256'])
  assert v['G']==235872 and v['A']==fixtures[v['mcs']]['A']
  assert v['decoders']['own']==v['decoders']['vendor']
  assert not v['outcome_diverged'] and not v['executed_packed8_differences']
  assert all(d['input_unchanged'] for d in v['decoders'].values())
  assert not v['decoders']['own']['accepted'] or v['decoders']['own']['tb_crc_ok']
  percase.append(v['decoders']['own']['accepted'])
 results.append({'input':path,'sha256':sha(path),'vectors':72,'accepted':sum(percase),'rejected':72-sum(percase),
                 'all_retained_decoder_fields_equal':True,'script_sha256':sha(script),'summary_recomputed_matches':
                 all(row[k]==sum(v['decoders'][k]['accepted'] for v in j['vectors'] if v['mcs']==row['mcs'] and v['sigma']==row['sigma']) for row in j['summary'] for k in ['own','vendor'])})
 for m,f in fixtures.items():
  G,A,C,K,Z,F=(f[k] for k in ['G','A','C','K','Z','F'])
  text=f'OAI_LLR_RV0_V1 {G} {A} 1 {C} {K} {Z} {F} 6 1 {m} 273 0 8\n'
  for r in range(C):
   E=6*(G//(6*C)+(r>=C-(G//6)%C));Rfloat=struct.unpack('f',struct.pack('f',22*Z/(min(E,66*Z)+2*Z)))[0]
   R=13 if Rfloat<.6667 else 23 if Rfloat<.8889 else 89;text+=f'{E} {R}\n'
  calculated=hashlib.sha256(text.encode()).hexdigest()
  stored=next(h for p,h in j['protected_sha256'].items() if p.endswith(f'nonzero-own-{m}.txt'))
  assert calculated==stored
  if label=='comparison':meta.append({'mcs':m,'sha256':stored,'exact_fixture_metadata_reconstructed':True,'rv':0,'Qm':6,'layers':1,'max_iterations':8,'tbslbrm':0})
report={'schema':1,'date':'2026-11-16','review_scope':'Local source and completed artifacts only; no SSH, RF, decode rerun or shared-script edit',
 'blocking_errors_found':[],
 'supported_conclusion':'Across144 distinct paired synthetic noisy RV0 vectors, the exact registered current and supplier libraries returned identical retained TB/CB results and iteration counts. This test did not reproduce a decoder implementation difference for these inputs.',
 'results':results,'unique_vectors':len(unique),'metadata_checks':meta,
 'validity_checks':['Both libraries receive the same input file and metadata; actual input hash/unchanged checks run on each invocation.',
  'Accepted results must pass TB CRC and match the original deterministic nonzero payload hash. Failed or aborted CBs are not silently counted successful.',
  'The adapter compiles separately for the two real ABI layouts and calls the actual DSO decoder via dlsym. Selected DSO and adapter hashes match registered assets.',
  'Serial pushTpool behavior intentionally removes realtime scheduling; this is not a throughput/latency benchmark.',
  'The failed attempt01 is an explicitly retained Python aggregation TypeError, not a decoder/RF failure; it is excluded from the144 complete vector count.'],
 'limits':['Noise is synthetic independent binary-input Gaussian noise before quantization, not a measured OFDM/64QAM RF SNR. Different64QAM bit reliabilities, channel estimation, CFO, interference bursts and clipping spectra are not modeled.',
  'One nonzero deterministic TB per MCS, four seeds reused across noise levels, one kappa8 scale, RV0, cleared soft buffers, and one serial worker regime do not cover arbitrary payloads, quantization, HARQ soft combining or concurrent scheduling.',
  'Reusing seeds is a paired common-random-number design;144 vectors are not144 independent random channel realizations. Four TBs per grid point cannot establish a precise BLER threshold.',
  'packed8_divergences=0 is computed only for CBs whose decoder kernel ran in both variants. Shared abort may skip later CBs. Compact results do not retain each packed digest/kernel-call count, so the equality is supported by the recorded script computation, not an independently recomputable per-CB hash table.',
  'The script stores parameter hashes and the review reconstructs them exactly; however, original scripts only bound G/A/MCS against fixtures during execution. Future variants should bind the complete expected parameter digest before calling the decoder.',
  'sign_error_fraction counts wrong nonzero signs divided by all samples; zero-valued erasures are separately reported. It is not a conventionally hard-decided BER including zeros.',
  'Native supplier DSO identity is proven for the offline test, not retrospectively for every Nov3 running process.'],
 'interpretation_to_avoid':['The RF MCS21 cliff is fixed or explained.','All old/current LDPC behavior is equivalent.','Measured RF SNR follows the synthetic sigma threshold.','Live UE scheduling, HARQ deadline or soft-combining paths are ruled out.'],
 'optional_future_recording':'For a newly justified test, retain per-CB kernel_calls and packed8 hashes, exact metadata digest and a cleared/recorded LD_PRELOAD/LD_AUDIT environment. No repeat is requested solely for these documentation refinements.',
 'source_hashes':[{'path':p,'sha256':sha(p)} for p in [rtpath,'audit_resync_20261114/phy/llr_replay/offline-registry.json','audit_resync_20261114/phy/llr_replay/decoder_adapter.c','audit_resync_20261114/phy/llr_replay/fixture_encoder.c']]}
dest=ROOT/'audit_validity_20261114/noisy-decoder-independent-review-20261116.json'
dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'path':str(dest),'sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'unique_vectors':len(unique),'blocking_errors':0}))
