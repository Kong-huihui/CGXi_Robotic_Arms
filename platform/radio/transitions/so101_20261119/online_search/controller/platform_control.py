# REFERENCE_RELIABLE_V2_REGISTERED
"""Direct Windows-to-host control for the isolated radio migration."""
import argparse,json,re,shlex,time
from remote_ops import run
from rf_channel_plan import NAME,NAMES,values
ROOTS={'gnb':'/home/yuzhuo/fix_oran/hardware_migration_20261113','ue':'/home/kong/fix_oran/hardware_migration_20261113'}
def call(role,cmd,timeout=30):
 r=run(role,cmd,timeout)
 if r.get('exit')!=0: raise RuntimeError(str(r))
 return r['stdout']

def startup_exited(role,root,name):
 # A launcher can fail before creating session.json (e.g. configuration guard).
 # Such a failure must not become an apparent ninety-second radio timeout.
 log=shlex.quote(root+'/private/'+name+'-launch.log')
 session=shlex.quote(root+'/private/'+name+'/session.json')
 return bool(call(role,f"if sudo -n test -f {session} || sudo -n grep -q -E '^Traceback \\(most recent call last\\):|^radio_session.py: error:' {log}; then echo EXITED; fi").strip())

def pdcp_gate_code(role,name,milliseconds):
 """Read only this live case; save sanitized timer verification, never ASN.1."""
 assert role in ROOTS and re.fullmatch('[A-Za-z0-9_-]+',name)
 assert type(milliseconds)==int and milliseconds in (100,200)
 code='''from pathlib import Path
import hashlib,json,os,stat,sys,time
root=Path(ROOT_VALUE)
role=ROLE_VALUE
case=CASE_VALUE
expected=MS_VALUE
work=root/'private'/case
assert work.resolve()==work and not work.is_symlink(), 'Unexpected PDCP case directory'
manifest=json.loads((work/'manifest.json').read_text())
assert manifest['role']==role, 'PDCP manifest role mismatch'
binding=manifest['pdcp_verification']
assert binding['case']==case and binding['expected_ms']==expected, 'PDCP case or timer mismatch'
helper=root/'scripts/pdcp_reordering_config.py'
assert hashlib.sha256(helper.read_bytes()).hexdigest()==binding['helper_sha256'], 'PDCP helper changed since launch'
sys.path.insert(0,str(root/'scripts'))
from pdcp_reordering_config import read_pdcp_reordering,verify_ue_pdcp_reordering
pid=int((work/'radio.pid').read_text())
proc=Path('/proc')/str(pid)
def start_ticks():
 return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
assert pid==binding['pid'] and start_ticks()==binding['start_ticks'], 'PDCP radio identity changed'
assert (proc/'cwd').resolve()==work, 'PDCP radio cwd mismatch'
command=manifest['command']
assert command[:2]==['taskset','-c'], 'Unexpected PDCP launch command'
executable=Path(command[3])
assert executable.name==('nr-softmodem' if role=='gnb' else 'nr-uesoftmodem'), 'PDCP radio executable name mismatch'
assert (proc/'exe').resolve()==executable.resolve(), 'PDCP radio executable mismatch'
assert hashlib.sha256(executable.read_bytes()).hexdigest()==manifest['files'][str(executable)], 'PDCP radio executable changed'
actual=(proc/'cmdline').read_bytes().rstrip(bytes([0])).split(bytes([0]))
assert actual==[x.encode() for x in command[3:]], 'PDCP radio arguments differ from manifest'
log=work/'radio.log'
assert binding['log_path']==str(log), 'PDCP log path mismatch'
with log.open('r',errors='replace') as source:
 info=os.fstat(source.fileno())
 assert stat.S_ISREG(info.st_mode) and not log.is_symlink(), 'Unexpected PDCP radio log'
 assert [info.st_dev,info.st_ino]==binding['log_identity'], 'PDCP radio log was replaced'
 for fd in ('1','2'):
  attached=(proc/'fd'/fd).stat()
  assert (attached.st_dev,attached.st_ino)==(info.st_dev,info.st_ino), 'Radio output is not this PDCP log'
 text=source.read() if role=='ue' else ''
if role=='gnb':
 config=work/'run.conf'
 assert command[command.index('-O')+1]==str(config), 'PDCP gNB configuration path mismatch'
 assert hashlib.sha256(config.read_bytes()).hexdigest()==manifest['files'][str(config)], 'PDCP gNB configuration changed'
 observed=read_pdcp_reordering(config.read_text())
 result={'drb':1,'expected_ms':expected,'observed_ms':observed,'state_verified':observed==expected,'status':'configured' if observed==expected else 'configured_timer_mismatch'}
else:
 assert command.count('--log_config.ASN1_debug')==1 and command[command.index('--log_config.ASN1_debug')+1]=='1', 'PDCP receive verification requires ASN1 debug1'
 result=verify_ue_pdcp_reordering(text,expected)
assert start_ticks()==binding['start_ticks'] and (proc/'cwd').resolve()==work, 'PDCP process changed during verification'
result.update({'case':case,'role':role,'pid':pid,'start_ticks':binding['start_ticks'],'log_identity':binding['log_identity'],'log_bytes':info.st_size,'checked_unix':time.time()})
(work/'pdcp-verification.json').write_text(json.dumps(result,indent=2)+'\\n')
print(json.dumps(result),flush=True)
'''
 return (code.replace('ROOT_VALUE',repr(ROOTS[role])).replace('ROLE_VALUE',repr(role))
  .replace('CASE_VALUE',repr(name)).replace('MS_VALUE',repr(milliseconds)))
