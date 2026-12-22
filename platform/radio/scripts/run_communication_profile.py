"""Run the documented owned-host RF profile and check the actual receiver result.

This is a bounded test, not an unattended radio service. A failed window is
reported as a failure; it is never retried or stitched to a later run.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from rf_channel_plan import NAME,NAMES,values

ROOT=Path(__file__).resolve().parent
PERIOD_SECONDS=5
ENDPOINT_TOLERANCE_SECONDS=5
MAX_SAMPLE_GAP_SECONDS=10  # five-second period plus five seconds scheduling tolerance


def require(condition,message):
    if not condition:raise ValueError(message)


def number(value,label):
    require(type(value) in (int,float) and math.isfinite(value),label+' missing or non-finite')
    return value


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def clock_calibration(outcome,role,started):
    record=outcome['pre_rf_clock_calibration'][role];selected=record['selected']
    require(selected in record['samples'],role+' clock sample is not registered')
    offset=number(selected['host_ahead_seconds'],'Clock offset')
    rtt=number(selected['round_trip_seconds'],'Clock round trip')
    sampled=number(selected['local_midpoint_unix'],'Clock sample time')
    require(0<=rtt<=1,role+' clock uncertainty exceeds one second RTT')
    require(0<=started-sampled<=3600,role+' calibration is not a recent pre-test sample')
    return offset,rtt/2


def validate_continuity(result,outcome,control_dir,measurement_dir,case,seconds,recovery_cycles=0,helper_sha=None):
    """Read-only evidence gate. It does not modify or discard throughput results."""
    report={'required':seconds>=600,'passed':None,'roles':{},'errors':[],
            'sample_period_seconds':PERIOD_SECONDS,'endpoint_tolerance_seconds':ENDPOINT_TOLERANCE_SECONDS,
            'maximum_allowed_sample_gap_seconds':MAX_SAMPLE_GAP_SECONDS,
            'scope':'Sampled process identity and TCP-window coverage; not proof of uninterrupted packet service or absence of sub-five-second outages.'}
    if not report['required']:return report
    sessions={'gnb':case+'-g'+str(recovery_cycles) if recovery_cycles else case,'ue':case}
    helper_sha=helper_sha or hashlib.sha256((ROOT/'continuity_monitor.py').read_bytes()).hexdigest()
    try:
        require(outcome.get('case')==case,'Control outcome belongs to another case')
        require(outcome.get('continuity_monitors')==sessions,'Monitor cases differ from measured sessions')
        started=number(result['started_unix'],'Measurement command start')
        require(result.get('name')==case+'-tcp' and result.get('requested_seconds')==seconds,'Measurement identity/duration differs')
        receiver=result['receiver']
        rx_start=number(receiver['start'],'Receiver start');rx_end=number(receiver['end'],'Receiver end')
        rx_seconds=number(receiver['seconds'],'Receiver duration')
        require(0<=rx_start<rx_end and abs(rx_end-rx_start-rx_seconds)<=.05,'Receiver interval is inconsistent')
        require(seconds-.5<=rx_seconds<=seconds+2,'Receiver duration is incomplete')
        clocks={role:clock_calibration(outcome,role,started) for role in sessions}
        client=load_json(measurement_dir/'client.json');test=client['start']['test_start']
        require(test.get('protocol')=='TCP' and test.get('duration')==seconds and test.get('num_streams')==1
                and test.get('omit')==0 and test.get('reverse')==(1 if result.get('direction')=='dl' else 0),
                'Client test metadata differs from measured profile')
        client_second=number(client['start']['timestamp']['timesecs'],'Client timestamp')
        require(type(client_second) is int and client_second>0,'Client timestamp is not integral epoch seconds')
        client_start=client_second-clocks['ue'][0]
        require(started-1-clocks['ue'][1]<=client_start<=started+10+clocks['ue'][1],
                'Client timestamp does not align with the local measurement command')
        # iperf exposes integer-second wall time preceding its traffic interval.
        # Preserve this uncertainty, and also bracket with command/post-test snapshots.
        window_start=min(started,client_start+rx_start)
        end_lower=client_start+rx_end;end_upper=client_start+1+rx_end
        report['tcp_window']={'local_command_start_unix':started,'client_start_local_second_unix':client_start,
                              'receiver_start_seconds':rx_start,'receiver_end_seconds':rx_end,
                              'earliest_start_unix':window_start,'end_lower_unix':end_lower,'end_upper_unix':end_upper,
                              'client_timestamp_resolution_seconds':1,
                              'scope':'Clock-corrected client wall time plus actual receiver interval; command start and post-test snapshots conservatively bracket setup/teardown.'}
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as error:
        report['errors'].append(str(error));report['passed']=False;return report
    for role,session in sessions.items():
        verified={'case':session,'passed':False}
        try:
            summary=load_json(control_dir/(role+'-continuity-memory.json'))
            require(summary.get('schema_version')==2,'Missing or obsolete continuity summary')
            require(summary.get('role')==role and summary.get('case')==session,'Monitor role/case mismatch')
            require(summary.get('helper_sha256')==helper_sha,'Monitor helper differs from reviewed local helper')
            require(summary.get('identity_errors')==[] and not summary.get('error'),'Monitor identity/read failure')
            require(summary.get('ended_reason') in ('radio_exited','radio_exited_during_sample','bounded_duration_reached'),
                    'Monitor completion reason is not accepted')
            require(summary.get('period_seconds')==PERIOD_SECONDS,'Unexpected sampling period')
            require(summary.get('requested_seconds')==seconds+90,'Monitor duration bound differs')
            before=result['transport_before']['radio_threads'][role];after=result['transport_after']['radio_threads'][role]
            for shot in (before,after):
                require(shot.get('role')==role and shot.get('case')==session,'Snapshot role/case mismatch')
                require(not shot.get('error') and shot.get('status')!='failed','Thread snapshot failed')
                require(type(shot.get('pid')) is int and shot['pid']>1,'Missing snapshot PID')
                require(type(shot.get('process_start_ticks')) is int and shot['process_start_ticks']>0,'Missing snapshot process start')
                require(re.fullmatch(r'[0-9a-f]{64}',str(shot.get('exe_sha256',''))) is not None,'Missing executable digest')
                require(re.fullmatch(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}',str(shot.get('boot_id',''))) is not None,
                        'Missing snapshot boot identity')
                require(isinstance(shot.get('exe'),str) and shot['exe'].startswith('/'),'Missing executable path')
                for key,monitor_key in [('pid','pid'),('process_start_ticks','start_ticks'),('exe_sha256','exe_sha256'),('exe','exe'),('boot_id','boot_id')]:
                    require(shot.get(key)==summary.get(monitor_key),'Process identity differs: '+key)
            expected_work='/home/'+('yuzhuo' if role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113/private/'+session
            require(summary.get('cwd')==expected_work,'Monitor cwd differs from owned session')
            offset,uncertainty=clocks[role];first=summary['first'];last=summary['last']
            fw=number(first['unix'],'First sample time');lw=number(last['unix'],'Last sample time')
            fe=number(first['elapsed'],'First monotonic sample');le=number(last['elapsed'],'Last monotonic sample')
            sw=number(summary['started_unix'],'Monitor start');ew=number(summary['ended_unix'],'Monitor end')
            elapsed=number(summary['elapsed_seconds'],'Monitor elapsed');count=summary.get('samples')
            require(type(count) is int and count>=2,'Too few continuity samples')
            require(0<=fe<le<=elapsed,'Monotonic summary ordering is invalid')
            require(sw<=fw<lw<=ew,'Wall-clock summary ordering is invalid')
            require(abs((fw-sw)-fe)<=ENDPOINT_TOLERANCE_SECONDS and abs((ew-sw)-elapsed)<=ENDPOINT_TOLERANCE_SECONDS,
                    'Monitor wall/monotonic lifecycle clocks are inconsistent')
            gap=number(summary['max_sample_gap_seconds'],'Maximum sample gap')
            require(0<gap<=MAX_SAMPLE_GAP_SECONDS,'Maximum sample gap exceeds ten seconds')
            require(le-fe<=(count-1)*gap+1e-6,'Sample count/gap summary is inconsistent')
            require(le-fe>=(count-1)*(PERIOD_SECONDS-.05),'Sample count exceeds five-second schedule')
            wall_step=number(summary['max_wall_clock_step_seconds'],'Maximum wall-clock step')
            require(0<=wall_step<=ENDPOINT_TOLERANCE_SECONDS,'Host wall clock stepped during monitoring')
            require(abs((lw-fw)-(le-fe))<=ENDPOINT_TOLERANCE_SECONDS,'Wall/monotonic sample elapsed differs by over five seconds')
            bw=number(before['sample_wall_ns'],'Before snapshot wall time')/1e9-offset
            aw=number(after['sample_wall_ns'],'After snapshot wall time')/1e9-offset
            bm=number(before['sample_mono_ns'],'Before snapshot monotonic time')/1e9
            am=number(after['sample_mono_ns'],'After snapshot monotonic time')/1e9
            require(bm<am and bw<aw,'Thread snapshot order is invalid')
            require(abs((aw-bw)-(am-bm))<=ENDPOINT_TOLERANCE_SECONDS,'Snapshot wall clock drift exceeds five seconds')
            tolerance=ENDPOINT_TOLERANCE_SECONDS+uncertainty
            require(bw<=window_start+tolerance and aw>=end_lower-tolerance,'Thread snapshots do not bracket TCP window')
            first_local=fw-offset;last_local=lw-offset;coverage_end=max(end_upper,aw)
            require(first_local<=window_start+tolerance,'Monitor starts after TCP window')
            require(last_local>=coverage_end-tolerance,'Monitor stops before TCP window/post-test snapshot')
            require(ew-offset>=end_lower-uncertainty,'Monitor ended before TCP interval completed')
            verified.update(passed=True,pid=summary['pid'],start_ticks=summary['start_ticks'],boot_id=summary['boot_id'],
                            exe_sha256=summary['exe_sha256'],samples=count,max_sample_gap_seconds=gap,
                            first_local_unix=first_local,last_local_unix=last_local,required_end_local_unix=coverage_end,
                            clock_uncertainty_seconds=uncertainty,ended_reason=summary['ended_reason'])
        except (ValueError,KeyError,TypeError,AttributeError,OSError) as error:
            verified['error']=str(error);report['errors'].append(role+': '+str(error))
        report['roles'][role]=verified
    report['passed']=not report['errors'] and all(r['passed'] for r in report['roles'].values())
    return report


def evaluate_acceptance(result,outcome,args,evidence_root):
    cleanup=(outcome.get('cleanup')=='owned_supervisors_exited' and outcome.get('upf_buffer')=='restored_original_getter'
             and not outcome.get('failure') and outcome.get('case')==args.case and outcome.get('measurement')=='completed')
    valid=(result.get('full_window') is True and result.get('error') is None and result.get('protocol')=='TCP'
           and not result.get('application_paced_tcp_mbps')
           and result.get('direction')==args.direction and result.get('name')==args.case+'-tcp'
           and result.get('requested_seconds')==args.seconds and result.get('congestion')==args.congestion and result.get('streams')==1)
    recovery=(not args.recovery_cycles or (outcome.get('recovery',{}).get('passed') is True
              and outcome['recovery'].get('completed_cycles')==args.recovery_cycles))
    continuity=validate_continuity(result,outcome,evidence_root/(args.case+'-control'),evidence_root/(args.case+'-tcp'),
                                   args.case,args.seconds,args.recovery_cycles)
    goodput=result.get('receiver_mbps',0)
    throughput=valid and type(goodput) in (int,float) and math.isfinite(goodput) and (args.direction=='ul' or goodput>100)
    passed=throughput and cleanup and recovery and (not continuity['required'] or continuity['passed'])
    burst_limit=getattr(args,'gnb_rx_burst_limit',64)
    burst=outcome.get('gnb_rx_burst_final',{})
    burst_cases=[args.case,*[args.case+'-g'+str(i) for i in range(1,args.recovery_cycles+1)]]
    rx_scale=getattr(args,'gnb_rx_digital_shift',None)
    burst_required=burst_limit!=64 or rx_scale is not None
    burst_verified=(not burst_required or (burst.get('passed') is True and burst.get('limit')==burst_limit and
        set(burst.get('cases',{}))==set(burst_cases) and all(
          proof.get('verified') is True and proof.get('phase')=='after_stop' and proof.get('case')==case and
          proof.get('limit')==burst_limit and proof.get('log_prefix_verified') is True and
          proof.get('same_generation_stopped') is True and proof.get('live_binding_verified') is True
          for case,proof in burst['cases'].items())))
    if rx_scale is not None:
        burst_verified=burst_verified and all(
            proof.get('rx_digital_scale',{}).get('verified') is True and
            proof['rx_digital_scale'].get('shift')==rx_scale
            for proof in burst.get('cases',{}).values())
    passed=passed and burst_verified
    ul_requested=getattr(args,'gnb_ul_outcome_diag',False)
    ul=outcome.get('gnb_ul_outcome_final',{})
    chest=getattr(args,'gnb_chest_freq',None)
    ldpc=getattr(args,'gnb_ldpc_iterations',None)
    lower=getattr(args,'ul_bler_target_lower',None)
    ul_verified=(not ul_requested or (ul.get('passed') is True and set(ul.get('cases',{}))==set(burst_cases)
       and all(proof.get('verified') is True and proof.get('case')==case and
           proof.get('live',{}).get('state_verified') is True and proof['live'].get('case')==case and
           proof.get('final',{}).get('snapshot_present') is True and proof['final'].get('live_identity_verified') is True and proof['final'].get('case')==case and
           (chest is None or (proof['live'].get('channel_estimator_verification',{}).get('state_verified') is True and
              proof['live']['channel_estimator_verification'].get('observed_native_argument')==chest)) and
           (ldpc is None or (proof['live'].get('ldpc_iteration_verification',{}).get('state_verified') is True and
              proof['live']['ldpc_iteration_verification'].get('requested')==ldpc and
              proof['live']['ldpc_iteration_verification'].get('observed_config',{}).get('max_ldpc_iterations')==ldpc)) and
           (lower is None or (proof['live'].get('ul_bler_target_verification',{}).get('state_verified') is True and
              proof['live']['ul_bler_target_verification'].get('requested')==lower and
              proof['live']['ul_bler_target_verification'].get('observed_config',{}).get('case')==case and
              proof['live']['ul_bler_target_verification'].get('observed_config',{}).get('effective_config')==
                {'ul_bler_target_lower':lower,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4}))
           for case,proof in ul.get('cases',{}).items())))
    passed=passed and ul_verified
    frozen_loop=bool(getattr(args,'ue_freeze_frequency_loop',False))
    table_requested=getattr(args,'force_ul_64qam',False)
    table_final=outcome.get('ue_ul_table_final',{})
    table_helper_sha=hashlib.sha256((Path(__file__).resolve().parent/'ul_mcs_table_guard.py').read_bytes()).hexdigest() if table_requested else None
    table_verified=(not table_requested or (args.recovery_cycles==0 and ul_requested and ul_verified and
       table_final.get('role')=='ue' and table_final.get('binding',{}).get('case')==args.case and
       table_final.get('binding',{}).get('role')=='ue' and table_final.get('binding',{}).get('helper_sha256')==table_helper_sha and
       table_final.get('verified') is True and table_final.get('case')==args.case and table_final.get('phase')=='after_stop' and
       table_final.get('same_generation_stopped') is True and table_final.get('log_prefix_verified') is True and
       table_final.get('observed',{}).get('native_default_table')==0 and
       all(proof.get('live',{}).get('ul_mcs_table_verification',{}).get('binding',{}).get('case')==args.case and
           proof['live']['ul_mcs_table_verification']['binding'].get('role')=='gnb' and
           proof['live']['ul_mcs_table_verification']['binding'].get('helper_sha256')==table_helper_sha and
           proof['live']['ul_mcs_table_verification']['binding'].get('force_UL256qam_off')==1 and
           proof.get('final',{}).get('ul_mcs_table_verification',{}).get('binding')==proof['live']['ul_mcs_table_verification']['binding'] and
           proof.get('live',{}).get('ul_mcs_table_verification',{}).get('state_verified') is True and
           proof['live']['ul_mcs_table_verification'].get('observed',{}).get('actual_ul_table')==0 and
           proof.get('final',{}).get('ul_mcs_table_verification',{}).get('verified') is True and
           proof['final']['ul_mcs_table_verification'].get('observed',{}).get('actual_ul_table')==0
           for proof in ul.get('cases',{}).values())))
    tdd=getattr(args,'tdd_profile',None)
    tdd_verified=None
    if tdd is not None:
        from nr_tdd_profile import binding
        received=table_final.get('observed',{}).get('tdd_received',{})
        tdd_verified=received.get('verified') is True and received.get('profile')==binding(tdd)
        passed=passed and tdd_verified
    passed=passed and table_verified
    paired_requested=bool(getattr(args,'pre_recovery_tcp_seconds',0) or getattr(args,'followup_congestion',[]))
    paired=outcome.get('paired_measurements') if paired_requested else None
    if paired_requested:passed=passed and bool(paired and paired.get('identity_verified') is True)
    return {'case':args.case,'valid_full_window':valid,'direction':args.direction,'congestion':args.congestion,
            'prach_digital_reference':getattr(args,'prach_linear_amp',None),
            'dl_mcs_ceiling':getattr(args,'mcs_ceiling',19),
            'pdcp_reordering_ms':getattr(args,'pdcp_reordering_ms',100),
            'gnb_rx_burst_limit':getattr(args,'gnb_rx_burst_limit',64),
            'gnb_rx_burst_final_verified':burst_verified if burst_required else None,
            'gnb_rx_digital_shift':rx_scale,'tdd_profile':tdd,'tdd_received_verified':tdd_verified,
            'fo_phase_continuous':getattr(args,'fo_phase_continuous',False),
            'ul_lower_band_only':getattr(args,'ul_lower_band_only',False),
            'gnb_chest_freq':chest,'gnb_ldpc_iterations':ldpc,'gnb_ul_outcome_final_verified':ul_verified if ul_requested else None,
            **({'ul_bler_target_lower':lower,'ul_bler_target_upper':0.15,'ul_configured_mcs_range':[0,28],'ul_harq_round_max':4} if lower is not None else {}),
            'ul_diagnostic_scope':'Requested observation must have live identity and cold export for every gNB generation; CRC rate is diagnostic, not fabricated throughput',
            **({'paired_measurements':paired,'primary_acceptance_window':args.case+'-tcp',
                'supplementary_throughput_used_for_primary_acceptance':False,
                'supplementary_identity_scope':'Before/after endpoint ledger only; primary continuity monitor does not certify followup coverage'} if paired_requested else {}),
            **({'force_ul_64qam':True,'ul_table_live_and_final_verified':table_verified,'ul_table_scope':'Single-generation exploratory native configuration; not a modulation-forcing or capacity claim'} if table_requested else {}),
            'rf_power_calibrated':False,'conformance_certification':False,
            **({'ue_frequency_loop_frozen':True,'diagnostic_only':True} if frozen_loop else {}),
            **({'gnb_rx_control_value':args.gnb_rx_control_value,'diagnostic_only':True,'receiver_gain_readback_requires_cold_audit':True} if getattr(args,'gnb_rx_control_value',None) is not None else {}),
            'receiver_mbps':result.get('receiver_mbps'),'cleanup_verified':cleanup,
            'recovery_verified':recovery if args.recovery_cycles else None,
            'dl_over_100mbps':throughput if args.direction=='dl' else None,'continuity':continuity,'acceptance_passed':passed,
            'interpretation':('UL is reported separately; no symmetric100Mbps claim. ' if args.direction=='ul' else '')+
              'Receiver goodput is retained independently. Long-run acceptance requires sampled identity and TCP-window coverage; this is not uninterrupted packet-service proof.'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('case',help='New unique case name')
    p.add_argument('--rf-plan',choices=NAMES,default=NAME)
    p.add_argument('--seconds',type=int,default=300)
    p.add_argument('--congestion',choices=['bbr','cubic'],default='bbr')
    p.add_argument('--direction',choices=['dl','ul'],default='dl')
    p.add_argument('--recovery-cycles',type=int,choices=range(4),default=0)
    p.add_argument('--pre-recovery-tcp-seconds',type=int,choices=[0,20,60],default=0)
    p.add_argument('--followup-congestion',choices=['bbr','cubic'],action='append',default=[])
    p.add_argument('--ue-sync-iq-gain2',action='store_true',help='Use the registered sync-private-copy x2 candidate')
    p.add_argument('--prach-linear-amp',type=int,choices=[32,64,128],help='Explicit PRACH digital-reference diagnosis; not calibrated open-loop RF power')
    p.add_argument('--mcs-ceiling',type=int,choices=[17,18,19],default=19,help='Reviewed adaptive DL ceiling; report separately for each setting')
    p.add_argument('--gnb-rx-burst-limit',type=int,choices=[8,16,32,64],default=64,help='Existing receive-batch bound, default64; does not change lead64 or RF resources')
    p.add_argument('--fo-phase-continuous',action='store_true',help='Registered cumulative-block-phase oscillator trial')
    p.add_argument('--ul-lower-band-only',action='store_true')
    p.add_argument('--gnb-ul-outcome-diag',action='store_true')
    p.add_argument('--gnb-chest-freq',type=int,choices=[0,1])
    p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16])
    p.add_argument('--ul-bler-target-lower',type=float,choices=[0.05,0.11],help='Explicit native UL BLER lower threshold; upper0.15, configured MCS0..28 and HARQ4 retained')
    p.add_argument('--force-ul-64qam',action='store_true',help='Bounded native UL table0 diagnostic; requires received PUSCH RRC and actual UL table proof')
    p.add_argument('--ue-freeze-frequency-loop',action='store_true',help='Diagnostic native freq-sync-P/I=0; preserves initial FO and power')
    p.add_argument('--gnb-rx-control-value',type=int,choices=[0,6,12],help='Explicit native receive-only hardware gain/control diagnostic; actual readback required')
    p.add_argument('--gnb-rx-digital-shift',type=int,choices=range(5),help='Explicit verified receive scaling candidate;0=control,3=x8')
    p.add_argument('--tdd-profile',choices=['dl7ul2','dl5ul4'],help='Native5ms TDD; failed dl3ul6 is excluded from service wrapper')
    p.add_argument('--pdcp-reordering-ms',type=int,choices=[100,200],default=100,help='Explicit PDCP reordering timer; 200ms permits longer gap waiting and is reported separately')
    p.add_argument('--rlc-poll-stage',help='Explicit registered stage; UL diagnostic selects its sealed stage if omitted')
    p.add_argument('--outage-seconds',type=int,choices=range(10,61),default=30)
    p.add_argument('--dry-run',action='store_true')
    a=p.parse_args(argv)
    if a.force_ul_64qam and (not a.gnb_ul_outcome_diag or not a.ue_sync_iq_gain2 or a.prach_linear_amp is None or a.recovery_cycles or a.pre_recovery_tcp_seconds or a.followup_congestion):p.error('UL table diagnostic requires registered own UE/UL observation and one unpaired generation')
    if not re.fullmatch('[A-Za-z0-9_-]+',a.case) or not 10<=a.seconds<=3600:
        p.error('Use an alphanumeric case name and a duration from10 to3600seconds')
    if a.recovery_cycles and a.direction!='dl':p.error('Recovery validation uses downlink')
    if (a.gnb_chest_freq is not None or a.gnb_ldpc_iterations is not None or a.ul_bler_target_lower is not None) and not a.gnb_ul_outcome_diag:p.error('gNB estimator/decoder/UL BLER option requires registered UL diagnostic')
    if (a.ul_lower_band_only or a.gnb_ul_outcome_diag) and values(a.rf_plan)['prbs']!=273:p.error('UL resource/diagnostic profile requires273PRB')
    a.rlc_poll_stage=a.rlc_poll_stage or ('rlc-poll-highest-v2-ul-outcome01' if a.gnb_ul_outcome_diag else 'rlc-poll-highest-v2-initial')
    if not re.fullmatch('rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.rlc_poll_stage):p.error('Invalid registered RLC stage')
    if a.gnb_ul_outcome_diag and a.rlc_poll_stage!='rlc-poll-highest-v2-ul-outcome01':p.error('UL diagnostic requires its sealed RLC stage')
    if a.pre_recovery_tcp_seconds and not a.recovery_cycles:p.error('Pre-outage TCP requires recovery cycles')
    if len(a.followup_congestion)>2:p.error('At most two separate followup measurements')
    args=[sys.executable,str(ROOT/'run_link_trial.py'),a.case,
          '--rf-plan',a.rf_plan,
          '--fixed-rx-shift','1','--software-fo','--ldpc-input-shift','0',
          '--mcs-ceiling',str(a.mcs_ceiling),'--tx-backoff','26','--streams','1',
          '--gnb-rx-burst-limit',str(a.gnb_rx_burst_limit),
          '--pdcp-reordering-ms',str(a.pdcp_reordering_ms),
          '--rlc-poll-stage',a.rlc_poll_stage,'--rlc-poll-highest',
          '--seconds',str(a.seconds),'--congestion',a.congestion,'--direction',a.direction]
    if a.recovery_cycles:args+=['--recovery-cycles',str(a.recovery_cycles),'--outage-seconds',str(a.outage_seconds)]
    if a.pre_recovery_tcp_seconds:args+=['--pre-recovery-tcp-seconds',str(a.pre_recovery_tcp_seconds)]
    for congestion in a.followup_congestion:args+=['--followup-congestion',congestion]
    if a.ue_sync_iq_gain2:args+=['--ue-sync-iq-gain2']
    if a.prach_linear_amp is not None:args+=['--prach-linear-amp',str(a.prach_linear_amp)]
    if a.fo_phase_continuous:args+=['--fo-phase-continuous']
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
        if not a.gnb_ul_outcome_diag or a.recovery_cycles or a.followup_congestion or a.seconds>120:p.error('Receive control diagnostic requires one bounded <=120s generation')
        args+=['--gnb-rx-control-value',str(a.gnb_rx_control_value)]
    if a.ue_freeze_frequency_loop:
        if not a.fo_phase_continuous or a.prach_linear_amp is None or a.recovery_cycles or a.followup_congestion or a.seconds>120:p.error('Frozen PI diagnostic requires registered FO and one bounded <=120s generation')
        args+=['--ue-freeze-frequency-loop']
    if a.dry_run:args.append('--dry-run')
    else:
        suffixes=['-tcp','-control']
        if a.pre_recovery_tcp_seconds:suffixes+=['-before-outage-tcp']
        suffixes+=['-followup'+str(i)+'-tcp' for i in range(1,len(a.followup_congestion)+1)]
        for suffix in suffixes:
            if (ROOT/'evidence'/(a.case+suffix)).exists():
                p.error('Case already exists; choose a new name')
    done=subprocess.run(args,cwd=ROOT)
    if done.returncode:return done.returncode
    if a.dry_run:return 0
    result=json.loads((ROOT/'evidence'/(a.case+'-tcp')/'result.json').read_text(encoding='utf-8'))
    outcome=json.loads((ROOT/'evidence'/(a.case+'-control')/'outcome.json').read_text(encoding='utf-8'))
    report=evaluate_acceptance(result,outcome,a,ROOT/'evidence')
    (ROOT/'evidence'/(a.case+'-control')/'profile-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    return 0 if report['acceptance_passed'] else 2


if __name__=='__main__':
    raise SystemExit(main())
