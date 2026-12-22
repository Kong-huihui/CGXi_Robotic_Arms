"""Summarize completed receiver evidence; no RF actions or peak selection."""
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def read_case(case,udp=False):
    p=ROOT/'evidence'/(case+('-udp' if udp else '-tcp'))/'result.json';r=load(p)
    o=load(ROOT/'evidence'/(case+'-control')/'outcome.json')
    row={'case':case,'direction':r['direction'],'protocol':r['protocol'],'congestion':r['congestion'],
        'receiver':r['receiver'],'sender':r['sender'],'receiver_Mbps':r.get('receiver_mbps'),
        'full_window':r.get('full_window'),'error':r.get('error'),'client_exit':r['client_exit'],
        'application_paced_tcp_mbps':r.get('application_paced_tcp_mbps'),
        'measurement_scope':r.get('measurement_scope','Unlimited TCP capacity test' if not udp else 'UDP offered-load diagnostic'),
        'cleanup':o['cleanup'],'controller_failure':o.get('failure'),
        'receiver_evidence':str(p.relative_to(ROOT)),'receiver_evidence_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),
        'gnb_rx_cold_verified':o.get('gnb_rx_burst_final',{}).get('passed'),
        'ul_cold_verified':o.get('gnb_ul_outcome_final',{}).get('passed'),
        'ue_table_cold_verified':o.get('ue_ul_table_final',{}).get('verified')}
    if udp:
        reconciled=load(HERE/'udp253-reconciled.json')
        assert reconciled['sources_sha256']['result.json']==row['receiver_evidence_sha256']
        row['original_reported_receiver']=row['receiver']
        row['receiver']=reconciled['receiver'];row['receiver_Mbps']=reconciled['receiver_Mbps']
        row['udp_counter_reconciliation']=reconciled['counter_audit']
        row['reconciliation_evidence']='audit_resync_20261114/timing/ul_profile_delivery_20261119/udp253-reconciled.json'
    return row

def main():
    cases=[read_case('ulstable54_251_20261119'),read_case('dlrecover54_252_20261119'),
        read_case('uludp20_253_20261119',True),read_case('ulcubic54_254_20261119'),read_case('ulcubic20_255_20261119')]
    service=load(ROOT/'audit_validity_20261114/ulstable54_251_20261119-service-window.json')
    recovery=load(ROOT/'evidence/dlrecover54_252_20261119-recovery/result.json');cycle=recovery['cycles'][0]
    report={'schema':1,'profile':'dl5ul4, gNB receive x8, UL table0, lower135PRB, n78inband100MHz/SISO',
        'case_results':cases,'ul900s':{k:service[k] for k in ('sampled_continuity','UE_event_observation','receiver_interval_accounting','full_profile_acceptance_passed')},
        'normal_outage_recovery':{'passed':recovery['passed'],'actual_off_seconds':cycle['actual_off_seconds'],
            'after_gnb_restart_to_ping_seconds':cycle['recovery_wall_seconds'],
            'same_ue_process':cycle['resynchronization_evidence']['same_ue_process'],
            'recovery_kind':cycle['resynchronization_evidence']['recovery_kind'],
            'rrc_context_preserved':False,'fresh_security':cycle['security_after_recovery']['state_verified'],
            'fresh_PDCP':cycle['pdcp_after_recovery']['state_verified'],
            'fresh_UL_RRC':cycle['ul_config_after_recovery']['received_ul_after_outage']['state_verified'],
            'TDD_retained_or_received':cycle['ul_config_after_recovery']['tdd_retained_or_received']['verified'],
            'fresh_TDD_present':cycle['ul_config_after_recovery']['fresh_tdd_present'],
            'restarted_gnb_TDD_verified':cycle['gnb_tdd_after_recovery']['verified']},
        'selected_receive_scale':{'x8':True,'TX_changed_by_candidate':False,'all_process_RX_clipping_counter_required_zero':True},
        'rejected_more_UL':{'case':'ultdd36_250_20261119','receiver_Mbps':2.190713332747244,'adopted':False,
            'reason':'Native3DL6UL had special-slot DTX and adaptiveMCS0; additional nominalUL slots did not yield actual capacity'},
        'failed_unlimited_CUBIC':{'case':'ulcubic54_254_20261119','full_receiver_result':False,'client_exit':124,
            'sender_retransmits':624,'TCP_RTT_median_ms':483.853,'TCP_RTT_max_ms':786.708,
            'observed_resync_or_T310':False,'active_NIC_drop_errors':0,
            'observation':'Sender stops progressing around46s; gNBUL counters subsequently stop. Cause not uniquely established; do not declare algorithm alone causal or allTCP workloads reliable.'},
        'boundaries':['Sequential UL/DL tests, not simultaneous saturation or robot image-frame validation',
            '900s new-profile observation is separate from old3600sDL; no combined uptime claim',
            'UDP offered bitrate is not received bitrate; inspect receiver loss/jitter',
            'BBR and CUBIC are separate realTCP measurements; neither changes radio CRC/HARQ',
            'No50MbpsUL or200MbpsDL achievement claimed unless actually measured',
            'No RF EVM/ACLR/absolute power or full3GPP conformance certification'],
        'standards_scope_file':'audit_resync_20261114/timing/ul_profile_delivery_20261119/standards-business-scope.json'}
    (HERE/'final-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'cases':[{k:r[k] for k in ('case','receiver_Mbps','full_window','cleanup','controller_failure')} for r in cases],
        'recovery':report['normal_outage_recovery']}))

if __name__=='__main__':main()
