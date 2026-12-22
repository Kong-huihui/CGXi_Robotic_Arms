# REFERENCE_RELIABLE_V2_REGISTERED
"""One bounded radio launch, explicit hardware, no restart and no robot control."""
import argparse, hashlib, json, os, re, signal, subprocess, time, shutil, struct
from pathlib import Path
from rf_channel_plan import NAME,NAMES,values,configure_gnb,manifest_binding

def verified_ue_pipeline_variant(root,name):
 # Shared verbatim with owned_thread_tuning.py; no build/cache/source mutation.
 assert re.fullmatch('[A-Za-z0-9_-]+',name), 'Invalid variant name'
 operation=root/'variants'/name
 package=operation/'pipeline5'
 assert operation.resolve()==operation and package.resolve()==package, 'Symlinked variant directory'
 manifest_path=package/'variant-manifest.json'
 state_path=operation/'state.json'
 baseline_path=operation/'baseline.json'
 cache=operation/'pipeline5-proof/CMakeCache.txt'
 sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
 v=json.loads(manifest_path.read_text())
 state=json.loads(state_path.read_text())
 baseline=json.loads(baseline_path.read_text())
 assert state.get('phase')=='complete' and state.get('main_build_restored') is True
 assert state.get('baseline_outputs_exact') is True and state.get('variant_ready') is True
 assert v.get('actual_binary_pipeline_slots')==5 and v.get('launch_ready') is True
 assert v.get('requires_explicit_variant_aware_launcher') is True
 assert v.get('main_build_cache_after_restore')==3
 assert v.get('source_snapshot')=='../baseline.json' and v.get('build_proof')=='../pipeline5-proof'
 assert baseline.get('build')==str(root/'ran/build-dpdkrf')
 exe=package/'nr-uesoftmodem'
 assert v.get('executable')==str(exe) and v.get('runtime_ld_library_path_prefix')==str(package)
 assert not exe.is_symlink() and exe.resolve()==exe and sha(exe)==v.get('executable_sha256')
 assert sha(cache)==v.get('saved_cache_sha256'), 'Saved pipeline5 cache changed'
 cache_text=cache.read_text()
 assert re.findall(r'^NRUE_RX_TO_TX_SLOTS:[^=]+=([^\n]+)$',cache_text,re.M)==['5']
 outputs=v.get('runtime_outputs')
 assert isinstance(outputs,dict) and {'nr-uesoftmodem','liboai_dpdkrfdevif.so','liboai_device.so'}<=set(outputs)
 assert {x.name for x in package.iterdir()}==set(outputs)|{'variant-manifest.json'}, 'Unrecorded package file'
 for filename,item in outputs.items():
  assert Path(filename).name==filename and filename not in ('.','..'), 'Unsafe package filename'
  path=package/filename
  if item['kind']=='file':
   assert path.is_file() and not path.is_symlink() and path.resolve()==path
   assert sha(path)==item['sha256'] and path.stat().st_size==item['bytes'], filename
  else:
   assert item['kind']=='symlink' and path.is_symlink(), filename
   target=item['target']
   assert Path(target).name==target and target in outputs, 'Unsafe package alias'
   assert os.readlink(path)==target and path.resolve()==package/target
   assert item['resolved']==str(path.resolve()) and sha(path.resolve())==item['resolved_sha256']
 assert outputs['nr-uesoftmodem']['sha256']==v['executable_sha256']
 assert (package/'liboai_device.so').resolve()==package/'liboai_dpdkrfdevif.so'
 external=v.get('external_runtime_dependencies')
 expected_external={k:x for k,x in baseline['runtime_dependencies'].items() if not x['in_build']}
 assert external==expected_external and external, 'External dependency provenance mismatch'
 driver=root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
 assert str(driver) in external, 'Variant requires the recorded rebuilt UE driver'
 assert any(str(root/'deps-haswell/lib')+'/' in x for x in external), 'No Haswell runtime provenance'
 for filename,item in external.items():
  path=Path(filename)
  assert path.is_absolute() and path.is_file() and sha(path)==item['sha256'], filename
 expected_package_maps=[]
 for filename,item in baseline['runtime_dependencies'].items():
  if item['in_build']:
   target=package/Path(filename).name
   assert target.name in outputs and target.exists()
   expected_package_maps.append(str(target.resolve()))
 return {'name':name,'directory':str(package),'executable':str(exe),
  'actual_binary_pipeline_slots':5,'main_build_restored_slots':3,
  'variant_manifest_path':str(manifest_path),'variant_manifest_sha256':sha(manifest_path),
  'saved_cache_path':str(cache),'saved_cache_sha256':sha(cache),
  'restore_state_path':str(state_path),'restore_state_sha256':sha(state_path),
  'source_snapshot_path':str(baseline_path),'source_snapshot_sha256':sha(baseline_path),
  'source_head':baseline['source']['head'],'expected_package_maps':sorted(set(expected_package_maps)),
  'external_dependencies':external,'package_files':outputs,'executable_sha256':v['executable_sha256'],
  'build_settings':[line for line in cache_text.splitlines() if line.startswith(('NRUE_RX_TO_TX_SLOTS:','AVX512:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:'))]}

