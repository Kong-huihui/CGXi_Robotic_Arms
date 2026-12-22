from pathlib import Path
import json
r=Path(__file__).resolve().parents[1]
v1=json.loads((r/'audit_vendor_rf/reference_overlay_deployment_result.json').read_text(encoding='utf-8'))
proposal=json.loads((r/'audit_vendor_rf/reference_ue_v2_reliable_proposal/proposal.json').read_text(encoding='utf-8'))
report={'conclusion':'A reference-UE/current-reliable-I/O comparison is practical and meaningfully different from refue122. Only the adapter needs rebuilding; current lower driver already contains reliable control.',
 'old_comparison_limit':'refue122 manifest used old lower SHA5d2c958a... and v1 adapter1743127e..., with no verified startup/frequency state barrier. 65Mbps cannot exclude a reference PHY advantage under correctly applied hardware state.',
 'exact_local_proposal':'reference_ue_v2_reliable_proposal/source/dpdkrf_oai.c SHA2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817, byte-identical to deployed own reliable adapter source. Other three headers match v1 manifest. No source edits elsewhere.',
 'abi':'Compile the proposal with reference-ue COMMON headers using build_reference_current_io.py; never reuse own compiled adapter.so across ABI. Existing v1 device/config sizes3144/9712 and all recorded offsets must be reproduced. Added barrier is a dlsym function symbol, not a structure field.',
 'loader_evidence':proposal['reference_loader_flags'],
 'preserved_reference_files':{k:v for k,v in v1['ue_protected_original_hashes'].items() if '/reference-ue-bin/' in k},
 'reference_compile_properties':'Reference source manifest records portable Haswell/AVX512off; cached actual reference-ue impl_defs_top.h uses AMP_SHIFT11. Retain existing reference executable/LDPC/DFT hashes; do not accidentally link own PHY libraries.',
 'necessary_launcher_changes_not_done':[
  'Introduce explicit verified UE v2 loader selection with expected new adapter SHA; retain current v1 and deny reliable+v1.',
  'Allow reliable+reference only when matching UE v2 loader, rebuilt current lower and Haswell are verified. Preserve cont-fo-comp0 requirement.',
  'Allow e6 worker profile with this registered reference stack; actual worker count/affinity/SCHED_RR97 and six actors must pass existing verify_ue_control worker gate. Set identical 6,8,10,13,14,15 CLI pool.',
  'Keep uerxnormal tuning with actual reference process identity, verify recorded cwd/PID/executable and avoid variant path exception leakage.',
  'Verify /proc maps uses reference executable and reference LDPC/DFT, only v2 adapter loader, current owned reliable lower and Haswell DPDK; check expected mapped SHA.',
  'Reuse unchanged startup/frequency JSON hardware gate. Both phases must match actual LO/rate/gain/attenuation/trigger and newest request before throughput.',
  'Reference executable lacks current HARQ causal trace. For a single stack-factor comparison run an owned baseline with trace disabled too, retaining gNB/UE worker, RXshift2to1, burst TX, pipeline3, security and TCP settings.'
 ],
 'risks':[
  'Reference PHY still differs across the whole UE protocol stack; a throughput change identifies a stack-dependent effect but not a single decoder function.',
  'Reference thread names/worker policy are expected compatible from older sources but must be measured in the live gate, not assumed from CLI.',
  'A successful control barrier proves observed target hardware state, not transaction freshness, analog calibration or instantaneous RF quality.',
  'Recorded AMP11 is a known reference build modification versus native supplier history; retaining it isolates current protocol-stack comparison but is not an exact historical-native replay.',
  'No current ownUE source read or overlay build occurred during activeRF. Before eventual deployment, recheck own adapter/lower SHA against latest session and protected reference hashes.'
 ],
 'workload':'One small adapter compile/link/ABI object under existing reference build flags, not a large rebuild. Main work is explicit launcher whitelist/mapping validation and an owned/reference pair with matched diagnostic level. Current local proposal is ready; remote staging/build/deployment and launcher edits are not performed.',
 'proposal':'reference_ue_v2_reliable_proposal/proposal.json'}
(r/'audit_vendor_rf/reference_reliable_v2_assessment.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print('Saved reference_reliable_v2_assessment.json; no build/deploy/RF')
