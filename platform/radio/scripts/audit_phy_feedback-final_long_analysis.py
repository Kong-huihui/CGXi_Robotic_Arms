"""Local-only final long-run analysis; run explicitly after raw collection."""
import argparse
import bisect
import collections
import contextlib
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'audit_harq_link'))
sys.path.insert(0, str(ROOT / 'audit_phy_feedback'))
from correlate import read_trace
from compact_case_metrics import transport_delta


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def continuity(case):
    base = ROOT / 'private_snapshots/recent' / case
    result = load(ROOT/'evidence'/(case+'-tcp')/'result.json')
    control = load(ROOT/'evidence'/(case+'-control')/'outcome.json')
    assert result['direction'] == 'dl' and result['protocol'] == 'TCP'
    start = result['started_unix']
    duration = result['requested_seconds']
    manifests = {role:load(base/role/'manifest.json') for role in ('gnb','ue')}
    sessions = {role:load(base/role/'session.json') for role in ('gnb','ue')}
    identity = {}
    for role in ('gnb','ue'):
        before = result['transport_before']['radio_threads'][role]
        after = result['transport_after']['radio_threads'][role]
        keys = ('pid','process_start_ticks','boot_id','exe_sha256')
        identity[role] = {'same_process_identity':all(k in before and before[k] == after.get(k) for k in keys),
                          'before':{k:before.get(k) for k in keys},'after':{k:after.get(k) for k in keys},
                          'session':sessions[role]}
    ue_offset = control['pre_rf_clock_calibration']['ue']['selected']['host_ahead_seconds']
    traces, _ = read_trace(base/'ue/radio.log','ue',ue_offset)
    traces.sort(key=lambda x:x['line'])
    active = [r for r in traces if start <= r['corrected_wall_s'] <= start+duration]
    assert active, 'No active UE diagnostics for continuity bounds'
    line_min, line_max = min(r['line'] for r in active), max(r['line'] for r in active)
    lines = [r['line'] for r in traces]
    text = (base/'ue/radio.log').read_text(encoding='utf8',errors='replace')
    patterns = {
        'sync_detection':'Starting sync detection', 'synchronized':'UE synchronized!',
        'rx_alignment':'Resynchronizing RX by', 't310_expired':'Timer T310 expired',
        'rrc_idle':'RRC moved into IDLE state', 'pbch_error':'Error decoding PBCH!',
        'rf_write_failure':'Failed to write to RF', 'write_queue_full':'Write queue full',
        'assertion':'Assertion', 'ul_config_consistency':'ul config consistency',
        'no_active_codeword':'no active cw', 'invalid_ldpc_parameters':'invalid parameters'}
    counts = {k:{'all_session':0,'within_measurement_diagnostic_line_span':0} for k in patterns}
    examples = collections.defaultdict(list)
    for number,line in enumerate(text.splitlines(),1):
        for key,pattern in patterns.items():
            if pattern not in line:
                continue
            inside = line_min <= number <= line_max
            counts[key]['all_session'] += 1
            counts[key]['within_measurement_diagnostic_line_span'] += inside
            if len(examples[key]) < 6:
                pos = bisect.bisect_left(lines,number)
                near = min(traces[max(0,pos-1):min(len(traces),pos+1)],key=lambda a:abs(a['line']-number))
                examples[key].append({'line':number,'inside_line_span':inside,
                                      'nearest_trace_time_s':near['corrected_wall_s']-start})
    raw_gnb = (base/'gnb/radio.log').read_text(encoding='utf8',errors='replace')
    mcs_rntis = sorted(set(re.findall(r'UE ([0-9a-f]+): dlsch_rounds',raw_gnb)))
    ue_stats_rntis = sorted(set(re.findall(r'UE \d+ RNTI ([0-9a-f]+) stats sfn',text)))
    critical_names = ('nr-softmodem','nr-uesoftmodem','liboai_dpdkrfdevif.so','libdpdkrf.so','libldpc.so','libdfts.so')
    compare = {}
    for role,m in manifests.items():
        prior = load(ROOT/'private_snapshots/recent/rlcon167'/role/'manifest.json')
        current_hash = {Path(p).name:v for p,v in m['mapped_libraries'].items() if Path(p).name in critical_names}
        old_hash = {Path(p).name:v for p,v in prior['mapped_libraries'].items() if Path(p).name in critical_names}
        compare[role] = {'critical_mapped_hashes':current_hash,'critical_equal_167':current_hash==old_hash,
                         'env_changes_vs167':{k:[prior['env'].get(k),m['env'].get(k)]
                                             for k in set(m['env'])|set(prior['env']) if prior['env'].get(k)!=m['env'].get(k)},
                         'experiment_options':m.get('experiment_options'),
                         'command':m['command']}
    sender = load(ROOT/'evidence'/(case+'-tcp')/'server.json')
    streams = [r['streams'][0] for r in sender['intervals']]
    small = [r for r in streams if r.get('snd_cwnd',float('inf')) <= 5792]
    longest = current = 0
    previous_end = None
    for r in small:
        current = current+1 if previous_end is not None and abs(r['start']-previous_end)<.005 else 1
        longest = max(longest,current)
        previous_end = r['end']
    answer = {'case':case,'direction':'dl','receiver_mbps':result['receiver_mbps'],
              'receiver_seconds':result['receiver']['seconds'],'tcp_retransmits':result['sender'].get('retransmits'),
              'full_window':result['full_window'],'identity':identity,'ue_event_counts':counts,
              'ue_event_examples':dict(examples),'gnb_stats_rntis':mcs_rntis,'ue_stats_rntis':ue_stats_rntis,
              'active_UE_diagnostic_line_span':[line_min,line_max],
              'active_UE_diagnostic_time_span_s':[min(r['corrected_wall_s'] for r in active)-start,max(r['corrected_wall_s'] for r in active)-start],
              'comparison_to167':compare,'transport':transport_delta(result),
              'tcp_interval_tail_checks':{'zero_sender_intervals':sum(r['bytes']==0 for r in streams),
                                           'cwnd_at_most4mss_samples':len(small),'longest_consecutive_small_cwnd_samples':longest,
                                           'max_sampled_rtt_us':max(r.get('rtt',0) for r in streams),
                                           'small_cwnd_intervals':[{'start':r['start'],'end':r['end'],'rtt_us':r.get('rtt'),
                                                                    'bytes':r['bytes'],'retransmits':r.get('retransmits',0)} for r in small]},
              'limitations':['Startup RX realignment is expected and is not a post-attachment resynchronization.',
                             'Measurement event placement uses the range of diagnostic log lines; events near its endpoints require timestamp/session context. Nearest trace times for startup/shutdown are not their actual wall times.',
                             'Identical PID/start/boot/hash at both endpoints plus no-restart supervisor receipt support one process per run, not continuous absence of all internal protocol faults.',
                             'Small endpoint cwnd within one second does not mean it was small for the full interval. BBR CC_INFO observer is analyzed independently by vendor_rf_audit.',
                             'UE port1 is undrained in SISO and its missed packets are not active-port RX losses.'],
              'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in [base/'gnb/radio.log',base/'ue/radio.log',ROOT/'evidence'/(case+'-tcp')/'result.json',Path(__file__)]}}
    target=Path(__file__).with_name(case+'-continuity.json')
    target.write_text(json.dumps(answer,indent=2)+'\n',encoding='utf8')
    return answer


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case',default='long170',nargs='?')
    parser.add_argument('--continuity-only',action='store_true')
    args=parser.parse_args()
    assert re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',args.case)
    started=time.monotonic()
    report=continuity(args.case)
    print(json.dumps({'stage':'continuity','case':args.case,'seconds':time.monotonic()-started,
                      'receiver_mbps':report['receiver_mbps'],
                      'same_process':{r:v['same_process_identity'] for r,v in report['identity'].items()},
                      'ue_event_counts':report['ue_event_counts']},ensure_ascii=False),flush=True)
    if args.continuity_only:
        return
    import summarize_trace
    import compare_mac_cases
    import compact_case_metrics
    import compare_long_fo
    import analyze_pdcp_groups
    for name,fn in [('mac',lambda:compare_mac_cases.analyze(args.case)),
                    ('harq',lambda:summarize_trace.analyze(args.case,True)),
                    ('compact',lambda:compact_case_metrics.analyze(args.case)),
                    ('pdcp',lambda:analyze_pdcp_groups.analyze(args.case))]:
        with contextlib.redirect_stdout(io.StringIO()):
            fn()
        print(json.dumps({'stage':name,'elapsed_s':time.monotonic()-started}),flush=True)
    temporal=compare_long_fo.analyze(args.case)
    target=ROOT/'audit_harq_link'/(args.case+'-minute-compact.json')
    target.write_text(json.dumps(temporal,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'stage':'complete','elapsed_s':time.monotonic()-started,
                      'receiver_mbps':temporal['receiver_mbps'],
                      'MCS19':temporal['mcs19_5000_sample_windows'],
                      'harq':temporal['all_session_harq_counts'],'pdcp':temporal['pdcp_late_records'],
                      'transport':temporal['transport_deltas'],'steady_mac':temporal['steady_mac']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