p=argparse.ArgumentParser()
p.add_argument('role',choices=['gnb','ue'])
p.add_argument('name')
p.add_argument('--rf-plan',choices=NAMES,default=NAME)
p.add_argument('--seconds',type=int,default=180)
p.add_argument('--bench-owner',type=int)
p.add_argument('--security',choices=['nea0','nea2'],default='nea2')
p.add_argument('--rxgain',type=int,default=30)
p.add_argument('--txgain',type=int,default=0)
p.add_argument('--driver',choices=['installed','rebuilt'],default='installed')
p.add_argument('--ue-control-reliable',action='store_true',help='Use bounded UE control state verification; own stack only until reference overlay is rebuilt')
p.add_argument('--ue-pipeline-variant',metavar='NAME',help='Verified independent pipeline5 package; requires reliable own UE, rebuilt Haswell driver and min-rxtxtime8')
p.add_argument('--ue-ldpc-iterations',type=int,choices=[8,12,16],help='Explicit owned UE decoder iteration limit; native default unchanged when omitted')
p.add_argument('--ue-ldpc-input-shift',type=int,choices=[0,1],help='Optional verified decoder input scaling; main owned UE only')
p.add_argument('--ue-chest-freq',type=int,choices=[0,1],help='Optional owned UE channel estimation: 0 interpolation (native default), 1 per-PRB average')
p.add_argument('--ue-worker-profile',choices=['e4','e6'],help='Add E-core workers while retaining actor CPUs6-11 and leaving CPU0 unused')
p.add_argument('--ue-aligned-tx-layout',action='store_true',help='Paired UE TX coordinates, preserving desired advance and writer admission')
p.add_argument('--iq-diagnostics',action='store_true')
p.add_argument('--prach-capture',action='store_true',help='Registered bounded adapter observation; diagnostic only')
p.add_argument('--ue-sync-iq-gain2',action='store_true',help='Registered sync-private-copy x2 candidate; business RX1 is preserved')
p.add_argument('--ue-prach-linear-amp',type=int,choices=[32,64,128],help='Diagnostic digital PRACH reference; RF power is not calibrated')
p.add_argument('--ue-fo-phase-continuous',action='store_true',help='Registered default-off cumulative-block-phase oscillator candidate')
p.add_argument('--ue-private-llr-capture',action='store_true',help='Private bounded RV0 LLR diagnostic; not throughput acceptance')
mlx5_options=p.add_mutually_exclusive_group()
mlx5_options.add_argument('--mlx5-safe',action='store_true')
mlx5_options.add_argument('--mlx5-no-cqe-comp',action='store_true',help='gNB only: disable RX CQE compression, preserving other mlx5 defaults')
p.add_argument('--packet-lead',type=int,default=64)
p.add_argument('--tx-backoff',type=int,default=36)
p.add_argument('--rx-shift',type=int,default=0)
p.add_argument('--rx-headroom',action='store_true')
p.add_argument('--rx-after-sync-shift',type=int,choices=range(5))
p.add_argument('--so101-ul-mcs-range',action='store_true')
p.add_argument('--so101-control-al4',action='store_true')
p.add_argument('--so101-idle-frame',action='store_true')
p.add_argument('--so101-two-al8',action='store_true')
p.add_argument('--dl-min-mcs',type=int,default=0)
p.add_argument('--dl-max-mcs',type=int,choices=range(29),help='Optional owned gNB DL MCS ceiling')
p.add_argument('--ul-lower-band-only',action='store_true',help='Diagnostic273PRB scheduler exclusion: prefer UL0..134 while retaining RB272 for PUCCH; full BWP/PRACH/HARQ unchanged')
p.add_argument('--ul-prb-profile',choices=['low145','low160','low200','low220','full273'],help='Explicit native UL resource-mask trial within273PRB BWP')
p.add_argument('--ue-tx-observer',action='store_true',help='Pinned passive TX counters with explicit bounded amplitude selection')
p.add_argument('--ue-tx-linear-factor',type=int,choices=[4,8,16],help='Bounded digital TX factor; 16 is the historical scaling')
p.add_argument('--gnb-ul-outcome-diag',action='store_true',help='Registered default-OFF bounded UL CRC/allocation counters; export only at exit')
p.add_argument('--gnb-chest-freq',type=int,choices=[0,1],help='Optional native gNB UL estimator; 0 interpolation, 1 per-PRB average; requires registered UL diagnostic')
p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16],help='Optional gNB L1 decoder budget; omitted keeps implicit8; real CRC/HARQ retained')
p.add_argument('--ul-bler-target-lower',type=float,choices=[0.05,0.11],help='Explicit native UL BLER lower threshold; upper0.15, configured MCS0..28 and HARQ4 retained')
p.add_argument('--force-ul-64qam',action='store_true',help='Bounded native UL table0 diagnostic; requires received PUSCH RRC and actual UL table proof')
p.add_argument('--ue-freeze-frequency-loop',action='store_true',help='Diagnostic native freq-sync-P/I=0; preserves initial FO and power')
p.add_argument('--gnb-rx-control-value',type=int,choices=[0,6,12],help='Explicit native receive-only hardware gain/control diagnostic; actual readback required')
p.add_argument('--gnb-rx-digital-shift',type=int,choices=range(5),help='Bounded receive-only numeric scaling candidate; explicit0..4, registered adapter required')
p.add_argument('--ul-transform-precoding',action='store_true',help='Native Msg3 and inherited dedicated PUSCH DFT-s-OFDM')
p.add_argument('--uess-al2-candidates',type=int,choices=[2,4],help='Native bounded UE search-space candidates with perUE DCI budget')
p.add_argument('--tdd-profile',choices=['dl7ul2','dl5ul4','dl3ul6','dl3ul6s10','dl3ul6s4'],help='Explicit native5ms TDD profile; verify received common pattern')
p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200],help='Explicit DRB timer; UE logs received ASN.1 for the case verification gate')
p.add_argument('--min-rxtxtime',type=int,choices=[4,6,8],default=6)
p.add_argument('--ue-reference',action='store_true')
p.add_argument('--reference-reliable-v2',action='store_true',help='Registered reference UE v2 adapter with current verified hardware control')
p.add_argument('--gnb-reference',action='store_true')
p.add_argument('--reference-current-io',action='store_true',help='Reference stack with verified current-I/O adapter overlay; requires role reference, rebuilt driver and Haswell DPDK')
p.add_argument('--burst-tx',action='store_true')
p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)
p.add_argument('--ue-software-fo',action='store_true',help='Controlled own-main software FO1; requires cont-fo-comp1 and fixed RX1')
p.add_argument('--ue-wide-cpus',action='store_true')
p.add_argument('--gnb-ru-cpus',action='store_true')
p.add_argument('--gnb-tpool-split',action='store_true',help='Owned gNB only: keep two workers, move second from CPU15 to CPU3')
p.add_argument('--force-dl-64qam',action='store_true')
p.add_argument('--tx-generation-diag',action='store_true')
p.add_argument('--poll-diag',action='store_true')
p.add_argument('--quiet-hotpath',action='store_true')
p.add_argument('--siso-copy-mode',choices=['off','rx-skip','tx-zero','both'],default='off')
p.add_argument('--gnb-reuse-rx-mbuf',action='store_true',help='Optional gNB DATA-only RX mbuf reuse')
p.add_argument('--gnb-tx-zero-cache',action='store_true',help='Experimental unused-bank zero cache; requires actual first cache-hit proof')
p.add_argument('--gnb-rlc-poll-stage',help='Registered gNB RLC build stage name; verifies explicit ON or OFF mode')
p.add_argument('--gnb-rlc-poll-highest',action='store_true',help='Process-wide gNB AM highest-wait-SN poll strategy, including SRBs')
p.add_argument('--rx-burst-limit',type=int,choices=[8,16,32,64],default=64)
p.add_argument('--verify-gnb-rx-burst',action='store_true')
p.add_argument('--dpdk-haswell',action='store_true')
p.add_argument('--oai-timing',action='store_true')
p.add_argument('--pcore-workers',action='store_true',help='UE:4 decoder workers on0,6,8,10; gNB:3 coding workers on2,6,14')
p.add_argument('--mac-lock-diag',action='store_true')
p.add_argument('--mac-rate-diag',action='store_true')
p.add_argument('--harq-link-diag',action='store_true',help='Sparse feedback-frame HARQ metadata; own stacks only')
p.add_argument('--harq-link-stride',type=int,choices=[31,128],default=128,help='HARQ feedback-frame sampling stride;31 requires diagnostics and main binaries')
p.add_argument('--ue-rx-generation-diag',action='store_true')
p.add_argument('--cots-pusch-snr-x10', type=int, choices=(160,170,180,200),
               help='Optional COTS UL power-control target in tenths of dB for the validated n78 profile')
p.add_argument('--cots-dual-profile', choices=('ctrl','balanced','coverage','four','robots'),
               help='Opt in to hash-verified dual COTS variants of the K6 or K8 baseline')
a=p.parse_args()
if a.cots_dual_profile:
 required=(8,160) if a.cots_dual_profile=='robots' else (6,170)
 if a.role!='gnb' or (a.min_rxtxtime,a.cots_pusch_snr_x10)!=required or not a.so101_two_al8:
  p.error('Dual COTS requires the matching K and PUSCH SNR profile')

# Apply only after verification of the original COTS parent profile.
def dual_cots_config(raw, name):
 profiles={
  'robots':(160, 1, 6, '70b17009cc10bdbf1e8e6a230f00e8a3db1f0db0faa5596664a0a0aab7bbcba0'),
  'four':(170, 1, 6, 'e7f18cde128d9fe86e1a3e8eb3aa3ac5dc2b9c8481417530b84ab7cc38b33152'),
  'ctrl':(170, 5, 6, '198fe23ba5dfff0318e7e2e1c32752fcc9d1147d48e4dec3428d6a3baaeacda6'),
  'balanced':(130, 5, 3, 'a940fd8ebca7a5808dead153351f007ac41055dbc4277441f29a224fb9567b31'),
  'coverage':(100, 5, 3, '3fc15e165dc0e41f52103e64fa2a26f86d824483b20d8eeb64233a21bd23eedb'),
 }
 snr,idle,floor,expected=profiles[name]
 changes={
  b'uess_agg_levels = [0, 0, 0, 2, 0];':b'uess_agg_levels = [0, 0, 0, 4, 0];',
  b'ulsch_max_frame_inactivity  = 1;':b'ulsch_max_frame_inactivity  = %d;' % idle,
  b'pusch_TargetSNRx10          = 170;':b'pusch_TargetSNRx10          = %d;' % snr,
  b'ul_min_mcs = 6;':b'ul_min_mcs = %d;' % floor,
 }
 if name=='robots':
  del changes[b'pusch_TargetSNRx10          = 170;']
  changes[b'  pusch_FailureThres']=b'  min_grant_prb = 3;\n  pusch_FailureThres'
 for old,new in changes.items():
  if raw.count(old)!=1:raise ValueError('Unexpected dual COTS parent config')
  raw=raw.replace(old,new)
 if hashlib.sha256(raw).hexdigest()!=expected:
  raise ValueError('Unregistered dual COTS config')
 opts=dict(cots_dual_profile=name,cots_pusch_snr_x10=snr,so101_idle_frames=idle,
           so101_uess_candidates=[0,0,0,4,0],so101_ul_mcs_range=[floor,18])
 if name=='robots':opts['min_grant_prb']=3
 return raw,expected,opts
if a.cots_pusch_snr_x10 is not None:
 assert a.role=='gnb' and a.so101_two_al8 and a.ul_lower_band_only and a.force_ul_64qam
 assert a.rf_plan=='n78-100mhz-inband-20261114' and a.tdd_profile=='dl5ul4' and a.security=='nea2'
 assert a.min_rxtxtime==8 or (a.min_rxtxtime==6 and a.cots_pusch_snr_x10==170)

