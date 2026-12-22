"""Repeat the controlled e6 radio profile with explicit experimental variations.

Historical profiles reached115Mbps/60s and100.3Mbps/300s on the old carrier;
those results do not establish the current in-band profile. Every run records its
actual hardware state, routes and receiver throughput, and stops both radios.
"""
import argparse
import json
from pathlib import Path
import runpy
import sys
from rf_channel_plan import NAME,NAMES,values

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('name')
p.add_argument('--rf-plan',choices=NAMES,default=NAME)
p.add_argument('--seconds',type=int,default=60)
p.add_argument('--congestion',choices=['bbr','cubic'],default='bbr')
p.add_argument('--direction',choices=['dl','ul'],default='dl')
p.add_argument('--recovery-cycles',type=int,choices=range(4),default=0)
p.add_argument('--outage-seconds',type=int,choices=range(10,61),default=30)
p.add_argument('--pre-recovery-tcp-seconds',type=int,choices=[0,20,60],default=0)
p.add_argument('--followup-congestion',choices=['bbr','cubic'],action='append',default=[])
p.add_argument('--streams',type=int,default=1)
p.add_argument('--tx-backoff',type=int,choices=range(26,37),default=26)
p.add_argument('--gnb-rx-burst-limit',type=int,choices=[8,16,32,64],default=64,help='Existing gNB transport receive-batch bound; leaves packet lead and samples unchanged')
p.add_argument('--rx-post-shift',type=int,choices=range(5),default=1)
p.add_argument('--fixed-rx-shift',type=int,choices=[1])
p.add_argument('--software-fo',action='store_true')
ceiling=p.add_mutually_exclusive_group()
ceiling.add_argument('--mcs-ceiling',type=int,choices=range(29),default=19)
ceiling.add_argument('--no-mcs-ceiling',dest='mcs_ceiling',action='store_const',const=None)
p.add_argument('--ldpc-input-shift',type=int,choices=[0,1])
p.add_argument('--ue-chest-freq',type=int,choices=[0,1],help='Optional owned UE frequency-domain channel estimator; omitted preserves native default0')
p.add_argument('--ul-lower-band-only',action='store_true',help='273PRB-only UL lower-half allocation diagnostic; leaves full BWP and real CRC intact')
p.add_argument('--gnb-ul-outcome-diag',action='store_true',help='Registered default-OFF bounded UL CRC/allocation counters; export only at exit')
p.add_argument('--gnb-chest-freq',type=int,choices=[0,1],help='Optional native gNB UL estimator; 0 interpolation, 1 per-PRB average; requires registered UL diagnostic')
p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16],help='Optional gNB L1 decoder budget; omitted keeps implicit8; real CRC/HARQ retained')
p.add_argument('--ul-bler-target-lower',type=float,choices=[0.05,0.11],help='Explicit native UL BLER lower threshold; upper0.15, configured MCS0..28 and HARQ4 retained')
p.add_argument('--force-ul-64qam',action='store_true',help='Bounded native UL table0 diagnostic; requires received PUSCH RRC and actual UL table proof')
p.add_argument('--ue-freeze-frequency-loop',action='store_true',help='Diagnostic native freq-sync-P/I=0; preserves initial FO and power')
p.add_argument('--gnb-rx-control-value',type=int,choices=[0,6,12],help='Explicit native receive-only hardware gain/control diagnostic; actual readback required')
p.add_argument('--gnb-rx-digital-shift',type=int,choices=range(5),help='Explicit verified receive scaling candidate;0=control,3=x8')
p.add_argument('--tdd-profile',choices=['dl7ul2','dl5ul4'],help='Native5ms TDD; failed dl3ul6 is excluded from service wrapper')
p.add_argument('--ldpc-iterations',type=int,choices=[8,12,16])
p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200])
p.add_argument('--ue-pdcp-cpu12',action='store_true')
p.add_argument('--gnb-poll-rr',action='store_true')
p.add_argument('--gnb-reuse-rx-mbuf',action='store_true')
p.add_argument('--gnb-tx-zero-cache',action='store_true')
p.add_argument('--rlc-poll-stage',help='Registered gNB RLC build stage name; required for both explicit OFF control and ON trial')
p.add_argument('--rlc-poll-highest',action='store_true')
p.add_argument('--reference-reliable-v2',action='store_true',help='Registered reference UE comparison; requires explicit no-HARQ-trace and no own decoder options')
p.add_argument('--gnb-reference',action='store_true',help='Registered supplier gNB/current I/O; requires no-MCS-ceiling and no-HARQ-trace')
p.add_argument('--no-mac-rate-diag',action='store_true',help='Disable rate diagnostic for matched reference control')
p.add_argument('--no-harq-trace',action='store_true')
p.add_argument('--iq-diagnostics',action='store_true',help='Existing bounded PSS/SSS and private sync-IQ diagnostics; diagnostic throughput only')
p.add_argument('--ue-sync-iq-gain2',action='store_true',help='Registered default-off synchronization-private-copy x2 candidate')
p.add_argument('--prach-linear-amp',type=int,choices=[32,64,128],help='Diagnostic digital PRACH reference; no calibrated RF dBm claim')
p.add_argument('--fo-phase-continuous',action='store_true',help='Registered cumulative block-phase candidate')
p.add_argument('--private-llr-capture',action='store_true',help='Bounded private diagnostic; requires explicit inputshift0')
p.add_argument('--prach-capture',action='store_true',help='Bounded diagnostic capture; not a throughput acceptance run')
p.add_argument('--dry-run',action='store_true')
a=p.parse_args()
assert a.name and all(c.isalnum() or c in '-_' for c in a.name)
assert 10<=a.seconds<=3600 and 1<=a.streams<=8
assert not a.pre_recovery_tcp_seconds or a.recovery_cycles, 'Pre-outage TCP requires recovery cycles'
assert len(a.followup_congestion)<=2, 'At most two separate followup measurements'
assert not (a.pre_recovery_tcp_seconds or a.followup_congestion) or not (a.reference_reliable_v2 or a.gnb_reference), 'Paired measurements support owned main executables only'
if a.reference_reliable_v2:
    assert a.no_harq_trace and a.ldpc_input_shift is None and a.ldpc_iterations is None and a.pdcp_reordering_ms is None and not a.ue_pdcp_cpu12 and not a.software_fo