def stop(role,name):
 code="""from pathlib import Path
import json,os,signal,time
r=Path(ROOT)/'private'/NAME
p=r/'supervisor.pid'
if p.exists():
 pid=int(p.read_text())
 proc=Path('/proc')/str(pid)
 if proc.exists():
  args=(proc/'cmdline').read_bytes().split(bytes([0]))
  assert str(Path(ROOT)/'scripts/radio_session.py').encode() in args and NAME.encode() in args
  os.kill(pid,signal.SIGTERM)
  print('Stop requested for owned session',NAME)
  deadline=time.monotonic()+20
  while proc.exists() and time.monotonic()<deadline:
   time.sleep(.2)
  assert not proc.exists(), 'Owned supervisor still stopping; do not start another session'
  print('Owned supervisor exited',NAME)
radio=r/'radio.pid'
if radio.exists():
 proc=Path('/proc')/radio.read_text().strip()
 if proc.exists():
  expected=[x.encode() for x in json.loads((r/'manifest.json').read_text())['command'][3:]]
  actual=(proc/'cmdline').read_bytes().rstrip(bytes([0])).split(bytes([0]))
  assert actual!=expected or (proc/'cwd').resolve()!=r, 'Owned radio remains after supervisor exit'
""".replace('ROOT',repr(ROOTS[role])).replace('NAME',repr(name))
 return call(role,'sudo -n python3 -c '+shlex.quote(code))
