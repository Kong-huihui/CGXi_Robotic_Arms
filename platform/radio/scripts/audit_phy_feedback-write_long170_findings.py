"""Consolidate completed local final evidence; never connects or starts RF."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def read(name):return json.loads((ROOT/name).read_text(encoding='utf8'))
current=read('audit_harq_link/long170-compact-metrics.json')
prior=read('audit_harq_link/rlcon167-compact-metrics.json')
continuity=read('audit_phy_feedback/long170-continuity.json')
minute=read('audit_harq_link/long170-minute-compact.json')
windows=read('evidence/long170-tcp/receiver-windows.json')
result=read('evidence/long170-tcp/result.json')
pdcp=read('audit_harq_link/long170-pdcp-groups.json')
post=read('audit_timing/final_postflight/long170-result.json')
assert result['full_window'] and result['direction']=='dl' and result['protocol']=='TCP'
assert post['status']=='passed'
assert len(windows['successive_60_interval_windows'])==20
assert all(x['receiver_mbps']>100 for x in windows['successive_60_interval_windows'])

def metrics(case,x,duration):
    port=x['transport_deltas']['radio']['gnb']['0']
    crc=x['first_transmission_mcs']['19']
    return {'case':case,'duration_s':duration,'receiver_mbps':x['tcp']['receiver_mbps'],
            'tcp_retransmits':x['tcp_retransmits'],'pdcp_late_records':x['pdcp_late_records'],
            'tcp_retransmits_per_second':x['tcp_retransmits']/duration,
            'sampled_MCS19_RV0':dict(crc,fraction=crc['crc_fail']/crc['n']),
            'sampled_feedback_path_failures':x['harq_chain_counts'].get('ack_generated_but_feedback_path_failed',0),
            'gnb_imissed':port['imissed'],'gnb_received_packets':port['ipackets'],
            'gnb_imissed_per_second':port['imissed']/duration,
            'gnb_missed_fraction_received_plus_missed':port['imissed']/(port['imissed']+port['ipackets']),
            'steady_mac':x['steady_mac']}

output={
    'scope':'Complete collected long1701200s downlink compared with prior600s167; local analysis only. No further RF or deployment.',
    'decision':'The measured continuous20minute single-stream BBR downlink meets>100Mbps, including everyminute and every rolling60interval window. This is finite acceptance evidence, not a claim of loss-free radio, symmetricUL100Mbps,200Mbps restoration or unattendedresynchronization.',
    'final_receiver':result['receiver'],
    'receiver_mbps':result['receiver_mbps'],
    'windows':{'minute_count':20,'minutes_above100':20,
               'minimum_nonoverlap_minute_mbps':min(x['receiver_mbps']for x in windows['successive_60_interval_windows']),
               'minimum_rolling60':windows['minimum_rolling_60_interval_window'],
               'final_minus_interval_bytes':windows['final_minus_interval_bytes']},
    'comparison':[metrics('rlcon167',prior,600),metrics('long170',current,1200)],
    'continuity':{
        'same_process_identities':{r:x['same_process_identity']for r,x in continuity['identity'].items()},
        'sessions':{r:x['session']for r,x in continuity['identity'].items()},
        'gnb_rntis':continuity['gnb_stats_rntis'],'ue_rntis':continuity['ue_stats_rntis'],
        'event_counts':continuity['ue_event_counts'],
        'postflight_status':post['status'],
        'interpretation':'One initialsync andRXalignment, no measurement-periodresync/T310/IDLE, one shutdownIDLE. NoRFwritefailure/reorderqueueassert/ULconfig/LDPCparameterfault.535PBCH errors occurred without droppingconnection. These faults are not erased from the success claim.'},
    'configuration_comparison':continuity['comparison_to167'],
    'configuration_note':'Main/adapter/lower/DFT/LDPC mappedcriticalhashes andexperimentenv match167 on bothhosts.170explicitly selectsPDCP100ms and addsASN1 verification logging;167alreadyused100ms implicitly. Thus this is a repeated workingprofile with strongerstateverification, not a claim that everyinput byte/loggingoption is identical.',
    'collector_all_clean':all(x['all_accepted_parsed_and_read'] and x['sequence_unique'] and not x['any_reported_drop_or_io_error'] for x in current['collector_accounting'].values()),
    'harq_class_counts':current['harq_chain_counts'],
    'mcs19_first5000_vs_rest':minute['mcs19_5000_sample_windows'],
    'matched_fullTB118896_phase':[x for x in current['mcs_tbs_phase_rv0'] if x['mcs']==19 and x['tbs_bits']==118896],
    'tcp_pdcp':{
        'TCP_retransmits':current['tcp_retransmits'],'unique_PDCP_late':current['pdcp_unique_late_counts'],
        'difference':current['tcp_retransmits']-current['pdcp_unique_late_counts'],'PDCP_late_groups':pdcp['rx_deliv_groups'],
        'short_RTO_group':[x for x in pdcp['groups']if 790<x['time_approx_s'][0]<800],
        'interpretation':'367latePDCPpackets around796.526s coincide with367TCPretx in796.002–797.000s and theonlyzero-new-sender-byte interval; observer sees a brief1MSS/RTO entry, followed byrecovery. The other RTO-entry retransmission makes368 locally; exact packetmapping is not available. No multi-secondProbeRTT/0.26Mbpsserialtail signature appeared.'},
    'minute_summary':[{'start_s':x['start_s'],'receiver_mbps':x['receiver_mbps'],
                       'MCS19_n':x.get('mcs19_n',0),'MCS19_fail':x.get('mcs19_fail',0),
                       'feedback_path_fail':x.get('ack_generated_but_feedback_path_failed',0),
                       'PDCP_late_approx':x.get('pdcp_late_approx',0),'TCP_retransmits':x.get('tcp_retransmits',0)}for x in minute['sixty_second_bins']],
    'interpretation':[
        'SampledMCS19CRC failure is similar to167:0.429% versus0.405%, and it remainslow throughoutthe20minutes. There is no monotoniclate-runPHYcollapse; thelasttwo minutes deliver116.95/114.85Mbps.',
        'Comparedwith167 thegNBhostmissfraction rises0.161%→0.251%, steadyDTXrate about5.62→9.76/s, finalHARQabort1.15→2.17/s andTCPretransmit6.76→11.62/s. The20minute goodput stillremains above100 in all60s windows. This is recoveryunderresidualloss, not eliminationof thelossmechanism.',
        'Theworstminute480–540s has2020PDCPoldpacketdiscards and2020TCPretransmits, with106.08Mbps goodput. Strong count/time association identifies the dominant residualpacketloss path but does not uniquely locate why theprecedingRLCgap occurred.',
        'ActualGTP socketdropdeltas are0 for bothgNB/UPF, andUEconsumedbank0imissed0. UndrainedUEbank1misses are expected. gNBIQpacketmisses, sampledfeedbackfailures, oddslot0fullTBerrors andPBCHerrors remain futureinvestigationtargets.',
        'TheRLC ON strategy is retained because itscompleteprofile passes repeated600s/1200s andCUBICtests, supported byofflineactualRLCfixtures. No livepoll-selectedSNtrace proves that eachshortrecovery exercised thechangedbranch.',
        'Futurehigh-value work remains boundedrealfailedMCS20/21IQ/LLRreplay andfirstbadULtimestamp/barriergeneration tracing; neitherwasdeployed during thisfinaltest.'
    ],
    'limitations':[
        'SFN%31 sampling is deterministic, not independent and not wholepopulationBLER. Whole-sessionMCS19n42903includes5eventsoutside thecalibratedTCPwindow; minuteanalysisuses42898.',
        'ACKgeneration records establishdigitalcompletion, not timelyactualRFemission.381incompletechains remainunknown;5configurationmismatches are retained withoutclaiming auniquerootcause.',
        'PDCP bins are approximately aligned using asynchronousHARQ logs. TCPRTT/BBRobservations are not applicationorrobotcontrolpacket latency tests.',
        'UL171 remains11.75Mbps; theconditional82.944Mbps zero-overheadULbound appliesonlyto thepresentone-layer135PRB/TDDconstraints, nothardwarecapability.',
        'Initialattach failure172 andtheunfixedPointA reset/resynchronizationpath remain availabilitylimitations. Aconnected20minute sessiondoesnotvalidateunattendedrecovery.'
    ],
    'source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in [
        'audit_harq_link/long170-compact-metrics.json','audit_harq_link/long170-minute-compact.json',
        'audit_phy_feedback/long170-continuity.json','audit_harq_link/long170-pdcp-groups.json',
        'evidence/long170-tcp/result.json','evidence/long170-tcp/receiver-windows.json',
        'audit_timing/final_postflight/long170-result.json','audit_vendor_rf/long170_final_observer_report.json']}
}
path=Path(__file__).with_name('long170-final-findings.json')
path.write_text(json.dumps(output,indent=2)+'\n',encoding='utf8')
print(json.dumps({'path':str(path),'receiver_mbps':output['receiver_mbps'],'minutes_above100':20,'collector_all_clean':output['collector_all_clean']}))