if a.software_fo:
    assert a.fixed_rx_shift == 1 and not a.reference_reliable_v2
if a.prach_capture: assert a.ue_sync_iq_gain2 and not a.iq_diagnostics and a.recovery_cycles==0
if a.ue_sync_iq_gain2:assert a.software_fo and a.fixed_rx_shift==1
if a.prach_linear_amp is not None:assert a.ue_sync_iq_gain2 and not a.prach_capture and not a.iq_diagnostics and not a.gnb_reference and not a.reference_reliable_v2
if a.fo_phase_continuous:assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and not a.prach_capture and not a.iq_diagnostics
if a.ue_chest_freq is not None:
    assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and a.fixed_rx_shift==1
    assert not a.gnb_reference and not a.reference_reliable_v2
if a.ul_lower_band_only: assert not a.gnb_reference and not a.reference_reliable_v2 and values(a.rf_plan)['prbs']==273
if a.force_ul_64qam:
 assert a.gnb_ul_outcome_diag and a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.pdcp_reordering_ms in (100,200)
 assert not (a.recovery_cycles or a.pre_recovery_tcp_seconds or a.followup_congestion or a.gnb_reference or a.reference_reliable_v2 or a.prach_capture or a.private_llr_capture or a.iq_diagnostics), 'UL table diagnostic supports one owned generation only'
if a.ul_bler_target_lower is not None:
 assert a.gnb_ul_outcome_diag, 'UL BLER comparison requires the registered UL diagnostic'
if a.gnb_ldpc_iterations is not None:
 assert a.gnb_ul_outcome_diag, 'gNB iteration comparison requires the registered UL diagnostic'
if a.gnb_chest_freq is not None:
 assert a.gnb_ul_outcome_diag, 'gNB estimator comparison requires the registered UL diagnostic'
if a.gnb_ul_outcome_diag: assert a.rlc_poll_stage and not a.gnb_reference and not a.reference_reliable_v2 and values(a.rf_plan)['prbs']==273
if a.private_llr_capture:
    assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and a.fixed_rx_shift==1
    assert a.ldpc_input_shift==0 and not a.prach_capture and not a.iq_diagnostics and not a.gnb_reference and not a.reference_reliable_v2
    assert a.no_harq_trace, 'Disable HARQ trace to identify the bounded LLR collector without changing capture code'
    assert a.recovery_cycles==0, 'Capture must be a separate bounded diagnostic case'
    assert not a.pre_recovery_tcp_seconds and not a.followup_congestion, 'Capture excludes additional measurement phases'
if a.gnb_reference:
    assert a.no_harq_trace and a.mcs_ceiling is None, 'Reference gNB requires explicit no-HARQ-trace and no-MCS-ceiling'
    assert not a.reference_reliable_v2 and not a.software_fo and not a.gnb_reuse_rx_mbuf and not a.gnb_poll_rr and not a.gnb_tx_zero_cache
    assert a.pdcp_reordering_ms is None, 'Reference gNB keeps its original bearer configuration'
assert not (a.gnb_tx_zero_cache and a.gnb_reuse_rx_mbuf)
if a.rlc_poll_highest: assert a.rlc_poll_stage
if a.gnb_rx_burst_limit!=64:
    assert not (a.gnb_reference or a.gnb_reuse_rx_mbuf or a.gnb_tx_zero_cache or a.prach_capture), 'RX-burst comparison uses sealed owned transport without another transport experiment'