assert os.geteuid()==0 and re.fullmatch('[A-Za-z0-9_-]+',a.name)
owner_poll=None
if a.bench_owner is not None:
 import select as poll_api
 if a.seconds != 0 or not re.fullmatch(r'bench_[a-f0-9]{10}', a.name):
  raise ValueError('Bench supervisor requires a controller-owned bench session')
 owner_proc=Path('/proc')/str(a.bench_owner)
 owner_fd=os.pidfd_open(a.bench_owner)
 owner_poll=poll_api.poll()
 owner_poll.register(owner_fd,poll_api.POLLIN)
 if (owner_proc/'cmdline').read_bytes().split(bytes([0]))[-2:] != [('so101-bench-'+a.name).encode(),b'']:
  raise RuntimeError('Unexpected bench command channel')
 if owner_poll.poll(0):
  raise RuntimeError('Bench command channel exited')
else:assert 1<=a.seconds<=7200
assert 0<=a.rxgain<=30 and 0<=a.txgain<=30
assert 26<=a.tx_backoff<=36
assert 0<=a.rx_shift<=4
assert 0<=a.dl_min_mcs<=20
if a.dl_max_mcs is not None: assert a.role=='gnb' and not a.gnb_reference and a.dl_min_mcs<=a.dl_max_mcs
if a.force_ul_64qam:
 assert not (a.gnb_reference or a.ue_reference or a.reference_current_io or a.prach_capture or a.ue_private_llr_capture or a.iq_diagnostics), 'UL table test excludes reference and capture modes'
 assert a.pdcp_reordering_ms in (100,200), 'Received full ASN.1 proof requires current PDCP verification logging'
 if a.role=='gnb': assert a.gnb_ul_outcome_diag
 else: assert a.ue_prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.ue_control_reliable
if a.ul_bler_target_lower is not None:
 assert a.gnb_ul_outcome_diag, 'UL BLER comparison requires the registered UL diagnostic'
 assert a.role=='gnb', 'UL BLER option is gNB-only'
if a.gnb_ldpc_iterations is not None:
 assert a.gnb_ul_outcome_diag, 'gNB iteration comparison requires the registered UL diagnostic'
 assert a.role=='gnb'
if a.gnb_chest_freq is not None:
 assert a.gnb_ul_outcome_diag, 'gNB estimator comparison requires the registered UL diagnostic'
 assert a.role=='gnb'
if a.gnb_ul_outcome_diag:
 assert a.role=='gnb' and a.gnb_rlc_poll_stage and not a.gnb_reference and not a.ue_reference and not a.reference_current_io
 assert a.driver=='rebuilt' and a.dpdk_haswell and values(a.rf_plan)['prbs']==273
if a.ul_lower_band_only:
 assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io and values(a.rf_plan)['prbs']==273
 assert a.role=='gnb'
if a.ul_transform_precoding:
 assert a.force_ul_64qam
 if a.role=='gnb': assert a.gnb_ul_outcome_diag
if a.uess_al2_candidates is not None:
 assert a.gnb_ul_outcome_diag and a.gnb_rlc_poll_stage=='rlc-poll-highest-v2-ul-dci-budget01'
 assert a.role=='gnb'
if a.ul_prb_profile is not None:
 assert a.role=='gnb' and not a.ul_lower_band_only and a.gnb_ul_outcome_diag and a.force_ul_64qam
 assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io and values(a.rf_plan)['prbs']==273
if a.pdcp_reordering_ms is not None:
 assert not a.gnb_reference and not a.ue_reference, 'PDCP timer experiment requires owned stacks'
 from pdcp_reordering_config import configure_pdcp_reordering,ue_pdcp_verification_args
if a.reference_reliable_v2:
 from reference_reliable_v2 import validate_cli
 validate_cli(a,platform=False)

if a.prach_capture:
 from prach_capture import validate_cli
 validate_cli(a)
if a.ue_software_fo:
 from ue_software_fo import validate_cli
 validate_cli(a,platform=False)
if a.ue_sync_iq_gain2:
 from ue_sync_iq_gain import validate_cli
 validate_cli(a,platform=False)
if a.ue_prach_linear_amp is not None:
 from ue_prach_linear_amp import validate_cli
 validate_cli(a,platform=False)
if a.ue_fo_phase_continuous:
 from ue_fo_phase_continuous import validate_cli
 validate_cli(a,platform=False)
if a.ue_private_llr_capture:
 from private_llr_runtime import validate_cli as validate_llr_cli
 validate_llr_cli(a,platform=False)