p=argparse.ArgumentParser()
p.add_argument('action',choices=['start','stop','status','logs'])
p.add_argument('name',nargs='?',default='')
p.add_argument('--rf-plan',choices=NAMES,default=NAME)
p.add_argument('--seconds',type=int,default=600)
p.add_argument('--security',choices=['nea0','nea2'],default='nea2')
p.add_argument('--driver',choices=['installed','rebuilt'],default='installed')
p.add_argument('--ue-driver',choices=['installed','rebuilt'])
p.add_argument('--ue-control-reliable',action='store_true',help='Require verified UE hardware state before measurement; own UE rebuilt driver only')
p.add_argument('--ue-pipeline-variant',metavar='NAME',help='Verified independent UE pipeline5; requires reliable control, rebuilt Haswell driver and min-rxtxtime8')
p.add_argument('--ue-ldpc-iterations',type=int,choices=[8,12,16],help='Explicit owned UE decoder iteration limit')
p.add_argument('--ue-ldpc-input-shift',type=int,choices=[0,1],help='Verified optional private decoder input scaling; owned main UE only')
p.add_argument('--ue-chest-freq',type=int,choices=[0,1],help='Optional owned UE channel estimation: 0 interpolation (native default), 1 per-PRB average')
p.add_argument('--ue-worker-profile',choices=['e4','e6'],help='Add E-core workers; preserve actor CPUs6-11')
p.add_argument('--ue-aligned-tx-layout',action='store_true',help='Paired UE TX ring coordinates; requires verified control and rebuilt own UE driver')
p.add_argument('--iq-diagnostics',action='store_true')
p.add_argument('--prach-capture',action='store_true')
mlx5_options=p.add_mutually_exclusive_group()
mlx5_options.add_argument('--mlx5-safe',action='store_true')
mlx5_options.add_argument('--mlx5-no-cqe-comp',action='store_true',help='gNB only: disable RX CQE compression, preserving other mlx5 defaults')
p.add_argument('--packet-lead',type=int,default=64)
p.add_argument('--tx-backoff',type=int,default=36)
p.add_argument('--rx-shift',type=int,default=0)
p.add_argument('--rx-headroom',action='store_true')
p.add_argument('--rx-after-sync-shift',type=int,choices=range(5))
p.add_argument('--dl-min-mcs',type=int,default=0)
p.add_argument('--so101-ul-mcs-range',action='store_true',help='Use the SO101 X310 adaptive UL MCS range on the sealed latency profile')
p.add_argument('--so101-control-al4',action='store_true')
p.add_argument('--so101-idle-frame',action='store_true')
p.add_argument('--so101-two-al8',action='store_true')
p.add_argument('--dl-max-mcs',type=int,choices=range(29),help='Optional owned gNB DL MCS ceiling; default config unchanged')
p.add_argument('--ul-lower-band-only',action='store_true',help='Diagnostic273PRB scheduler exclusion: prefer UL0..134 while retaining RB272 for PUCCH; full BWP/PRACH/HARQ unchanged')
p.add_argument('--ul-prb-profile',choices=['low145','low160','low200','low220','full273'],help='Explicit native UL resource-mask trial within273PRB BWP')
p.add_argument('--ue-tx-observer',action='store_true',help='Pinned passive TX counters with explicit bounded amplitude selection')
p.add_argument('--ue-tx-linear-factor',type=int,choices=[4,8,16],help='Bounded UE digital TX factor; requires observer')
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
p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200],help='Explicit DRB reordering timer and verified UE receive ASN.1; omitted leaves baseline unchanged')
p.add_argument('--min-rxtxtime',type=int,choices=[4,6,8],default=6)
p.add_argument('--rxgain',type=int,default=30)
p.add_argument('--ue-reference',action='store_true')
p.add_argument('--reference-reliable-v2',action='store_true',help='Registered reference UE v2 adapter with current verified hardware control')
p.add_argument('--gnb-reference',action='store_true')
p.add_argument('--reference-current-io',action='store_true',help='Forward current-I/O overlay only to the selected reference role(s)')
p.add_argument('--burst-tx',action='store_true')
p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)
p.add_argument('--ue-software-fo',action='store_true',help='Controlled own-main software FO1; requires cont-fo-comp1 and fixed RX1')
p.add_argument('--ue-sync-iq-gain2',action='store_true',help='Registered synchronization-private-copy x2 candidate')
p.add_argument('--ue-sync-iq-gain4',action='store_true',help='Registered sync-private x4; business RX1 unchanged')
p.add_argument('--ue-prach-linear-amp',type=int,choices=[32,64,128])
p.add_argument('--ue-fo-phase-continuous',action='store_true')
p.add_argument('--ue-private-llr-capture',action='store_true')
p.add_argument('--ue-wide-cpus',action='store_true')
p.add_argument('--gnb-ru-cpus',action='store_true')
p.add_argument('--gnb-tpool-split',action='store_true',help='Owned gNB only: keep two workers, move second from CPU15 to CPU3')
p.add_argument('--force-dl-64qam',action='store_true')
p.add_argument('--tx-generation-diag',action='store_true')
p.add_argument('--poll-diag',action='store_true')
p.add_argument('--quiet-hotpath',action='store_true')
p.add_argument('--siso-copy-mode',choices=['off','rx-skip','tx-zero','both'],default='off')
p.add_argument('--gnb-reuse-rx-mbuf',action='store_true',help='Experimental gNB DATA buffer reuse; requires rebuilt Haswell SISO-both driver and first-packet proof')
p.add_argument('--gnb-tx-zero-cache',action='store_true',help='Experimental unused-bank zero cache; requires actual first cache-hit proof')
p.add_argument('--gnb-rlc-poll-stage',help='Registered gNB RLC build stage name; verifies explicit ON or OFF mode')
p.add_argument('--gnb-rlc-poll-highest',action='store_true',help='Process-wide gNB AM highest-wait-SN poll strategy, including SRBs')
p.add_argument('--rx-burst-limit',type=int,choices=[8,16,32,64],default=64)
p.add_argument('--verify-gnb-rx-burst',action='store_true')
p.add_argument('--dpdk-haswell',action='store_true')
p.add_argument('--pcore-workers',action='store_true')
p.add_argument('--oai-timing',action='store_true')
p.add_argument('--mac-lock-diag',action='store_true')
p.add_argument('--mac-rate-diag',action='store_true')
p.add_argument('--harq-link-diag',action='store_true',help='Sparse HARQ metadata trace on both owned stacks')
p.add_argument('--harq-link-stride',type=int,choices=[31,128],default=128,help='HARQ feedback-frame sampling stride;31 requires diagnostics and main binaries')
p.add_argument('--ue-rx-generation-diag',action='store_true')
p.add_argument('--attach-wait',type=int,default=60)
a=p.parse_args()
if a.reference_reliable_v2:
 from reference_reliable_v2 import validate_cli
 validate_cli(a,platform=True)

if a.ue_software_fo:
 from ue_software_fo import validate_cli
 validate_cli(a,platform=True)
assert not (a.ue_sync_iq_gain2 and a.ue_sync_iq_gain4),'Select one sync gain'
if (a.ue_sync_iq_gain2 or getattr(a,'ue_sync_iq_gain4',False)):
 from ue_sync_iq_gain import validate_cli as validate_sync_gain_cli
 validate_sync_gain_cli(a,platform=True)