if a.rlc_poll_stage is not None:
    import re
    assert re.fullmatch('rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.rlc_poll_stage)
    assert not a.gnb_reference and not a.reference_reliable_v2
args=[a.name,'--measure-seconds',str(a.seconds),'--congestion',a.congestion,
      '--direction',a.direction,'--streams',str(a.streams),'--upf-buffer']
if a.recovery_cycles: args+=['--recovery-cycles',str(a.recovery_cycles),'--outage-seconds',str(a.outage_seconds)]
if a.pre_recovery_tcp_seconds:args+=['--pre-recovery-tcp-seconds',str(a.pre_recovery_tcp_seconds)]
for congestion in a.followup_congestion:args+=['--followup-congestion',congestion]
for profile in ['rlc6','pdcp6','gtp2','timer6','uerxnormal']+(['uepdcp12'] if a.ue_pdcp_cpu12 else [])+(['gnbpollrr'] if a.gnb_poll_rr else []):
    args+=['--thread-profile',profile]
args+=['--radio-options','--driver','rebuilt','--dpdk-haswell','--siso-copy-mode','both',
       '--rf-plan',a.rf_plan,
       '--rx-burst-limit',str(a.gnb_rx_burst_limit),
       '--mac-rate-diag','--burst-tx','--tx-backoff',str(a.tx_backoff),'--rx-shift',str(a.fixed_rx_shift if a.fixed_rx_shift is not None else 2),
       '--ue-wide-cpus','--force-dl-64qam',
       '--ue-control-reliable','--ue-aligned-tx-layout','--ue-worker-profile','e6','--attach-wait','90']
if a.fixed_rx_shift is None: args+=['--rx-after-sync-shift',str(a.rx_post_shift)]
if a.software_fo: args+=['--ue-software-fo','--cont-fo-comp','1']
if not a.no_harq_trace: args+=['--harq-link-diag','--harq-link-stride','31']
if a.reference_reliable_v2: args+=['--ue-reference','--reference-reliable-v2']
if a.gnb_reference: args+=['--gnb-reference','--reference-current-io']
if a.gnb_reference or a.no_mac_rate_diag: args.remove('--mac-rate-diag')
if a.gnb_reuse_rx_mbuf: args+=['--gnb-reuse-rx-mbuf']
if a.gnb_tx_zero_cache: args+=['--gnb-tx-zero-cache']
if not (a.gnb_reference or a.gnb_reuse_rx_mbuf or a.gnb_tx_zero_cache or a.prach_capture):args+=['--verify-gnb-rx-burst']
if a.prach_capture: args+=['--prach-capture']
if a.iq_diagnostics: args+=['--iq-diagnostics']
if a.ue_sync_iq_gain2: args+=['--ue-sync-iq-gain2']
if a.prach_linear_amp is not None: args+=['--ue-prach-linear-amp',str(a.prach_linear_amp)]
if a.fo_phase_continuous:args+=['--ue-fo-phase-continuous']
if a.ue_chest_freq is not None:args+=['--ue-chest-freq',str(a.ue_chest_freq)]
if a.ul_lower_band_only:args+=['--ul-lower-band-only']
if a.gnb_ul_outcome_diag:args+=['--gnb-ul-outcome-diag']
if a.gnb_chest_freq is not None:args+=['--gnb-chest-freq',str(a.gnb_chest_freq)]
if a.gnb_ldpc_iterations is not None:args+=['--gnb-ldpc-iterations',str(a.gnb_ldpc_iterations)]
if a.ul_bler_target_lower is not None:args+=['--ul-bler-target-lower',format(a.ul_bler_target_lower,'.2f')]
if a.force_ul_64qam:args+=['--force-ul-64qam']
if a.gnb_rx_digital_shift is not None:
 assert a.gnb_ul_outcome_diag and not a.recovery_cycles
 args+=['--gnb-rx-digital-shift',str(a.gnb_rx_digital_shift)]
if a.tdd_profile is not None:
 assert a.force_ul_64qam and a.gnb_rx_digital_shift is not None
 args+=['--tdd-profile',a.tdd_profile]
if a.gnb_rx_control_value is not None:
 assert a.gnb_ul_outcome_diag and not a.recovery_cycles
 args+=['--gnb-rx-control-value',str(a.gnb_rx_control_value)]
if a.ue_freeze_frequency_loop:
 assert a.fo_phase_continuous and a.prach_linear_amp is not None and not a.recovery_cycles and not a.followup_congestion
 args+=['--ue-freeze-frequency-loop']
if a.private_llr_capture:args+=['--ue-private-llr-capture']
if a.rlc_poll_stage: args+=['--gnb-rlc-poll-stage',a.rlc_poll_stage]
if a.rlc_poll_highest: args+=['--gnb-rlc-poll-highest']
for flag,value in [('--dl-max-mcs',a.mcs_ceiling),('--ue-ldpc-input-shift',a.ldpc_input_shift),
                   ('--ue-ldpc-iterations',a.ldpc_iterations),('--pdcp-reordering-ms',a.pdcp_reordering_ms)]:
    if value is not None: args+=[flag,str(value)]
print(json.dumps({'entrypoint':'run_controlled_case.py','arguments':args}),flush=True)
if not a.dry_run:
    path=Path(__file__).with_name('run_controlled_case.py')
    sys.argv=[str(path),*args]
    runpy.run_path(str(path),run_name='__main__')
