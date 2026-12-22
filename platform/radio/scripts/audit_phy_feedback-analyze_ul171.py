"""Read-only local UL evidence. Direction is explicit: UE client is TCP sender."""
import bisect
import collections
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'audit_harq_link'))
from correlate import read_trace
from compact_case_metrics import transport_delta


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def tcp_summary(path):
    data = load(path)
    streams = [x['streams'][0] for x in data['intervals']]
    output = {'sender_congestion': data['end'].get('sender_tcp_congestion'),
              'sender': data['end']['sum_sent'], 'receiver': data['end']['sum_received']}
    for field in ('rtt', 'snd_cwnd', 'snd_wnd'):
        values = [x[field] for x in streams if field in x]
        if values:
            output[field] = {'n': len(values), 'min': min(values), 'median': statistics.median(values), 'max': max(values)}
    output['zero_sender_intervals'] = sum(x['bytes'] == 0 for x in streams)
    output['samples_rwnd_below_cwnd'] = sum(x.get('snd_wnd', float('inf')) < x['snd_cwnd'] for x in streams)
    return output


def main():
    case = 'ul171'
    logs = ROOT / 'private_snapshots/recent' / case
    evidence = ROOT / 'evidence' / (case + '-tcp')
    result = load(evidence / 'result.json')
    assert result['direction'] == 'ul'
    outcome = load(ROOT / 'evidence' / (case + '-control') / 'outcome.json')
    offset = outcome['pre_rf_clock_calibration']['gnb']['selected']['host_ahead_seconds']
    traces, _ = read_trace(logs / 'gnb/radio.log', 'gnb', offset)
    traces.sort(key=lambda x:x['line'])
    trace_lines = [x['line'] for x in traces]
    start = result['started_unix']
    source = (logs / 'gnb/radio.log').read_text(encoding='utf8', errors='replace')
    pattern = re.compile(r'UE ([0-9a-f]+): ulsch_rounds (\d+)/(\d+)/(\d+)/(\d+), ulsch_errors (\d+), ulsch_DTX (\d+), BLER ([\d.]+) MCS \((\d+)\) (\d+) \(Qm (\d+).*? NPRB (\d+) SNR ([\d.-]+).*? CCE fail (\d+), goodput ([\d.]+) Mbps')
    rows = []
    frame = None
    for number, line in enumerate(source.splitlines(), 1):
        m = re.search(r'Frame.Slot (\d+)\.(\d+)', line)
        if m:
            frame, slot = map(int, m.groups())
        m = pattern.search(line)
        if not m:
            continue
        assert frame is not None
        v = m.groups()
        i = bisect.bisect_left(trace_lines, number)
        near = min(traces[max(0,i-1):min(len(traces),i+1)], key=lambda a:abs(a['line']-number))
        relative = near['corrected_wall_s'] - start + ((frame-near['f']+512)%1024-512)*.01 + (slot-near['s'])*.0005
        rows.append({'line': number, 'frame': frame, 'time_approx_s': relative, 'rnti': v[0],
                     'rounds': list(map(int, v[1:5])), 'errors': int(v[5]), 'dtx': int(v[6]),
                     'bler_ema': float(v[7]), 'mcs_table': int(v[8]), 'mcs': int(v[9]), 'qm': int(v[10]),
                     'last_grant_prb': int(v[11]), 'snr_db': float(v[12]), 'cce_fail': int(v[13]),
                     'goodput_ema_mbps': float(v[14])})
    intervals = []
    for a,b in zip(rows, rows[1:]):
        if a['rnti'] != b['rnti']:
            continue
        dt = ((b['frame']-a['frame'])%1024)*.01
        if not 0 < dt <= 2:
            continue
        intervals.append({'start_s': a['time_approx_s'], 'end_s': b['time_approx_s'], 'seconds': dt,
                          'rounds_delta': [y-x for x,y in zip(a['rounds'],b['rounds'])],
                          'errors_delta': b['errors']-a['errors'], 'dtx_delta': b['dtx']-a['dtx'],
                          'mcs_end':b['mcs'], 'bler_end':b['bler_ema'], 'last_grant_prb':b['last_grant_prb']})
    loaded = [x for x in rows if 0 <= x['time_approx_s'] < 60]
    interior = [x for x in intervals if x['start_s'] >= 0 and x['end_s'] <= 60]
    secs = sum(x['seconds'] for x in interior)
    delta = [sum(x['rounds_delta'][i] for x in interior) for i in range(4)]
    tcp = tcp_summary(evidence / 'client.json')
    historical = {name:tcp_summary(ROOT/'evidence/supplier-20261103'/(name+'_client.json'))
                  for name in ('tcp_ul_1','tcp_ul_2')}
    ue_source = (logs/'ue/radio.log').read_text(encoding='utf8',errors='replace')
    late = {}
    for role in ('gnb','ue'):
        txt=(logs/role/'radio.log').read_text(encoding='utf8',errors='replace')
        counts=[int(a) for a,b,c in re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',txt)
                if int(a)<int(b) and int(c)==0]
        late[role]={'records':len(counts),'unique_count':len(set(counts))}
    report = {'case':case,'direction':'ul','receiver_mbps':result['receiver_mbps'],
              'full_window':result['full_window'], 'receiver':result['receiver'], 'sender':result['sender'],
              'tcp':tcp,'historical_tcp':historical,'transport':transport_delta(result),
              'pdcp_old_discards':late,
              'loaded_mac':{'samples':len(loaded),'mcs_histogram':dict(collections.Counter(x['mcs'] for x in loaded)),
                            'last_grant_prb_histogram':dict(collections.Counter(x['last_grant_prb'] for x in loaded)),
                            'bler_median':statistics.median(x['bler_ema'] for x in loaded),
                            'snr_db_range':[min(x['snr_db'] for x in loaded),max(x['snr_db'] for x in loaded)],
                            'goodput_ema_median':statistics.median(x['goodput_ema_mbps'] for x in loaded)},
              'interior_mac':{'seconds':secs,'rounds_delta':delta,'new_grants_per_s':delta[0]/secs,
                              'retx_grants_per_s':sum(delta[1:])/secs,'errors':sum(x['errors_delta'] for x in interior),
                              'dtx':sum(x['dtx_delta'] for x in interior),
                              'round1_over_round0':delta[1]/delta[0],
                              'exact_640_new_64_retx_128frame_windows':sum(x['rounds_delta']==[640,64,0,0] for x in interior),
                              'intervals':len(interior)},
              'loss_episodes':[x for x in interior if x['errors_delta'] or x['dtx_delta']],
              'config_evidence':{
                  'carrier_prbs':273, 'initial_ul_bwp_riv':1099, 'decoded_bwp_start_prbs':0,'decoded_bwp_length_prbs':273,
                  'both_cached_own_vendor_blacklist':[135,136,137,138],
                  'contiguous_free_ranges_ignoring_other_allocations':[[0,134],[139,272]],
                  'range_lengths':[135,134],
                  'tdd_5ms':{'full_dl_slots':7,'full_ul_slots':2,'mixed_dl_symbols':6,'mixed_ul_symbols':4},
                  'current_mcs7_table1':{'qm':4,'code_rate_times1024':490,'same_coding_as_table0_mcs':13},
                  'conditional_UL_ideal_upper_bound_mbps':135*12*8*(2*14+4)/.005/1e6,
                  'conditional_UL_bound_formula':'135 PRB *12 subcarriers/PRB *8 bits/RE *1 layer *(2*14+4) ULsymbols /0.005 s /1e6 =82.944 Mbps',
                  'upper_bound_assumptions':'One layer, at most135contiguousPRBs after the central blacklist, two14symbol ULslots plus4mixedULsymbols per5ms,8bits/RE, code rate1, zeroDMRS/control/TCP overhead. This deliberately generous82.944Mbps bound is below100. It is conditional on retaining those resource constraints, not a hardware maximum.',
                  'conditional_UL_bound_sources':[
                      {'path':'private_snapshots/bearer_audit/link-gnb.conf','lines':[21,24,144,147,148],'supports':'Cached own onePUSCHport, central135–138blacklist andTDDpattern. Exact currentrun.conf was not downloaded in this read-onlyanalysis.'},
                      {'path':'private_snapshots/bearer_audit/link-vendor_gnb.conf','lines':[20,23,143,146,147],'supports':'Supplier cached config has the sameoneport, blacklist andTDDpattern.'},
                      {'path':'private_snapshots/recent/ul171/gnb/radio.log','lines':[16,29,32,33,34,44,45,46],'supports':'Actualrun oneRX/TX, fourblacklistedPRBs,5ms period,2fullULslots and4mixedULsymbols; mixedslot string has14symbols.'},
                      {'path':'private_snapshots/recent/ul171/ue/radio.log','lines':[414,421,2870,2871,2873,2934],'supports':'ActualreceivedRRC UL273PRB/RIV1099, contiguousresourceType1, qam256,maxRank1,activeBWP0.'},
                      {'path':'audit_timing/gnb/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c','lines':[68,75,113,134],'supports':'get_max_rb_range selects largest contiguous unblocked run;type1allocation comment. Blacklist135–138 partitions0..272 into0..134(135RB)and139..272(134RB).'},
                      {'path':'audit_vendor_rf/link_adaptation_gnb/common/utils/nr/nr_common.h','lines':[26],'supports':'NR_NB_SC_PER_RB=12.'},
                      {'path':'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c','lines':[1955,2043,2054],'supports':'ULtable1selectsTable_51312; maxmodulation order8bits/RE.'}
                  ],
                  'bsr_periodic_sf':5,'bsr_retx_sf':80,'srs_period_slots':160,'srs_offset':8,
                  'actual_log_blacklisted_prbs':4,
                  'current_config_file_not_locally_copied':'Current log confirms 4 blacklisted PRBs; exact positions are from unchanged cached config, not a new remote read.'},
              'findings':[
                  'UL remains 11.75 Mbps, below both the prior 20 Mbps UL result and the 100 Mbps DL target. No UL>=100 claim is justified.',
                  'MAC goodput about12.35Mbps and stable table1MCS7 (16QAM R490/1024) support a low scheduled UL service rate. High reported successful PUSCH SNR does not establish CRC-free payload quality.',
                  '135 PRB last grants are consistent with the four central blacklisted PRBs splitting a273RB BWP; supplier cached config has the same blacklist, so this is a common capacity restriction, not proven cause of the historical difference.',
                  'A future symmetricUL100Mbps goal requires reviewing resources: under the present one-layer135PRB/TDD constraints, even an overhead-free uncoded256QAM upper bound is82.944Mbps. Removing blacklists or changingTDD was not attempted or authorized in this analysis.',
                  'Most steady windows have exactly640 new and64 first retransmission grants per1.28s. This regularity suggests measuring UL failure phase/TDA; it does not establish a specific slot or SRS collision. SRS80ms alone has a different event rate.',
                  'No sampled advertised receiver-window limit and no TCP retransmits were observed. Small BBR cwnd can track the low delivery rate; these endpoint samples cannot prove the TCP/application supply never limits grants.',
                  'Historical tests used CUBIC, had20.1–20.2Mbps receivers, much larger queue/RTT and no TCP retransmits. No contemporaneous loaded UL MCS/BSR/rbStart/TDA trace is locally available. The historical table0MCS21/NPRB5 selected radio line may be DL ACK traffic and cannot be assigned to the UL load.',
                  'Next read-only/diagnostic step is aggregate new/retx UL grants, BSR-estimated pending, rbStart/rbSize/TDA/MCS and CRC/DTX by frame/slot; compare algorithms only after that. No RF or configuration action performed.'
              ],
              'limitations':[
                  'NPRB and MCS are periodic latest-state snapshots, not grant-weighted averages; BLER and goodput are EWMAs.',
                  'MAC times are approximately aligned by frame and nearby asynchronous HARQ trace events. Interior totals intentionally exclude boundary windows.',
                  'The deployed HARQ link trace observes UE DL decoding and feedback, not gNB UL codeblock decoding. Its DL CRC distribution must not be mislabeled as PUSCH errors.',
                  'PDCP200 tested earlier was downlink UE reception; this UL run uses explicit100 and does not test uplink100Mbps.'
              ],
              'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in [logs/'gnb/radio.log',logs/'ue/radio.log',evidence/'client.json',evidence/'result.json',Path(__file__)]}}
    target=Path(__file__).with_name('ul171-findings.json')
    target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps({k:report[k]for k in ('receiver_mbps','loaded_mac','interior_mac','loss_episodes','transport','pdcp_old_discards')},indent=2))


if __name__=='__main__':
    main()
