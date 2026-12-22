from pathlib import Path
import json
b=Path(__file__).parent
g=json.loads((b/'reference_readiness_gnb.json').read_text())
u=json.loads((b/'reference_readiness_ue.json').read_text())
def hashes(data,prefix):return {k:v['sha256'] for k,v in data['binaries'].items() if k.startswith(prefix)}
report={
 'status':'Read-only audit plus local build helper prepared; no reference source edit, compilation, deployment, or RF run by this agent',
 'current_reference_not_ready':{
  'gnb_adapter_sha256':g['binaries']['reference-gnb/build-reference/liboai_dpdkrfdevif.so']['sha256'],
  'ue_adapter_sha256':u['binaries']['reference-ue-bin/liboai_dpdkrfdevif.so']['sha256'],
  'finding':'Both still have supplier-original read/write callbacks. Epoch variable/header remains in source but callbacks do not use it. Actual ELF has neither epoch error strings nor RX_SHIFT/RX_AFTER_TUNE_SHIFT.',
  'implication':'Simply selecting --gnb-reference/--ue-reference ignores current receive scaling and epoch fix; reference56/old-history runs do not establish performance under current working I/O.'},
 'ue_amp_and_pipeline':{
  'deployed_executable_sha256':u['binaries']['reference-ue-bin/nr-uesoftmodem']['sha256'],
  'matches_gnb_build_and_deployment_manifest':True,
  'AMP_SHIFT':11,
  'machine_evidence':'init_context_synchro_nr 0x363c5d mov edi,0x800 before init_context_sss_nr; source impl_defs_top.h line200 AMP_SHIFT11. This corroborates compiled value; SSS initializer does not actually use this amp to scale SSS.',
  'pipeline_slots':3,
  'pipeline_evidence':'Both reference source trees impl_defs_top.h line214 NR_UE_CAPABILITY_SLOT_RX_TO_TX (3). No special CMake option is required for their fixed default.',
  'gnb_amp_note':'Current own/reference gNB impl_defs_top.h both AMP_SHIFT9; actual DL TX_AMP is derived from tx_amp_backoff_dB. Do not change gNB compile amplitude to11 as part of this comparison.'},
 'abi':{
  'direct_own_adapter_binary_swap_safe':False,
  'differences':['DPDKRF_DEV enumeration ordering','reference openair0_device includes utx','own get_timestamp field differs from reference osc/trig callbacks','different reOrder queue layout','reference tx_fhaul field'],
  'correct_method':'Compile current role-specific adapter source against that role reference tree headers and existing target flags/static libraries. Never copy own COMMON header into overlay.',
  'debug_info_limit':'Existing Release adapters lack usable DWARF type info; GDB type probe failed and is not evidence of equal layouts. Header diff is decisive. Build helper generates compile-only sizeof/offsetof/enum assembly metadata using actual reference headers.'},
 'portable_libraries':{
  'reference_AVX2':True,'reference_AVX512':False,
  'reference_source_arch':'Haswell',
  'old_adapter_command_caveat':'Ninja commands end with imported DPDK -march=corei7 despite earlier -march=haswell. Isolated adapter compile appends -march=haswell -mno-avx512f after imported flags.',
  'DPDK_runtime':'Retain existing --dpdk-haswell, --driver rebuilt and current LD_LIBRARY_PATH; reference does not bundle libdpdkrf.so in its selected build/UE-bin directory. ELF NEEDED entries are ordinary libdpdkrf.so/librte_*.so.21.',
  'do_not_mix':'Keep reference executable with its reference dfts/ldpc/config helper libraries. Only the radio loader path changes to overlay; never prepend own ran/build-dpdkrf to reuse its adapter.'},
 'configuration_and_threads':{
  'force64':'Reference gNB source and executable contain force_256qam_off; current --force-dl-64qam remains valid.',
  'pin_names':['RLC queue','PDCP data ind','UEthread_0'],
  'evidence':'Exact RLC queue/PDCP data ind strings and UEthread_%d format are in actual reference executable; supplier source creates UEthread_0. Existing pin helper uses these names and fails if missing/cardinality differs.',
  'profiles':'Keep rlc6+pdcp6+uerxnormal and --ue-wide-cpus as current baseline. Launcher intentionally disallows --pcore-workers with reference; do not bypass this guard.',
  'acquisition':'After overlay deployment, use the same RX_SHIFT2 and AFTER_TUNE_SHIFT1, gains, continuous/burst choice, gNB lead/SISO mode and security as the immediately preceding baseline.',
  'reference_gnb_limit':'Existing reference-only NGAP encoder/PDCP compatibility and SINGLE_QOS guard stay as-is. This is an isolated diagnostic reference stack, not a replacement for own robot/task-priority/multi-QoS implementation.'},
 'build_helper':{
  'file':'build_reference_current_io.py',
  'default':'Read-only command plan; --execute only when root schedules RF-off window.',
  'source_input':'gNB own ran/radio/DPDKRF directly; UE exact current own UE adapter plus referenced local helper headers transferred to a separate gNB snapshot.',
  'outputs':'Fresh ROOT/reference-current-io/<name>/loader/liboai_dpdkrfdevif.so and liboai_device.so symlink; isolated source/object/dependency/ABI proof/log/manifest beside loader.',
  'preservation':'No temporary overwrites. Snapshot/hash all reference top-level .so/softmodem plus source COMMON/header/adapter/build.ninja before and after. Check source snapshot unchanged during compile.',
  'local_validation':'Python syntax and transformations of both exact captured Ninja compile/link command sets passed. Actual compile has not run; header/source compatibility remains to be confirmed by that compile.',
  'deployment':'Parent transfers only UE overlay library/symlink/manifest to UE isolated directory; original reference-ue-bin and reference gNB build remain untouched.'},
 'launcher_overlay_requirements':[
  'Separate radio-loader directory from selected executable/library build directory; point --loader.oai_device.shlibpath to overlay containing only role-specific adapter .so and liboai_device.so.',
  'Keep LD_LIBRARY_PATH selected-reference-build : deps-haswell/lib : current-rebuilt-role-driver : deps/lib. Do not insert own build directory; it would select wrong-ABI helper libraries.',
  'Record original reference softmodem/dfts/ldpc hashes unchanged and overlay adapter hash in manifest; original adapter hash alone is insufficient.',
  'After launch verify /proc/PID/maps for actual executable/adapter/driver/DPDK/dfts/ldpc and thread affinities; initial2/posttune1 log must be observed in UE.',
  'Low-confound order: reference UE only first with current own gNB, then reference gNB only or both, retaining working I/O and all baseline parameters. Report as reference-stack comparison; full executable swap also changes parts of RLC/PDCP/RRC, not literally PHY/MAC alone.'
 ],
 'protected_reference_hashes_gnb':hashes(g,'reference-gnb/build-reference/'),
 'protected_reference_hashes_ue':hashes(u,'reference-ue-bin/'),
 'evidence_files':['reference_readiness_gnb.json','reference_readiness_ue.json','reference_target_commands.json','reference_overlay_command_preview.json','reference_readiness_source/']}
(b/'reference_current_io_plan.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print('Saved reference_current_io_plan.json')