if a.gnb_reuse_rx_mbuf: assert a.role=='gnb' and not a.gnb_reference and a.driver=='rebuilt' and a.dpdk_haswell and a.siso_copy_mode=='both'
if a.gnb_tx_zero_cache: assert a.role=='gnb' and not a.gnb_reference and not a.gnb_reuse_rx_mbuf and a.driver=='rebuilt' and a.dpdk_haswell and a.siso_copy_mode=='both'
if a.gnb_rlc_poll_highest: assert a.gnb_rlc_poll_stage, 'RLC strategy requires a registered build stage'
if a.gnb_rlc_poll_stage is not None:
 assert a.role=='gnb' and not a.gnb_reference and not a.ue_reference and not a.ue_pipeline_variant
 assert re.fullmatch('rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.gnb_rlc_poll_stage)
if a.ue_control_reliable:
 assert a.role=='ue' and a.driver=='rebuilt' and (not a.ue_reference or a.reference_reliable_v2) and (not a.cont_fo_comp or a.ue_software_fo)
if a.ue_aligned_tx_layout: assert a.role=='ue' and a.ue_control_reliable
if a.ue_ldpc_iterations is not None: assert a.role=='ue' and a.ue_control_reliable and not a.ue_reference
if a.ue_ldpc_input_shift is not None: assert a.role=='ue' and a.ue_control_reliable and not a.ue_reference and not a.ue_pipeline_variant
if a.ue_chest_freq is not None:
 assert a.ue_control_reliable and a.ue_sync_iq_gain2 and a.ue_prach_linear_amp is not None
 assert not a.ue_reference and not a.gnb_reference and not a.ue_pipeline_variant and not a.reference_current_io
 assert a.dpdk_haswell and (getattr(a,'ue_driver',None) or a.driver)=='rebuilt'
 assert a.role=='ue'
if a.ue_worker_profile: assert a.role=='ue' and a.ue_control_reliable and a.ue_wide_cpus and not a.pcore_workers and (not a.ue_reference or a.reference_reliable_v2)
if a.ue_pipeline_variant:
 assert re.fullmatch('[A-Za-z0-9_-]+',a.ue_pipeline_variant)
 assert a.role=='ue' and a.ue_control_reliable and a.dpdk_haswell and a.driver=='rebuilt' and a.min_rxtxtime==8
 assert not a.ue_reference and not a.gnb_reference and not a.reference_current_io, 'Pipeline variant excludes reference stacks'
if a.harq_link_diag: assert not a.ue_reference and not a.gnb_reference
if a.harq_link_stride!=128: assert a.harq_link_diag and not a.ue_pipeline_variant, 'Stride31 requires diagnostics and excludes the old pipeline variant'
if a.pcore_workers: assert not a.ue_reference and not a.gnb_reference
if a.gnb_tpool_split: assert a.role=='gnb' and not a.pcore_workers and not a.gnb_reference, 'Split profile requires the owned two-worker gNB'
if a.mlx5_no_cqe_comp: assert a.role=='gnb', 'mlx5 CQE option only applies to gNB'
if a.reference_current_io:
 assert (a.gnb_reference and not a.ue_reference) if a.role=='gnb' else (a.ue_reference and not a.gnb_reference), 'Current-I/O overlay requires the matching reference role only'
 assert a.driver=='rebuilt' and a.dpdk_haswell, 'Current-I/O reference comparison requires --driver rebuilt --dpdk-haswell'
os.umask(0o077)
# Read-only Git provenance must not refresh a user's index as root with umask 077.
os.environ['GIT_OPTIONAL_LOCKS']='0'
root=Path(__file__).resolve().parents[1]
for x in Path('/proc').glob('[0-9]*'):
 try:
  if (x/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem'):
   raise RuntimeError('RF process already active; refusing overlapping launch')
 except (FileNotFoundError,PermissionError): pass
work=root/'private'/a.name
work.mkdir(exist_ok=False)
build=root/'ran/build-dpdkrf'
pipeline_variant=None
if a.ue_pipeline_variant:
 pipeline_variant=verified_ue_pipeline_variant(root,a.ue_pipeline_variant)
 build=Path(pipeline_variant['directory'])
if a.ue_reference:
 assert a.role=='ue'
 build=root/'reference-ue-bin'
if a.gnb_reference:
 assert a.role=='gnb'
 build=root/'reference-gnb/build-reference'
loader_dir=build
if a.reference_current_io:
 loader_dir=root/'reference-current-io'/f'{a.role}-current-v1'/'loader'
 adapter=loader_dir/'liboai_dpdkrfdevif.so'
 alias=loader_dir/'liboai_device.so'
 expected_adapter_sha256={
  'gnb':'660c7664237e91d0762501941e5968c15a20f1aeb5b94b8d7350eaa4462ed22a',
  'ue':'1743127e566b660d8249b6c7012c8b012cdd4c0a4647bb60a11842f6b17de30f'}[a.role]
 assert adapter.is_file() and alias.is_symlink() and alias.resolve()==adapter.resolve(), 'Missing or unexpected verified overlay adapter/symlink'
 assert hashlib.sha256(adapter.read_bytes()).hexdigest()==expected_adapter_sha256, 'Reference current-I/O adapter hash differs from verified build'
 assert not (build/'libdpdkrf.so').exists() and not list(build.glob('librte_*.so*')), 'Reference build would override selected driver/DPDK libraries'
reference_v2=None
if a.reference_reliable_v2:
 from reference_reliable_v2 import verify_package,verify_live
 reference_v2=verify_package(root,full_hash=True)
 loader_dir=Path(reference_v2['loader'])
 adapter=loader_dir/'liboai_dpdkrfdevif.so'
 assert not (build/'libdpdkrf.so').exists() and not list(build.glob('librte_*.so*')), 'Reference directory shadows registered transport'

rlc_stage_path=None
if a.gnb_rlc_poll_stage:
 from verify_gnb_rlc_poll import checked_stage,register_launch
 rlc_stage_path=root/'candidates'/a.gnb_rlc_poll_stage
 checked_stage(root,rlc_stage_path)
env=os.environ.copy()
for key in ('OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR'): env.pop(key,None)
env.pop('DPDKRF_UE_SYNC_IQ_GAIN',None)  # Only the explicit, registered launch flag may enable it.
env.pop('DPDKRF_PRACH_LINEAR_AMP',None)
env.pop('OAI_FO_PHASE_CONTINUOUS',None)
env.pop('OAI_UL_OUTCOME_DIAG',None)
# These experimental transport paths require an explicit CLI selection.
for experimental_key in ('DPDKRF_GNB_TX_ZERO_CACHE','DPDKRF_GNB_REUSE_RX_MBUF','OAI_RLC_POLL_HIGHEST_SN'):
 env.pop(experimental_key,None)
if a.ue_control_reliable: env['DPDKRF_UE_CTRL_RELIABLE']='1'
if a.ue_aligned_tx_layout: env['DPDKRF_UE_ALIGNED_TX_LAYOUT']='1'
if a.harq_link_diag: env['OAI_HARQ_LINK_DIAG']='1'
if a.harq_link_diag and a.harq_link_stride!=128: env['OAI_HARQ_LINK_STRIDE']=str(a.harq_link_stride)
if a.ue_rx_generation_diag:
 assert a.role=='ue'
 env['DPDKRF_UE_RX_GENERATION_DIAG']='1'
if a.mac_lock_diag:
 assert a.role=='gnb'
 env['OAI_MAC_LOCK_DIAG']='1'
if a.mac_rate_diag:
 assert a.role=='gnb'
 env['OAI_MAC_RATE_DIAG']='1'

driverdir=root/'deps/lib'
if a.driver=='rebuilt':
 driverdir=root/('driver-source/OAI_IF' if a.role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
from prach_capture import KEYS as capture_keys
for key in capture_keys: env.pop(key,None)
env['LD_LIBRARY_PATH']=str(build)+':'+str(driverdir)+':'+str(root/'deps/lib')
if a.dpdk_haswell:
 new_dpdk=root/'deps-haswell/lib'
 assert (new_dpdk/'librte_eal.so.21').exists()
 env['LD_LIBRARY_PATH']=str(build)+':'+str(new_dpdk)+':'+str(driverdir)+':'+str(root/'deps/lib')
if reference_v2: env['LD_LIBRARY_PATH']=str(loader_dir)+':'+env['LD_LIBRARY_PATH']
if a.role=='gnb':
 env['DPDKRF_RX_BURST_LIMIT']=str(a.rx_burst_limit)
 if a.poll_diag: env['DPDKRF_POLL_DIAG']='1'
 if a.quiet_hotpath: env['DPDKRF_QUIET_HOTPATH']='1'
env['DPDKRF_RX_CORE']='4'
if a.gnb_reference: env['DPDKRF_REFERENCE_SINGLE_QOS']='1'
assert 64<=a.packet_lead<=1024 and a.packet_lead%8==0
if a.role=='gnb': env['DPDKRF_PACKET_LEAD']=str(a.packet_lead)
if a.role=='gnb' and a.siso_copy_mode!='off': env['DPDKRF_GNB_SISO_COPY_MODE']=a.siso_copy_mode
if a.gnb_reuse_rx_mbuf: env['DPDKRF_GNB_REUSE_RX_MBUF']='1'
if a.gnb_tx_zero_cache: env['DPDKRF_GNB_TX_ZERO_CACHE']='1'
if a.gnb_rlc_poll_highest: env['OAI_RLC_POLL_HIGHEST_SN']='1'
if a.gnb_ul_outcome_diag: env['OAI_UL_OUTCOME_DIAG']='1'
if a.role=='ue': env['DPDKRF_RX_SHIFT']=str(a.rx_shift)
env.pop('DPDKRF_GNB_RX_SHIFT',None)
env.pop('DPDKRF_UE_TX_OBSERVER',None)
env.pop('DPDKRF_UE_TX_LINEAR_FACTOR',None)
assert a.ue_tx_linear_factor is None or a.ue_tx_observer
if a.ue_tx_observer:
 assert a.role=='ue' and a.force_ul_64qam and not a.ue_reference and not a.reference_current_io
 env['DPDKRF_UE_TX_OBSERVER']='1'
 env['DPDKRF_UE_TX_LINEAR_FACTOR']=str(a.ue_tx_linear_factor if a.ue_tx_linear_factor is not None else 16)
if a.gnb_rx_digital_shift is not None:
 assert a.role=='gnb' and a.gnb_ul_outcome_diag and a.verify_gnb_rx_burst and a.driver=='rebuilt' and a.dpdk_haswell
 assert not a.gnb_reference and not a.reference_current_io and a.gnb_rx_control_value is None
 env['DPDKRF_GNB_RX_SHIFT']=str(a.gnb_rx_digital_shift)
if a.ue_ldpc_input_shift is not None: env['DPDKRF_LDPC_INPUT_SHIFT']=str(a.ue_ldpc_input_shift)
if a.role=='ue' and a.rx_after_sync_shift is not None:
 assert not a.rx_headroom and not a.cont_fo_comp
 env['DPDKRF_RX_AFTER_TUNE_SHIFT']=str(a.rx_after_sync_shift)
if a.role=='ue' and a.rx_headroom: env['DPDKRF_RX_HEADROOM']='1'
if a.iq_diagnostics: env['DPDKRF_IQ_DIAGNOSTICS']='1'
if a.ue_sync_iq_gain2: env['DPDKRF_UE_SYNC_IQ_GAIN']='2'
if a.ue_prach_linear_amp is not None: env['DPDKRF_PRACH_LINEAR_AMP']=str(a.ue_prach_linear_amp)
if a.ue_fo_phase_continuous: env['OAI_FO_PHASE_CONTINUOUS']='1'
if a.role=='gnb' and a.tx_generation_diag: env['DPDKRF_TX_GENERATION_DIAG']='1'
env['DPDKRF_CTRL_CORE']='6' if a.role=='gnb' else '12'
env['DPDKRF_EAL_ARGS']=(
 '-l 2,4,6 --main-lcore 2 -a 0000:05:00.0 --file-prefix own-gnb --socket-mem 2048'
 if a.role=='gnb' else
 '-l 2,4,12 --main-lcore 2 -a 0000:06:00.0 -a 0000:06:00.1 --file-prefix own-ue --socket-mem 3072')
if a.dpdk_haswell: env['DPDKRF_EAL_ARGS']+=' --force-max-simd-bitwidth=256'
if a.mlx5_safe and a.role=='gnb':
 env['DPDKRF_EAL_ARGS']=env['DPDKRF_EAL_ARGS'].replace('0000:05:00.0','0000:05:00.0,txq_inline_max=0,txq_inline_mpw=0,txq_mpw_en=0,rx_vec_en=0,mprq_en=0,rxq_cqe_comp_en=0')
if a.mlx5_no_cqe_comp:
 assert env['DPDKRF_EAL_ARGS'].count('0000:05:00.0')==1
 env['DPDKRF_EAL_ARGS']=env['DPDKRF_EAL_ARGS'].replace('0000:05:00.0','0000:05:00.0,rxq_cqe_comp_en=0',1)
def ul_lower_band_config_fields(text, plan_name):
 # This is a local scheduler exclusion, not a change to the advertised BWP.
 from rf_channel_plan import validate_gnb
 plan=validate_gnb(text,plan_name)
 assert plan['prbs']==273 and plan['full_bwp_riv']==1099
 clean=re.sub(r'/\*.*?\*/|//[^\n]*|#[^\n]*','',text,flags=re.S)
 def integer(key):
  found=re.findall(r'\b'+key+r'\s*=\s*([0-9]+)\s*[,;]',clean)
  assert len(found)==1, 'Missing/duplicate reviewed PRACH setting: '+key
  return int(found[0])
 prach={key:integer(key) for key in ('prach_ConfigurationIndex','prach_msg1_FDM','prach_msg1_FrequencyStart','msg1_SubcarrierSpacing')}
 assert prach=={'prach_ConfigurationIndex':98,'prach_msg1_FDM':0,'prach_msg1_FrequencyStart':0,'msg1_SubcarrierSpacing':1}
 return prach

def configure_ul_lower_band_only(text, enabled, plan_name):
 if not enabled:return text
 assert enabled is True
 ul_lower_band_config_fields(text,plan_name)
 pattern=r'(?m)^([ \t]*ul_prbblacklist[ \t]*=[ \t]*")([^"\n]*)(")'
 matches=list(re.finditer(pattern,text))
 assert len(matches)==1 and matches[0][2]=='135,136,137,138', 'Unexpected original UL blacklist'
 replacement=','.join(str(x) for x in range(135,272))
 changed=re.sub(pattern,lambda m:m[1]+replacement+m[3],text,count=1)
 assert changed.replace('"'+replacement+'"','"135,136,137,138"',1)==text, 'Only the blacklist may change'
 return changed

def bind_ul_lower_band_only(manifest,config,enabled,plan_name):
 if not enabled:return
 assert enabled is True and manifest['role']=='gnb'
 assert manifest['command'].count('-O')==1 and manifest['command'][manifest['command'].index('-O')+1]==str(config)
 raw=config.read_bytes();prach=ul_lower_band_config_fields(raw.decode(),plan_name)
 found=re.findall(r'(?m)^[ \t]*ul_prbblacklist[ \t]*=[ \t]*"([^"\n]*)"',raw.decode())
 assert found==[','.join(str(x) for x in range(135,272))]
 sha=hashlib.sha256(raw).hexdigest()
 assert manifest['files'][str(config)]==sha, 'Config changed after manifest hashing'
 assert manifest['rf_channel_plan']['name']==plan_name and manifest['rf_channel_plan']['prbs']==273
 manifest['experiment_options']['ul_lower_band_only']=True
 manifest['ul_lower_band_diagnostic']={'schema':1,'profile':'273prb-block-135-through-271-keep-pucch-edge',
  'config_path':str(config),'config_sha256':sha,'blacklisted_prb_first':135,'blacklisted_prb_last':271,
  'blacklisted_prb_count':137,'unblocked_prb_first':0,'unblocked_prb_last':134,'unblocked_edge_prbs':[272],'prach':prach,
  'proof':'Exact config bound to process -O; allocation/CRC outcomes require actual runtime evidence',
  'unchanged':'RF plan, advertised full BWP, PRACH, MCS adaptation, HARQ/CRC and security settings'}

if a.role=='gnb':
 exe=build/'nr-softmodem'
 config=work/'run.conf'
 shutil.copyfile(root/'configs'/('gnb-273-'+a.security+'.conf'),config)
 text=config.read_text()
 text=configure_gnb(text,a.rf_plan)
 if a.force_dl_64qam:
  assert 'min_rxtxtime = 6;' in text
  text=text.replace('min_rxtxtime = 6;', 'min_rxtxtime = 6;\n  force_256qam_off = 1;',1)
 assert text.count('min_rxtxtime = 6;')==1
 # The audited control profiles are built from the 8-slot parent. Apply the
 # optional COTS timing variant last, and verify both parent and final digests.
 parent_min_rxtxtime=8 if a.cots_pusch_snr_x10 is not None else a.min_rxtxtime
 text=text.replace('min_rxtxtime = 6;',f'min_rxtxtime = {parent_min_rxtxtime};',1)
 assert '#tx_amp_backoff_dB =30;' in text
 config.write_text(text.replace('#tx_amp_backoff_dB =30;',f'tx_amp_backoff_dB = {a.tx_backoff};'))
 text=config.read_text()
 assert text.count('  ul_max_mcs')==1
 assert 'dl_max_mcs' not in text, 'Unexpected pre-existing DL ceiling: do not add a duplicate setting'
 dl_ceiling='' if a.dl_max_mcs is None else f'  dl_max_mcs = {a.dl_max_mcs};\n'
 config.write_text(text.replace('  ul_max_mcs',f'  dl_min_mcs = {a.dl_min_mcs};\n'+dl_ceiling+'  ul_max_mcs',1))
 if a.pdcp_reordering_ms is not None:
  config.write_text(configure_pdcp_reordering(config.read_text(),a.pdcp_reordering_ms))
 if a.ul_lower_band_only: config.write_text(configure_ul_lower_band_only(config.read_text(),True,a.rf_plan))
 if a.ul_prb_profile is not None:
  from ul_prb_profile import configure as configure_ul_prbs
  config.write_text(configure_ul_prbs(config.read_text(),a.ul_prb_profile,a.rf_plan))
 if a.ul_transform_precoding:
  from ul_waveform_profile import configure as configure_waveform
  config.write_text(configure_waveform(config.read_text()))
 if a.uess_al2_candidates is not None:
  from pdcch_candidate_profile import configure as configure_candidates
  config.write_text(configure_candidates(config.read_text(),a.uess_al2_candidates))
 elif a.so101_control_al4:
  from pdcch_candidate_profile import configure as configure_candidates
  config.write_text(configure_candidates(config.read_text(),4))
 if a.tdd_profile is not None:
  from nr_tdd_profile import configure as configure_tdd
  config.write_text(configure_tdd(config.read_text(),a.tdd_profile))
 if a.gnb_ldpc_iterations is not None:
  from gnb_ul_outcome_diag import configure_gnb_ldpc_iterations
  config.write_text(configure_gnb_ldpc_iterations(config.read_text(),a.gnb_ldpc_iterations))
 if a.ul_bler_target_lower is not None:
  from gnb_ul_outcome_diag import configure_ul_bler_target_lower
  config.write_text(configure_ul_bler_target_lower(config.read_text(),a.ul_bler_target_lower))
 if a.force_ul_64qam:
  from ul_mcs_table_guard import configure as configure_ul_table
  config.write_text(configure_ul_table(config.read_text(),True))
 if a.gnb_rx_control_value is not None:
  assert not a.gnb_reference and a.driver=='rebuilt'
  text=config.read_text();pattern=r'(?m)^(\s*max_rxgain\s*=\s*)0(\s*;)'
  text,count=re.subn(pattern,lambda m:m[1]+str(a.gnb_rx_control_value)+m[2],text);assert count==1
  assert re.search(r'(?m)^\s*att_rx\s*=\s*0\s*;',text)
  config.write_text(text)
 if a.gnb_ru_cpus:
  text=config.read_text()
  assert 'ru_thread_core = 8;' in text
  config.write_text(text.replace('ru_thread_core = 8;', 'ru_thread_core = 8;\nnum_tp_cores = 2;\ntp_cores = [2,6];',1))
 if a.so101_ul_mcs_range:
  data=config.read_bytes()
  if hashlib.sha256(data).hexdigest()!='2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7':
   raise ValueError('SO101 adaptive UL range requires exact audited parent config')
  data=data.replace(b'  ul_max_mcs                  = 28;',b'  ul_min_mcs = 6;\n  ul_max_mcs = 18;')
  if hashlib.sha256(data).hexdigest()!='c94a4d48ebdab8c0490632393d472be526f59e49a97523a36040baa1be0ad538':
   raise ValueError('SO101 adaptive UL range config digest mismatch')
  config.write_bytes(data)
 if a.so101_control_al4:
  assert a.role=='gnb' and a.uess_al2_candidates is None and a.gnb_ul_outcome_diag
  raw=config.read_bytes();parent=hashlib.sha256(raw).hexdigest();registered={'2ea5ef4e63ed62ba13e3bc7b8d672a8ed1e0de61dc4a653179bc8946d39816d7': '12876bec055a7dd54c277ca43c01c11edb4a4dc501fe8a85cb6c7662f3d323b7', 'c94a4d48ebdab8c0490632393d472be526f59e49a97523a36040baa1be0ad538': '11d79e7b568fb4f69dd841d16effa012ed1ab9244bfe93006e49e50b4d0b95ec'}
  assert parent in registered and raw.count(b'uess_agg_levels = [0, 4, 0, 0, 0];')==1
  changed=raw.replace(b'uess_agg_levels = [0, 4, 0, 0, 0];',b'uess_agg_levels = [0, 0, 4, 0, 0];')
  assert hashlib.sha256(changed).hexdigest()==registered[parent]
  config.write_bytes(changed)
 if a.so101_idle_frame:
  assert a.role=='gnb' and a.so101_control_al4 and a.so101_ul_mcs_range
  raw=config.read_bytes()
  assert hashlib.sha256(raw).hexdigest()=='11d79e7b568fb4f69dd841d16effa012ed1ab9244bfe93006e49e50b4d0b95ec' and raw.count(b'ulsch_max_frame_inactivity  = 0;')==1
  raw=raw.replace(b'ulsch_max_frame_inactivity  = 0;',b'ulsch_max_frame_inactivity  = 1;')
  assert hashlib.sha256(raw).hexdigest()=='f6aef7a4c998a0e89378ed922bfd4d64e6f5fdc5e7f4c4058b3c9a0728737750'
  config.write_bytes(raw)
 if a.so101_two_al8:
  assert a.role=='gnb' and a.so101_idle_frame
  raw=config.read_bytes()
  assert hashlib.sha256(raw).hexdigest()=='f6aef7a4c998a0e89378ed922bfd4d64e6f5fdc5e7f4c4058b3c9a0728737750' and raw.count(b'uess_agg_levels = [0, 0, 4, 0, 0];')==1
  raw=raw.replace(b'uess_agg_levels = [0, 0, 4, 0, 0];',b'uess_agg_levels = [0, 0, 0, 2, 0];')
  assert hashlib.sha256(raw).hexdigest()=='7482ebc486959f0b9857c65d0a0ed3b2eaf1406fbd4008102a8e953c1d4238bb'
  if a.cots_pusch_snr_x10 is not None:
   # Lower the per-RB PUSCH target to leave room for wider grants within the UE power budget.
   targets={
    160:'5be872e28698eca426726c397ed8c02565e97ed5020e17724c383bb221c659a8',
    170:'22b9cf9398368e7c65d493af366d1597683192d984494fd68e305b9b2a5f65ea',
    180:'ef74f1d9cb07a8b3b2e6e01e681420a9a082080a2193932c6bb9c6b085df2028',
    200:'0295c3a2468a437516a32290f79d0b903fb245efbdf64ca6e67a229cf0c5b4cf',
   }
   old=b'pusch_TargetSNRx10          = 300;'
   assert raw.count(old)==1
   raw=raw.replace(old,old.replace(b'300',str(a.cots_pusch_snr_x10).encode()))
   assert hashlib.sha256(raw).hexdigest()==targets[a.cots_pusch_snr_x10]
   cots_config_sha=targets[a.cots_pusch_snr_x10]
   if a.min_rxtxtime==6:
    assert a.cots_pusch_snr_x10==170 and raw.count(b'min_rxtxtime = 8;')==1
    raw=raw.replace(b'min_rxtxtime = 8;',b'min_rxtxtime = 6;')
    cots_config_sha='431080685250860e52246843f9701c72acd250692cf32c1004f1520c26c729b9'
    assert hashlib.sha256(raw).hexdigest()==cots_config_sha
   if a.cots_dual_profile:
    raw,cots_config_sha,dual_opts=dual_cots_config(raw,a.cots_dual_profile)
  config.write_bytes(raw)
 args=['-O',str(config),
       '--thread-pool',('2,6,14' if a.pcore_workers else ('14,3' if a.gnb_tpool_split else '14,15'))]
 cpus='8-15'
else:
 exe=build/'nr-uesoftmodem'
 config=Path('/opt/oranlab/private/nrue-ota.conf')
 channel=values(a.rf_plan)
 args=['-O','/opt/oranlab/private/nrue-ota.conf','-C',str(channel['nominal_hz']),'-r',str(channel['prbs']),
       '--numerology','1','--band','78','--ssb',str(channel['ssb_start_subcarrier']),
       '--ue-rxgain',str(a.rxgain),'--ue-txgain',str(a.txgain),'--ue-fo-compensation',
       '--ue-nb-ant-tx','1','--ue-nb-ant-rx','1','--num-ul-actors','2','--num-dl-actors','4',
       '--thread-pool',({'e4':'6,8,10,13','e6':'6,8,10,13,14,15'}[a.ue_worker_profile] if a.ue_worker_profile else ('0,6,8,10' if a.pcore_workers else ('6,8,10' if a.ue_wide_cpus else '8,10'))),'--uecap_file',str(root/'ran/targets/PROJECTS/GENERIC-NR-5GC/CONF/uecap_ports1.xml')]
 cpus='0-1,6-11' if a.pcore_workers else '6-11'
if a.oai_timing:
 assert a.role=='gnb'
 args+=['-q']
if not a.burst_tx: args+=['--continuous-tx']
if a.role=='ue' and a.cont_fo_comp: args+=['--cont-fo-comp',str(a.cont_fo_comp)]
if a.ue_freeze_frequency_loop:
 assert a.role=='ue' and a.ue_fo_phase_continuous and a.ue_prach_linear_amp is not None and a.cont_fo_comp==1
 args+=['--freq-sync-P','0','--freq-sync-I','0']
if a.role=='ue' and a.ue_ldpc_iterations is not None: args+=['--max-ldpc-iterations',str(a.ue_ldpc_iterations)]
if a.role=='ue' and a.ue_chest_freq is not None: args+=['--chest-freq',str(a.ue_chest_freq)]
if a.role=='gnb' and a.gnb_chest_freq is not None: args+=['--chest-freq',str(a.gnb_chest_freq)]
if a.role=='ue' and a.pdcp_reordering_ms is not None: args+=ue_pdcp_verification_args(a.pdcp_reordering_ms)
args+=['--loader.oai_device.shlibpath',str(loader_dir)]
command=['taskset','-c',cpus,str(exe),*args]
llr_binding=None
if a.ue_private_llr_capture:
 from private_llr_runtime import activate as activate_llr
 llr_binding=activate_llr(root,work,a,env)
capture_binding=None
if a.prach_capture:
 from prach_capture import activate
 capture_binding=activate(root,work,a,env)
manifest={'role':a.role,'command':command,'env':{k:v for k,v in env.items() if k.startswith('DPDKRF') or k.startswith('OAI_MAC_') or k.startswith('OAI_HARQ_') or k.startswith('OAI_RLC_') or k.startswith('OAI_PRIVATE_LLR_') or k in ('LD_LIBRARY_PATH','OAI_FO_PHASE_CONTINUOUS','OAI_UL_OUTCOME_DIAG')},
 'rf_channel_plan':manifest_binding(a.rf_plan),
 'experiment_options':{'gnb_tpool_split':a.gnb_tpool_split,'mlx5_no_cqe_comp':a.mlx5_no_cqe_comp,'mlx5_safe':a.mlx5_safe,'reference_current_io':a.reference_current_io,'ue_pipeline_variant':a.ue_pipeline_variant,'ue_worker_profile':a.ue_worker_profile,'ue_ldpc_iterations':a.ue_ldpc_iterations,'dl_max_mcs':a.dl_max_mcs},
 'started_unix':time.time(),'maximum_seconds':a.seconds if owner_poll is None else None,'source_head':subprocess.check_output(['git','-C',str(root/'ran'),'rev-parse','HEAD'],text=True).strip(),
 'source_status':subprocess.check_output(['git','-C',str(root/'ran'),'status','--porcelain'],text=True),
 'files':{str(x):hashlib.sha256(x.read_bytes()).hexdigest() for x in [exe,loader_dir/'liboai_dpdkrfdevif.so',driverdir/'libdpdkrf.so',config]}}
if a.ue_freeze_frequency_loop:
 manifest['experiment_options']['ue_freeze_frequency_loop']=True
 manifest['frequency_loop_diagnostic']={'P':0.0,'I':0.0,'initial_correction_retained':True,'scope':'Native receiver algorithm experiment; not a calibrated residual CFO proof'}
 for name,digest in {'executables/nr-uesoftmodem.h': '2f21ecb0cfc34012c05d338206f9e40ef89f833a4fd6a8076f7ab63095c84325', 'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c': '39c2f91ff114d80198ad53cd67f3b54bb9d68d483948da4b25eb3fffe261c744'}.items():
  source=root/'ran'/name;assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
  manifest['files'][str(source)]=digest
if a.gnb_rx_control_value is not None:
 assert a.role=='gnb'
 manifest['experiment_options']['gnb_rx_control_value']=a.gnb_rx_control_value
if a.so101_idle_frame:
 assert a.role=='gnb'
 manifest['experiment_options']['so101_idle_frames']=1
if a.so101_control_al4:
 assert a.role=='gnb'
 manifest['experiment_options']['so101_uess_candidates']=[0,0,0,2,0] if a.so101_two_al8 else [0,0,4,0,0]
if a.so101_ul_mcs_range:
 assert a.role=='gnb'
 manifest['experiment_options']['so101_ul_mcs_range']=[6,18]
bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)
if a.cots_pusch_snr_x10 is not None:
 assert manifest['files'][str(config)]==cots_config_sha
 manifest['experiment_options']['cots_min_rxtxtime']=a.min_rxtxtime
 manifest['experiment_options']['cots_pusch_snr_x10']=a.cots_pusch_snr_x10
 if a.cots_dual_profile:manifest['experiment_options'].update(dual_opts)
if a.ue_tx_observer:
 from ue_tx_observer import bind as bind_tx_observer
 manifest['ue_tx_observer']=bind_tx_observer(root,work,manifest)
if a.ul_prb_profile is not None:
 from ul_prb_profile import bind as bind_ul_prbs
 bind_ul_prbs(manifest,config,a.ul_prb_profile,a.rf_plan)
if a.gnb_ldpc_iterations is not None:
 from gnb_ul_outcome_diag import bind_gnb_ldpc_iterations
 bind_gnb_ldpc_iterations(manifest,config,a.gnb_ldpc_iterations)
if a.gnb_ul_outcome_diag:
 from gnb_ul_outcome_diag import launch_binding as ul_outcome_binding
 manifest['experiment_options']['gnb_ul_outcome_diag']=True
 manifest['gnb_ul_outcome_diag']=ul_outcome_binding(root,work,manifest)
if a.ul_bler_target_lower is not None:
 from gnb_ul_outcome_diag import bind_ul_bler_target_lower
 bind_ul_bler_target_lower(manifest,config,a.ul_bler_target_lower)
if capture_binding:
 manifest['prach_capture']=capture_binding
 manifest['experiment_options']['prach_capture']=True
if llr_binding:
 from private_llr_runtime import launch_binding as llr_launch_binding
 manifest['experiment_options']['ue_private_llr_capture']=True
 manifest['private_llr_capture']=llr_launch_binding(root,work,manifest,llr_binding)
if rlc_stage_path:
 manifest['experiment_options'].update(gnb_rlc_poll_stage=a.gnb_rlc_poll_stage,gnb_rlc_poll_highest=a.gnb_rlc_poll_highest)
if a.verify_gnb_rx_burst:
 assert a.role=='gnb'
 from verify_gnb_rx_burst import launch_binding as burst_binding,process_binding as burst_process_binding
 manifest['gnb_rx_burst']=burst_binding(root,work,manifest,a.rx_burst_limit)
 manifest['experiment_options']['gnb_rx_burst_limit']=a.rx_burst_limit
if a.role=='ue':
 security_helper=root/'scripts/ue_security_observation.py'
 manifest['files'][str(security_helper)]=hashlib.sha256(security_helper.read_bytes()).hexdigest()
if a.ue_software_fo:
 from ue_software_fo import launch_binding,process_binding
 manifest['experiment_options']['ue_software_fo']=True
 manifest['ue_software_fo']=launch_binding(root,work,manifest)
if a.ue_sync_iq_gain2:
 from ue_sync_iq_gain import launch_binding as sync_gain_binding
 manifest['experiment_options']['ue_sync_iq_gain2']=True
 manifest['ue_sync_iq_gain']=sync_gain_binding(root,work,manifest)
if a.ue_prach_linear_amp is not None:
 from ue_prach_linear_amp import launch_binding as prach_amp_binding
 manifest['experiment_options']['ue_prach_linear_amp']=a.ue_prach_linear_amp
 manifest['ue_prach_linear_amp']=prach_amp_binding(root,work,manifest)
if a.ue_fo_phase_continuous:
 from ue_fo_phase_continuous import launch_binding as fo_phase_binding
 manifest['experiment_options']['ue_fo_phase_continuous']=True
 manifest['ue_fo_phase_continuous']=fo_phase_binding(root,work,manifest)
if a.ue_ldpc_input_shift is not None:
 manifest['experiment_options']['ue_ldpc_input_shift']=a.ue_ldpc_input_shift
 manifest['files'][str(build/'libldpc.so')]=hashlib.sha256((build/'libldpc.so').read_bytes()).hexdigest()
if a.ue_chest_freq is not None:
 manifest['experiment_options']['ue_chest_freq']=a.ue_chest_freq
if a.ul_transform_precoding:
 manifest['experiment_options']['ul_transform_precoding']=True
if a.uess_al2_candidates is not None:
 from pdcch_candidate_profile import bind as bind_candidates
 bind_candidates(root,manifest,config,a.uess_al2_candidates)
 manifest['experiment_options']['uess_al2_candidates']=a.uess_al2_candidates
if a.gnb_chest_freq is not None:
 manifest['experiment_options']['gnb_chest_freq']=a.gnb_chest_freq
if a.pdcp_reordering_ms is not None:
 manifest['experiment_options']['pdcp_reordering_ms']=a.pdcp_reordering_ms
 manifest['pdcp_verification']={'case':a.name,'expected_ms':a.pdcp_reordering_ms,
  'log_path':str(work/'radio.log'),'helper_sha256':hashlib.sha256(Path(__file__).with_name('pdcp_reordering_config.py').read_bytes()).hexdigest()}
if a.reference_current_io:
 assert manifest['files'][str(adapter)]==expected_adapter_sha256, 'Overlay changed during launch preparation'
 manifest['radio_loader']={'mode':'reference-current-io','directory':str(loader_dir),
  'adapter':str(adapter),'adapter_sha256':expected_adapter_sha256,'alias':str(alias),
  'reference_library_directory':str(build),'driver_directory':str(driverdir),
  'reference_original_adapter':str(build/'liboai_dpdkrfdevif.so'),
  'reference_original_adapter_sha256':hashlib.sha256((build/'liboai_dpdkrfdevif.so').read_bytes()).hexdigest()}
if reference_v2:
 manifest['reference_reliable_v2']={k:v for k,v in reference_v2.items() if k!='dpdk_dependencies'}
 manifest['reference_reliable_v2'].update(case=a.name,runtime_verified=False)
 manifest['experiment_options']['reference_reliable_v2']=True
 manifest['radio_loader']={'mode':'reference-reliable-v2','directory':str(loader_dir),'adapter':str(adapter),
  'adapter_sha256':reference_v2['adapter_sha256'],'reference_library_directory':str(build),
  'driver_directory':str(driverdir),'registration_sha256':reference_v2['registration_sha256']}
cache=Path(pipeline_variant['saved_cache_path']) if pipeline_variant else build/'CMakeCache.txt'
if pipeline_variant:
 assert verified_ue_pipeline_variant(root,a.ue_pipeline_variant)==pipeline_variant, 'Variant changed during launch preparation'
 manifest['ue_pipeline_variant']=dict(pipeline_variant,runtime_verified=False)
 manifest['build_settings']=pipeline_variant['build_settings']
 manifest['source_head']=pipeline_variant['source_head']
 manifest['source_status']='Independent pipeline5 build; source provenance is bound to the recorded source snapshot'
 manifest['radio_loader']={'mode':'ue-pipeline-variant','directory':str(loader_dir),
  'driver_directory':str(driverdir),'actual_binary_pipeline_slots':5,
  'saved_build_cache':str(cache),'saved_build_cache_sha256':pipeline_variant['saved_cache_sha256']}
elif cache.exists():
 manifest['build_settings']=[line for line in cache.read_text().splitlines() if line.startswith(('NRUE_RX_TO_TX_SLOTS:','AVX512:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:'))]
if a.ue_reference:
 manifest['source_head']=json.loads((build/'source_manifest.json').read_text())['source_head']
 manifest['source_status']='reference build; see reference_source_manifest'
 manifest['reference_source_manifest']=json.loads((build/'source_manifest.json').read_text())
if a.gnb_reference:
 manifest['source_head']=subprocess.check_output(['git','-C',str(root/'reference-gnb'),'rev-parse','HEAD'],text=True).strip()
 manifest['source_status']=subprocess.check_output(['git','-C',str(root/'reference-gnb'),'status','--porcelain'],text=True)
 manifest['reference_source_manifest']=json.loads((root/'evidence/reference-gnb-source-manifest.json').read_text())
if a.tdd_profile is not None:
 assert a.force_ul_64qam
 if a.role=='gnb': assert a.gnb_ul_outcome_diag
 from nr_tdd_profile import binding as tdd_binding
 manifest['tdd_profile']=tdd_binding(a.tdd_profile)
if a.force_ul_64qam:
 from ul_mcs_table_guard import bind as ul_table_binding
 manifest['experiment_options']['force_ul_64qam']=True
 manifest['ul_mcs_table']=ul_table_binding(root,work,manifest)
(work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
stop=False
def stopping(*unused):
 global stop
 stop=True
signal.signal(signal.SIGTERM,stopping)
signal.signal(signal.SIGINT,stopping)
proc=None
start=time.monotonic()
rt_budget=Path('/proc/sys/kernel/sched_rt_runtime_us')
old_rt=rt_budget.read_text()
governors={}
for cpu in (range(2,16) if a.role=='gnb' else ((0,1,2,3,4,6,7,8,9,10,11,12) if a.pcore_workers else (2,4,6,7,8,9,10,11,12))):
 g=Path('/sys/devices/system/cpu')/f'cpu{cpu}/cpufreq/scaling_governor'
 if g.exists(): governors[g]=g.read_text()
qos_fd=None
try:
 rt_budget.write_text('-1\n')
 for g in governors: g.write_text('performance\n')
 if Path('/dev/cpu_dma_latency').exists():
  qos_fd=os.open('/dev/cpu_dma_latency',os.O_RDWR)
  os.write(qos_fd,struct.pack('i',0))
 (work/'runtime_tuning.json').write_text(json.dumps({'rt_budget_before':old_rt.strip(),'rt_budget_during':-1,'governors_before':{str(k):v.strip() for k,v in governors.items()}},indent=2)+'\n')
 with (work/'radio.log').open('w') as out:
  proc=subprocess.Popen(command,cwd=work,env=env,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
  (work/'radio.pid').write_text(str(proc.pid))
  (work/'supervisor.pid').write_text(str(os.getpid()))
  if a.verify_gnb_rx_burst:
   manifest['gnb_rx_burst'].update(burst_process_binding(proc.pid,out))
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  if rlc_stage_path:
   manifest['gnb_rlc_poll']=register_launch(root,work,manifest,proc.pid,a.gnb_rlc_poll_highest,rlc_stage_path)
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  if a.ue_software_fo:
   manifest['ue_software_fo'].update(process_binding(proc.pid,out))
  if a.ue_sync_iq_gain2:
   manifest['ue_sync_iq_gain'].update(process_binding(proc.pid,out))
  if a.ue_prach_linear_amp is not None:
   manifest['ue_prach_linear_amp'].update(process_binding(proc.pid,out))
  if a.ue_fo_phase_continuous:
   manifest['ue_fo_phase_continuous'].update(process_binding(proc.pid,out))
  if a.ue_private_llr_capture:
   manifest['private_llr_capture'].update(process_binding(proc.pid,out))
  if a.ue_software_fo:
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  if a.pdcp_reordering_ms is not None:
   log_info=os.fstat(out.fileno())
   manifest['pdcp_verification'].update({'pid':proc.pid,
    'start_ticks':int((Path('/proc')/str(proc.pid)/'stat').read_text().rsplit(')',1)[1].split()[19]),
    'log_identity':[log_info.st_dev,log_info.st_ino]})
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  if reference_v2:
   manifest['reference_reliable_v2'].update(pid=proc.pid,
    start_ticks=int((Path('/proc')/str(proc.pid)/'stat').read_text().rsplit(')',1)[1].split()[19]))
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
  recorded=False
  harq_stride_verified=not a.harq_link_diag
  rx_thread_pinned=False
  while proc.poll() is None and not stop and (time.monotonic()-start<a.seconds if owner_poll is None else not owner_poll.poll(0)):
   if not harq_stride_verified:
    from verify_harq_stride import verify as verify_harq_stride
    with (work/'radio.log').open('rb') as trace_prefix:
     harq_check=verify_harq_stride(trace_prefix.read(262144).decode(errors='replace'),a.role,a.harq_link_stride,allow_legacy128=bool(pipeline_variant))
    assert not harq_check['errors'],harq_check
    if harq_check['verified']:
     manifest['harq_sampling_verified']=dict(harq_check,verified_unix=time.time())
     (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
     harq_stride_verified=True
    else: assert time.monotonic()-start<10,harq_check
   if a.role=='ue' and (a.ue_wide_cpus or a.pcore_workers) and not rx_thread_pinned:
    for task in (Path('/proc')/str(proc.pid)/'task').iterdir():
     try:
      if (task/'comm').read_text().strip()=='UEthread_0':
       tid=int(task.name)
       before=sorted(os.sched_getaffinity(tid))
       os.sched_setaffinity(tid,{3})
       (work/'rx_thread_pin.json').write_text(json.dumps({'pid':proc.pid,'tid':tid,'before':before,'after':[3],'profile':'UE Tpool'+args[args.index('--thread-pool')+1]+'; RX3'},indent=2)+'\n')
       rx_thread_pinned=True
     except (FileNotFoundError,ProcessLookupError): pass
   if not recorded and time.monotonic()-start>12:
    maps=Path('/proc')/str(proc.pid)/'maps'
    map_text=maps.read_text()
    libraries=sorted(set(line.split()[-1] for line in map_text.splitlines() if '/' in line and any(z in line for z in ('dpdkrf','librte_','libmlx5','libibverbs','libldpc','libdfts'))))
    if a.prach_capture:
     from prach_capture import verify_runtime
     manifest['prach_capture'].update(verify_runtime(root,work,manifest,proc.pid))
    if pipeline_variant:
     assert verified_ue_pipeline_variant(root,a.ue_pipeline_variant)==pipeline_variant, 'Variant/dependencies changed after launch'
     assert (Path('/proc')/str(proc.pid)/'exe').resolve()==exe
     assert not any('(deleted)' in line and str(build) in line for line in map_text.splitlines())
     actual_maps={str(Path(line.split()[-1]).resolve()) for line in map_text.splitlines() if line.split()[-1].startswith('/')}
     assert set(pipeline_variant['expected_package_maps'])<=actual_maps, 'A recorded PHY/adapter library was not loaded from the variant package'
     assert not any(Path(x).is_relative_to(root/'ran/build-dpdkrf') for x in actual_maps), 'Main-build library leaked into variant runtime'
     assert str((driverdir/'libdpdkrf.so').resolve()) in actual_maps, 'Rebuilt transport was not loaded'
     external_resolved={str(Path(x).resolve()) for x in pipeline_variant['external_dependencies']}
     actual_transport={x for x in actual_maps if Path(x).name.startswith('librte_') or Path(x).name=='libdpdkrf.so'}
     assert actual_transport<=external_resolved, 'Unrecorded DPDK/transport dependency loaded'
     assert any(Path(x).name.startswith('librte_eal.so') and Path(x).is_relative_to(root/'deps-haswell/lib') for x in actual_maps), 'Haswell EAL was not loaded'
     libraries=sorted(set(libraries)|{x for x in actual_maps if Path(x).parent==build and '.so' in Path(x).name})
     manifest['ue_pipeline_variant']['runtime_verified']=True
     manifest['ue_pipeline_variant']['runtime_verified_unix']=time.time()
    if reference_v2:
     proof=verify_live(root,work,manifest,require_runtime=False)
     manifest['reference_reliable_v2'].update(runtime_verified=True,runtime_proof=proof)
    manifest['mapped_libraries']={f:hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in libraries if Path(f).is_file()}
    (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    recorded=True
   time.sleep(.5)
finally:
 if proc and proc.poll() is None:
  for sig,delay in [(signal.SIGINT,8),(signal.SIGTERM,3),(signal.SIGKILL,3)]:
   try:
    os.killpg(proc.pid,sig)
    proc.wait(timeout=delay)
    break
   except ProcessLookupError: break
   except subprocess.TimeoutExpired: pass
 rt_budget.write_text(old_rt)
 for g,value in governors.items(): g.write_text(value)
 if qos_fd is not None: os.close(qos_fd)
 if owner_poll is not None and owner_poll.poll(0) and (work/'upf-buffer.json').exists():
  restore=subprocess.run(['python3','-I','/home/yuzhuo/fix_oran/so101_on_dpdkrf_20261119/scripts/so101_upf_buffer.py','--restore','--state',str(work/'upf-buffer.json')],capture_output=True,text=True,timeout=30)
  (work/'bench-orphan-upf-restore.json').write_text(json.dumps({'exit':restore.returncode,'stdout':restore.stdout,'stderr':restore.stderr}))
 result={'exit':proc.returncode if proc else None,'elapsed':time.monotonic()-start,'external_stop':stop,'no_restart':True}
 (work/'session.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result),flush=True)
