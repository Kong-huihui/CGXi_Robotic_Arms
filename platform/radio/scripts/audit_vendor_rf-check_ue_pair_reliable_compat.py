"""Entirely local compatibility proof for paired TX after reliable UE control."""
from pathlib import Path
import hashlib,json,difflib
base=Path(__file__).resolve().parent
root=base/'ue_pair_reliable_compat'; preview=root/'ue_tx_layout_preview'
sha=lambda b:hashlib.sha256(b).hexdigest()
old={name:(root/name).read_text(encoding='utf-8') for name in ['oai_if.c','dpdkrf_lib.c']}
new={name:(preview/name).read_text(encoding='utf-8') for name in old}
def part(s,start,end):return s[s.index(start):s.index(end,s.index(start))]
checks={}
anchors={
 'control_packet_formatter':('dpdkrf_lib.c','static struct rte_mbuf *dpdk_dataPack(','#define BURST_SIZE'),
 'control_RX_validation':('dpdkrf_lib.c','else if ((ctrlWord & FRAME_TYPE_MASK) == FRAME_TYPE_CTRL)','\n\t\t\t\t\telse'),
 'control_TX_submission':('dpdkrf_lib.c','\t\t\t\tif (txCtrlAddr != NULL)','\n\t\t\t\tif (num_tx > 0)'),
 'RX_generation_begin_end':('dpdkrf_lib.c','if (sockIdx==0)\n                            ue_rxgen_packet_begin','\n\t\t\t\t\t\tif ((rxSeqN !='),
 'RX_read_function':('oai_if.c','int32_t trx_dpdkrf_read(','int32_t trx_dpdkrf_write('),
}
for label,(name,start,end) in anchors.items():
 a=part(old[name],start,end);b=part(new[name],start,end)
 assert a==b,label
 checks[label]={'unchanged':True,'sha256':sha(a.encode())}
for label,name,start,end in [
 ('previous_ASan_writer','oai_if.c','int32_t trx_dpdkrf_write(','void trx_dpdkrf_gainRx'),
 ('previous_ASan_packet_read_clear','dpdkrf_lib.c','uint64_t txSeqN = rxSeqN + 16 ;','\n\t\t\t\t\t\tnum_tx++;')]:
 tested=(base/'ue_tx_layout_preview'/name).read_text(encoding='utf-8')
 a=part(tested,start,end);b=part(new[name],start,end)
 assert a==b,label
 checks[label]={'byte_identical_to_2743_case_ASan_UBSan_test':True,'sha256':sha(a.encode())}
for name in new:
 (root/(name+'.patch')).write_text(''.join(difflib.unified_diff(old[name].splitlines(True),new[name].splitlines(True),fromfile='reliable/'+name,tofile='reliable+paired/'+name)),encoding='utf-8')
delivery=json.loads((base/'ue_control_deployment_result.json').read_text())['result']
assert sha((root/'dpdkrf_lib.c').read_bytes())==delivery['source_sha']['driver-source/dpdkrf_v4/linux_drv/dpdkrf_lib.c']
assert sha((root/'oai_if.c').read_bytes())=='e2160ac6e02844d6f1b199158e4eaaab4804c5d4c50de9f3f1df14692f3561a5'
report={
 'status':'local compatibility passed; no remote operations or RF',
 'files':{name:{'before_sha256':sha((root/name).read_bytes()),'after_sha256':sha((preview/name).read_bytes())} for name in old},
 'checks':checks,
 'new_helper_sha256':sha((preview/'vendor_rf_ue_tx_layout.h').read_bytes()),
 'deployment_plan':[
  'Wait for reliable repeat128 to finish and both RF processes to stop. Confirm reliable baseline driver SHA5fc87ac826b1cb5ed54076ff9df55de0585887000b75ef34476138b2f7102c10 and adapter SHAe665a0096baff8a1d4160769796fd9e74978343903cb7735d47a1b68bafa17db; protect original nrUE/dfts/ldpc hashes.',
  'Verify both source before hashes. Copy patch_ue_tx_layout.py and vendor_rf_ue_tx_layout.h to U/scripts; preserve current reliable libdpdkrf.so separately before rebuilding.',
  'Run python3 U/scripts/patch_ue_tx_layout.py. It creates exact exclusive source backups and U/backup/ue-paired-tx-layout.json. Do not precreate those files. Check report after hashes.',
  'Build ONLY UE lower driver: PKG_CONFIG_PATH=U/deps-haswell/lib/pkgconfig taskset -c6,8 nice -n10 make -B -C U/driver-source/dpdkrf_v4/linux_drv/OAI_IF libdpdkrf.so. No adapter or PHY rebuild required.',
  'Verify nm exports both dpdkrf_ue_control_barrier and dpdkrf_ue_aligned_tx_enabled; runtime ldd still selects rebuilt own driver and deps-haswell. Adapter/PHY/dfts/ldpc and reliable drv_if.c/header hashes must stay unchanged.',
  'paired129 keeps all repeat128 parameters including reliable-control flag, baseline --burst-tx and D1473. Add only DPDKRF_UE_ALIGNED_TX_LAYOUT=1. Require enabled log plus startup/frequency control JSON gate before benchmarking.',
  'Rollback fast experiment via disabling aligned flag. Exact binary rollback: stop RF, patch_ue_tx_layout.py --rollback verifies no intervening changes and restores source containing reliable control; restore saved reliable lower .so or rebuild. Do not restore older pre-control files.'
 ],
 'limits':'No new live throughput evidence. Paired layout changes ring coordinates/clear coverage, not desired wire advance; it cannot recover a physically missed TX deadline. Prior2743 boundary tests remain applicable because actual changed writer and packet-read/clear code are byte-identical. No new full-driver compilation attempted during ongoing RF.'
}
(base/'ue_paired_reliable_compatibility.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