if a.ue_prach_linear_amp is not None:
 from ue_prach_linear_amp import validate_cli as validate_prach_amp_cli
 validate_prach_amp_cli(a,platform=True)
if a.ue_fo_phase_continuous:
 from ue_fo_phase_continuous import validate_cli as validate_fo_phase_cli
 validate_fo_phase_cli(a,platform=True)
if a.ue_private_llr_capture:
 from private_llr_runtime import validate_cli as validate_llr_cli
 validate_llr_cli(a,platform=True)
if a.ue_control_reliable:
 assert (a.ue_driver or a.driver)=='rebuilt' and (not a.ue_reference or a.reference_reliable_v2) and (not a.cont_fo_comp or a.ue_software_fo), 'Reliable UE control currently requires own UE, rebuilt driver and hardware frequency correction'
if a.ue_aligned_tx_layout: assert a.ue_control_reliable and (not a.ue_reference or a.reference_reliable_v2)
if a.ue_ldpc_iterations is not None: assert a.ue_control_reliable and not a.ue_reference
if a.ue_ldpc_input_shift is not None: assert a.ue_control_reliable and not a.ue_reference and not a.ue_pipeline_variant
if a.ue_chest_freq is not None:
 assert a.ue_control_reliable and (a.ue_sync_iq_gain2 or getattr(a,'ue_sync_iq_gain4',False)) and a.ue_prach_linear_amp is not None
 assert not a.ue_reference and not a.gnb_reference and not a.ue_pipeline_variant and not a.reference_current_io
 assert a.dpdk_haswell and (getattr(a,'ue_driver',None) or a.driver)=='rebuilt'
if a.ue_worker_profile: assert a.ue_control_reliable and a.ue_wide_cpus and not a.pcore_workers and (not a.ue_reference or a.reference_reliable_v2)
if a.ue_pipeline_variant:
 assert re.fullmatch('[A-Za-z0-9_-]+',a.ue_pipeline_variant)
 assert a.ue_control_reliable and a.dpdk_haswell and (a.ue_driver or a.driver)=='rebuilt' and a.min_rxtxtime==8
 assert not a.ue_reference and not a.gnb_reference and not a.reference_current_io, 'Pipeline variant excludes reference stacks'
if a.harq_link_diag: assert a.ue_control_reliable and not a.ue_reference and not a.gnb_reference
if a.harq_link_stride!=128: assert a.harq_link_diag and not a.ue_pipeline_variant, 'Stride31 requires diagnostics and excludes the old pipeline variant'
if a.gnb_tpool_split: assert not a.pcore_workers and not a.gnb_reference, 'Split profile requires the owned two-worker gNB'
if a.gnb_reuse_rx_mbuf: assert not a.gnb_reference and a.driver=='rebuilt' and a.dpdk_haswell and a.siso_copy_mode=='both'
if a.gnb_tx_zero_cache: assert not a.gnb_reference and not a.gnb_reuse_rx_mbuf and a.driver=='rebuilt' and a.dpdk_haswell and a.siso_copy_mode=='both'
if a.gnb_rlc_poll_highest: assert a.gnb_rlc_poll_stage, 'RLC strategy requires a registered build stage'
if a.gnb_rlc_poll_stage is not None:
 assert re.fullmatch('rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.gnb_rlc_poll_stage)
 assert not a.gnb_reference and not a.ue_reference and not a.ue_pipeline_variant
if a.dl_max_mcs is not None: assert not a.gnb_reference and a.dl_min_mcs<=a.dl_max_mcs
if a.force_ul_64qam:
 assert not (a.gnb_reference or a.ue_reference or a.reference_current_io or a.prach_capture or a.ue_private_llr_capture or a.iq_diagnostics), 'UL table test excludes reference and capture modes'
 assert a.pdcp_reordering_ms in (100,200), 'Received full ASN.1 proof requires current PDCP verification logging'
 assert a.gnb_ul_outcome_diag and a.ue_prach_linear_amp is not None and (a.ue_sync_iq_gain2 or getattr(a,'ue_sync_iq_gain4',False))
if a.ul_bler_target_lower is not None:
 assert a.gnb_ul_outcome_diag, 'UL BLER comparison requires the registered UL diagnostic'
if a.gnb_ldpc_iterations is not None:
 assert a.gnb_ul_outcome_diag, 'gNB iteration comparison requires the registered UL diagnostic'
if a.gnb_chest_freq is not None:
 assert a.gnb_ul_outcome_diag, 'gNB estimator comparison requires the registered UL diagnostic'
if a.gnb_ul_outcome_diag:
 assert a.gnb_rlc_poll_stage and not a.gnb_reference and not a.ue_reference and not a.reference_current_io
 assert a.driver=='rebuilt' and a.dpdk_haswell and values(a.rf_plan)['prbs']==273
if a.ul_lower_band_only:
 assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io and values(a.rf_plan)['prbs']==273
if a.ul_transform_precoding:
 assert a.force_ul_64qam and a.gnb_ul_outcome_diag
if a.uess_al2_candidates is not None:
 assert a.gnb_ul_outcome_diag and a.gnb_rlc_poll_stage=='rlc-poll-highest-v2-ul-dci-budget01'
 assert a.force_ul_64qam and a.ue_fo_phase_continuous
if a.ul_prb_profile is not None:
 assert not a.ul_lower_band_only and a.gnb_ul_outcome_diag and a.force_ul_64qam
 assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io and values(a.rf_plan)['prbs']==273
if a.pdcp_reordering_ms is not None: assert not a.gnb_reference and not a.ue_reference, 'PDCP timer experiment requires both owned stacks'
if a.reference_current_io:
 assert a.gnb_reference or a.ue_reference, 'Current-I/O overlay requires a selected reference role'
 assert a.dpdk_haswell, 'Current-I/O overlay requires Haswell DPDK'
 if a.gnb_reference: assert a.driver=='rebuilt', 'gNB current-I/O overlay requires rebuilt driver'
 if a.ue_reference: assert (a.ue_driver or a.driver)=='rebuilt', 'UE current-I/O overlay requires rebuilt driver'
if a.prach_capture:
 from prach_capture import validate_cli
 validate_cli(a,platform=True)
if a.action!='status': assert re.fullmatch('[A-Za-z0-9_-]+',a.name)
if a.action=='status':
 for role in ROOTS:
  print(role,call(role,'hostname; ip -br addr; ps -eo pid,comm | grep -E "nr-(ue)?softmodem" || true'))
elif a.action=='logs':
 for role,r in ROOTS.items(): print(role,call(role,f'sudo -n python3 {r}/scripts/inspect_radio.py {a.name}'))
elif a.action=='stop':
 errors=[]
 for role in ['ue','gnb']:
  try: print(role,stop(role,a.name))
  except Exception as error:
   errors.append({'role':role,'type':type(error).__name__,'message':str(error)})
 if errors: raise RuntimeError({'stop_errors':errors})
else:
 assert 60<=a.seconds<=7200
 assert 15<=a.attach_wait<=240
 for role,r in ROOTS.items():
  assert not call(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true').strip(),'RF process already running'
  assert call(role,f'sudo -n test ! -e {r}/private/{a.name} && echo NEW').strip()=='NEW'
 assert not call('ue','ip -o -4 addr show oaitun_ue1 2>/dev/null || true').strip(),'Stale UE tunnel must be investigated'
 try:
  for role,r in ROOTS.items():
   driver=a.ue_driver if role=='ue' and a.ue_driver else a.driver
   command=f'nohup sudo -n python3 {r}/scripts/radio_session.py {role} {a.name} --seconds {a.seconds} --security {a.security} --driver {driver} > {r}/private/{a.name}-launch.log 2>&1 < /dev/null & echo $!'
   command=command.replace(' > ',f' --rf-plan {a.rf_plan} > ',1)
   if a.prach_capture: command=command.replace(' > ', ' --prach-capture > ',1)
   if a.iq_diagnostics: command=command.replace(' > ', ' --iq-diagnostics > ',1)
   if role=='ue' and a.ue_control_reliable: command=command.replace(' > ',' --ue-control-reliable > ',1)
   if role=='ue' and a.ue_ldpc_iterations is not None: command=command.replace(' > ',f' --ue-ldpc-iterations {a.ue_ldpc_iterations} > ',1)
   if role=='ue' and a.ue_chest_freq is not None: command=command.replace(' > ',f' --ue-chest-freq {a.ue_chest_freq} > ',1)
   if role=='ue' and a.ue_ldpc_input_shift is not None: command=command.replace(' > ',f' --ue-ldpc-input-shift {a.ue_ldpc_input_shift} > ',1)
   if role=='ue' and a.ue_worker_profile: command=command.replace(' > ',f' --ue-worker-profile {a.ue_worker_profile} > ',1)
   if role=='ue' and a.ue_pipeline_variant: command=command.replace(' > ',f' --ue-pipeline-variant {a.ue_pipeline_variant} --min-rxtxtime 8 > ',1)
   if role=='ue' and a.ue_aligned_tx_layout: command=command.replace(' > ',' --ue-aligned-tx-layout > ',1)
   if a.mlx5_safe and role=='gnb': command=command.replace(' > ', ' --mlx5-safe > ',1)
   if a.mlx5_no_cqe_comp and role=='gnb': command=command.replace(' > ', ' --mlx5-no-cqe-comp > ',1)
   if role=='gnb': command=command.replace(' > ',f' --packet-lead {a.packet_lead} --tx-backoff {a.tx_backoff} --dl-min-mcs {a.dl_min_mcs} > ',1)
   if role=='gnb' and a.dl_max_mcs is not None: command=command.replace(' > ',f' --dl-max-mcs {a.dl_max_mcs} > ',1)
   if role=='gnb' and a.so101_ul_mcs_range: command=command.replace(' > ',' --so101-ul-mcs-range > ',1)
   if role=='gnb' and a.so101_control_al4: command=command.replace(' > ',' --so101-control-al4 > ',1)
   if role=='gnb' and a.so101_idle_frame: command=command.replace(' > ',' --so101-idle-frame > ',1)
   if role=='gnb' and a.so101_two_al8: command=command.replace(' > ',' --so101-two-al8 > ',1)
   if role=='gnb' and a.ul_lower_band_only: command=command.replace(' > ',' --ul-lower-band-only > ',1)
   if a.ul_transform_precoding: command=command.replace(' > ',' --ul-transform-precoding > ',1)
   if role=='gnb' and a.uess_al2_candidates is not None: command=command.replace(' > ',f' --uess-al2-candidates {a.uess_al2_candidates} > ',1)
   if role=='gnb' and a.ul_prb_profile is not None: command=command.replace(' > ',f' --ul-prb-profile {a.ul_prb_profile} > ',1)
   if role=='ue' and a.ue_tx_observer: command=command.replace(' > ',' --ue-tx-observer > ',1)
   if role=='ue' and a.ue_tx_linear_factor is not None: command=command.replace(' > ',f' --ue-tx-linear-factor {a.ue_tx_linear_factor} > ',1)
   if role=='gnb' and a.gnb_ul_outcome_diag: command=command.replace(' > ',' --gnb-ul-outcome-diag > ',1)
   if role=='gnb' and a.gnb_chest_freq is not None: command=command.replace(' > ',f' --gnb-chest-freq {a.gnb_chest_freq} > ',1)
   if role=='gnb' and a.gnb_rx_control_value is not None: command=command.replace(' > ',f' --gnb-rx-control-value {a.gnb_rx_control_value} > ',1)
   if role=='gnb' and a.gnb_rx_digital_shift is not None: command=command.replace(' > ',f' --gnb-rx-digital-shift {a.gnb_rx_digital_shift} > ',1)
   if a.tdd_profile is not None: command=command.replace(' > ',f' --tdd-profile {a.tdd_profile} > ',1)
   if role=='gnb' and a.gnb_ldpc_iterations is not None: command=command.replace(' > ',f' --gnb-ldpc-iterations {a.gnb_ldpc_iterations} > ',1)
   if role=='gnb' and a.ul_bler_target_lower is not None: command=command.replace(' > ',f' --ul-bler-target-lower {a.ul_bler_target_lower:.2f} > ',1)
   if a.pdcp_reordering_ms is not None: command=command.replace(' > ',f' --pdcp-reordering-ms {a.pdcp_reordering_ms} > ',1)
   if role=='gnb' and a.min_rxtxtime!=6: command=command.replace(' > ',f' --min-rxtxtime {a.min_rxtxtime} > ',1)
   if role=='ue': command=command.replace(' > ',f' --rx-shift {a.rx_shift} --rxgain {a.rxgain} > ',1)
   if role=='ue' and a.rx_headroom: command=command.replace(' > ',' --rx-headroom > ',1)
   if role=='ue' and a.rx_after_sync_shift is not None: command=command.replace(' > ',f' --rx-after-sync-shift {a.rx_after_sync_shift} > ',1)
   if role=='ue' and a.ue_reference: command=command.replace(' > ',' --ue-reference > ',1)
   if role=='ue' and a.reference_reliable_v2: command=command.replace(' > ',' --reference-reliable-v2 > ',1)
   if role=='gnb' and a.gnb_reference: command=command.replace(' > ',' --gnb-reference > ',1)
   if a.reference_current_io and ((role=='gnb' and a.gnb_reference) or (role=='ue' and a.ue_reference)): command=command.replace(' > ',' --reference-current-io > ',1)
   if a.burst_tx: command=command.replace(' > ',' --burst-tx > ',1)
   if role=='ue' and a.cont_fo_comp: command=command.replace(' > ',f' --cont-fo-comp {a.cont_fo_comp} > ',1)
   if role=='ue' and a.ue_software_fo: command=command.replace(' > ',' --ue-software-fo > ',1)
   if role=='ue' and a.ue_sync_iq_gain2: command=command.replace(' > ',' --ue-sync-iq-gain2 > ',1)
   if role=='ue' and a.ue_sync_iq_gain4: command=command.replace(' > ',' --ue-sync-iq-gain4 > ',1)
   if role=='ue' and a.ue_prach_linear_amp is not None: command=command.replace(' > ',' --ue-prach-linear-amp '+str(a.ue_prach_linear_amp)+' > ',1)
   if role=='ue' and a.ue_fo_phase_continuous: command=command.replace(' > ',' --ue-fo-phase-continuous > ',1)
   if role=='ue' and a.ue_freeze_frequency_loop: command=command.replace(' > ',' --ue-freeze-frequency-loop > ',1)
   if role=='ue' and a.ue_private_llr_capture: command=command.replace(' > ',' --ue-private-llr-capture > ',1)
   if role=='ue' and a.ue_wide_cpus: command=command.replace(' > ',' --ue-wide-cpus > ',1)
   if role=='gnb' and a.gnb_ru_cpus: command=command.replace(' > ',' --gnb-ru-cpus > ',1)
   if role=='gnb' and a.gnb_tpool_split: command=command.replace(' > ',' --gnb-tpool-split > ',1)
   if a.pcore_workers: command=command.replace(' > ',' --pcore-workers > ',1)
   if role=='ue' and a.ue_rx_generation_diag: command=command.replace(' > ',' --ue-rx-generation-diag > ',1)
   if role=='gnb' and a.mac_lock_diag: command=command.replace(' > ',' --mac-lock-diag > ',1)
   if role=='gnb' and a.mac_rate_diag: command=command.replace(' > ',' --mac-rate-diag > ',1)
   if a.harq_link_diag: command=command.replace(' > ',' --harq-link-diag > ',1)
   if a.harq_link_diag and a.harq_link_stride!=128: command=command.replace(' > ',f' --harq-link-stride {a.harq_link_stride} > ',1)
   if role=='gnb' and a.oai_timing: command=command.replace(' > ',' --oai-timing > ',1)
   if a.dpdk_haswell: command=command.replace(' > ',' --dpdk-haswell > ',1)
   if role=='gnb': command=command.replace(' > ',f' --rx-burst-limit {a.rx_burst_limit} > ',1)
   if role=='gnb' and a.verify_gnb_rx_burst: command=command.replace(' > ',' --verify-gnb-rx-burst > ',1)
   if role=='gnb' and a.quiet_hotpath: command=command.replace(' > ',' --quiet-hotpath > ',1)
   if role=='gnb' and a.siso_copy_mode!='off': command=command.replace(' > ',f' --siso-copy-mode {a.siso_copy_mode} > ',1)
   if role=='gnb' and a.gnb_reuse_rx_mbuf: command=command.replace(' > ',' --gnb-reuse-rx-mbuf > ',1)
   if role=='gnb' and a.gnb_tx_zero_cache: command=command.replace(' > ',' --gnb-tx-zero-cache > ',1)
   if role=='gnb' and a.gnb_rlc_poll_stage: command=command.replace(' > ',f' --gnb-rlc-poll-stage {a.gnb_rlc_poll_stage} > ',1)
   if role=='gnb' and a.gnb_rlc_poll_highest: command=command.replace(' > ',' --gnb-rlc-poll-highest > ',1)
   if role=='gnb' and a.poll_diag: command=command.replace(' > ',' --poll-diag > ',1)
   if role=='gnb' and a.tx_generation_diag: command=command.replace(' > ',' --tx-generation-diag > ',1)
   if role=='gnb' and a.force_dl_64qam: command=command.replace(' > ',' --force-dl-64qam > ',1)
   if a.force_ul_64qam: command=command.replace(' > ',' --force-ul-64qam > ',1)
   print(role,'supervisor launch',call(role,command).strip(),flush=True)
   if role=='gnb':
    time.sleep(15)
    if startup_exited(role,r,a.name):
     raise RuntimeError('gNB exited during startup; inspect retained logs')
  attach_deadline=time.monotonic()+a.attach_wait
  while time.monotonic()<attach_deadline:
   for role,r in ROOTS.items():
    if startup_exited(role,r,a.name):
     raise RuntimeError(role+' exited during startup; inspect retained logs')
   addr=call('ue','ip -o -4 addr show oaitun_ue1 2>/dev/null || true')
   if '10.45.' in addr:
    if a.ue_pipeline_variant:
     check_code='import json; from pathlib import Path; m=json.loads(Path('+repr(ROOTS['ue']+'/private/'+a.name+'/manifest.json')+').read_text()); print(int(m.get("ue_pipeline_variant",{}).get("runtime_verified") is True and m["ue_pipeline_variant"]["name"]=='+repr(a.ue_pipeline_variant)+'))'
     if call('ue','sudo -n python3 -c '+shlex.quote(check_code),15).strip()!='1':
      time.sleep(1)
      continue
    if a.reference_reliable_v2:
     v2=json.loads(call('ue',f'sudo -n python3 {ROOTS["ue"]}/scripts/reference_reliable_v2.py {a.name}',20))
     if not v2['verified']:
      assert v2['status']=='awaiting_launcher_mapping',v2
      time.sleep(1)
      continue
     print('REFERENCE_UE_V2_MAPS_AND_WORKERS_VERIFIED',flush=True)
    if a.ue_control_reliable:
     verified=call('ue',f'sudo -n python3 {ROOTS["ue"]}/scripts/verify_ue_control.py {a.name}',15)
     state=json.loads(verified)
     assert state['state_verified'],state
     print('UE_HARDWARE_STATE_VERIFIED nominal startup; software FO launch verified' if a.ue_software_fo else 'UE_HARDWARE_STATE_VERIFIED startup and frequency correction',flush=True)
    if a.harq_link_diag:
     for trace_role,trace_root in ROOTS.items():
      sampling=json.loads(call(trace_role,f'sudo -n python3 {trace_root}/scripts/verify_harq_stride.py {trace_role} {a.name} {a.harq_link_stride}',15))
      assert sampling['verified'],sampling
     print('HARQ_SAMPLING_VERIFIED both hosts stride='+str(a.harq_link_stride),flush=True)
    if a.pdcp_reordering_ms is not None:
     configured=json.loads(call('gnb','sudo -n python3 -c '+shlex.quote(pdcp_gate_code('gnb',a.name,a.pdcp_reordering_ms)),15))
     assert configured['state_verified'],configured
     received=json.loads(call('ue','sudo -n python3 -c '+shlex.quote(pdcp_gate_code('ue',a.name,a.pdcp_reordering_ms)),15))
     if not received['state_verified']:
      assert received['status'] in ('missing_received_radio_bearer_config','incomplete_received_radio_bearer_config'),received
      time.sleep(1)
      continue
     print('UE_PDCP_REORDERING_VERIFIED DRB1 ms='+str(a.pdcp_reordering_ms),flush=True)
    if a.gnb_reuse_rx_mbuf:
     reuse=json.loads(call('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_mbuf_reuse.py {a.name}',15))
     assert reuse['verified'],reuse
     print('GNB_RX_MBUF_REUSE_VERIFIED first DATA eligible',flush=True)
    if a.gnb_tx_zero_cache:
     cached=json.loads(call('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_tx_zero_cache.py {a.name}',15))
     assert cached['verified'],cached
     print('GNB_TX_ZERO_CACHE_VERIFIED first cached unused payload all zero',flush=True)
    if a.gnb_rlc_poll_stage:
     strategy=json.loads(call('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_rlc_poll.py {a.name}',15))
     assert strategy['state_verified'],strategy
     print('GNB_RLC_POLL_INITIALIZATION_VERIFIED mode='+('highest_wait_sn' if a.gnb_rlc_poll_highest else 'legacy_wait_head'),flush=True)
    if a.verify_gnb_rx_burst:
     burst=json.loads(call('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_rx_burst.py {a.name} --limit {a.rx_burst_limit}',15))
     pending=(a.rx_burst_limit!=64 and burst.get('status')=='pending_final_init'
              and burst.get('final_verification_required') is True and burst.get('live_binding_verified') is True)
     assert burst.get('limit')==a.rx_burst_limit and (burst.get('verified') is True or pending),burst
     print(('GNB_RX_BURST_LIVE_BOUND_PENDING_FINAL_INIT' if pending else 'GNB_RX_BURST_VERIFIED')
           +' limit='+str(a.rx_burst_limit),flush=True)
    if a.gnb_ul_outcome_diag:
     observed=json.loads(call('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/gnb_ul_outcome_diag.py {a.name}',15))
     assert observed.get('state_verified') is True,observed
     if a.ul_bler_target_lower is not None:
      adaptation=observed.get('ul_bler_target_verification',{})
      configured=adaptation.get('observed_config',{})
      assert adaptation.get('state_verified') is True and adaptation.get('requested')==a.ul_bler_target_lower and configured.get('case')==a.name,observed
      assert configured.get('effective_config')=={'ul_bler_target_lower':a.ul_bler_target_lower,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4},observed
     if a.force_ul_64qam:
      table=observed.get('ul_mcs_table_verification',{})
      assert table.get('state_verified') is True and table.get('binding',{}).get('case')==a.name and table.get('observed',{}).get('actual_ul_table')==(3 if a.ul_transform_precoding else 0),observed
      received=json.loads(call('ue',f'sudo -n python3 {ROOTS["ue"]}/scripts/ul_mcs_table_guard.py {a.name}',20))
      assert received.get('state_verified') is True and received.get('case')==a.name and received.get('role')=='ue' and received.get('observed',{}).get('native_default_table')==(3 if a.ul_transform_precoding else 0),received
     print('GNB_UL_OUTCOME_OBSERVATION_INITIALIZED',flush=True)
    print('PDU_SESSION_READY',addr.strip(),flush=True)
    break
   time.sleep(1)
  else: raise RuntimeError('No UE PDU session in startup window; inspect retained logs')
 except BaseException:
  for role in ['ue','gnb']:
   try: print(role,stop(role,a.name),flush=True)
   except Exception as exc: print('Stop check:',exc,flush=True)
  raise
