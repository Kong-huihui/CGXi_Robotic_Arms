"""Read-only service evidence: full receiver window, sampled process continuity,
and exact UE event counts inside timestamped diagnostic bounds. No RF actions.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analyze_tcp_windows import summarize

ANSI = re.compile(rb'\x1b\[[0-9;]*m')
EVENTS = {
    't310_expired': re.compile(rb'\[NR_RRC\].*Timer T310 expired'),
    'idle_transition': re.compile(rb'\[NR_RRC\].*RRC moved into IDLE state'),
    'resync_detection': re.compile(rb'\[NR_PHY\]\s+Starting re-sync detection for target Nid_cell'),
    'rx_alignment': re.compile(rb'\[PHY\]\s+Resynchronizing RX by'),
    'rrc_setup_fallback': re.compile(rb'\[NR_RRC\].*Recived RRCSetup in response to RRCReestablishment request'),
    'pbch_decode_error': re.compile(rb'\[PHY\].*Error decoding PBCH!'),
    'assertion': re.compile(rb'^Assertion'),
}


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def analyze(case):
    assert re.fullmatch(r'[A-Za-z0-9_-]+', case)
    base = ROOT/'evidence'
    data = base/(case+'-tcp')
    control = base/(case+'-control')
    result, outcome = load(data/'result.json'), load(control/'outcome.json')
    profile = load(control/'profile-acceptance.json')
    client = load(data/'client.json')
    test = client['start']['test_start']
    assert test['protocol'] == 'TCP' and test['num_streams'] == 1
    assert result['direction'] in ('dl','ul')
    assert test['omit'] == 0 and test['reverse'] == (1 if result['direction']=='dl' else 0)
    receiver_data = client if result['direction']=='dl' else load(data/'server.json')
    assert result['receiver'] == receiver_data['end']['sum_received']
    assert result['name'] == case+'-tcp' and profile['case'] == outcome['case'] == case
    rx = result['receiver']
    recomputed = rx['bytes']*8/rx['seconds']/1e6
    assert math.isclose(recomputed, result['receiver_mbps'], rel_tol=1e-9)
    windows = summarize(case)
    rows = [r['sum'] for r in receiver_data['intervals']]
    zeros, run = [], []
    for r in rows:
        if r['bytes'] == 0:
            run.append(r)
        elif run:
            zeros.append({'start':run[0]['start'], 'end':run[-1]['end']})
            run = []
    if run:
        zeros.append({'start':run[0]['start'], 'end':run[-1]['end']})

    # iperf timestamp has one-second resolution. Use a conservative interior:
    # first HARQ diagnostic after latest possible traffic start, last before
    # earliest possible end. Event lines are not assigned invented timestamps.
    offset = outcome['pre_rf_clock_calibration']['ue']['selected']['host_ahead_seconds']
    client_second = client['start']['timestamp']['timesecs'] - offset
    interior_start = client_second + 1 + rx['start']
    interior_end = client_second + rx['end']
    log = ROOT/'private_snapshots/recent'/case/'ue/radio.log'
    first_line = last_line = None
    first_time = last_time = None
    events = []
    traces = 0
    with log.open('rb') as stream:
        for number, raw in enumerate(stream, 1):
            line = ANSI.sub(b'', raw)
            if line.startswith(b'HARQ_LINK '):
                wall = re.search(rb'\bwall_ns=(\d+)\b', line)
                if wall:
                    when = int(wall[1])/1e9 - offset
                    if interior_start <= when <= interior_end:
                        if first_line is None:
                            first_line, first_time = number, when
                        last_line, last_time = number, when
                        traces += 1
            for name, pattern in EVENTS.items():
                if pattern.search(line):
                    events.append((number, name))
    assert first_line is not None and first_line < last_line, 'Missing measurement diagnostic bounds'
    counts = {name:sum(first_line <= n <= last_line and kind == name for n,kind in events)
              for name in EVENTS}
    source_paths = [data/'result.json',data/'client.json',control/'outcome.json',
                    control/'profile-acceptance.json',log,Path(__file__)]
    if result['direction']=='ul':source_paths.append(data/'server.json')
    source_hashes = {}
    for path in source_paths:
        with path.open('rb') as stream:
            source_hashes[str(path.relative_to(ROOT))] = hashlib.file_digest(stream,'sha256').hexdigest()
    report = {
        'case':case, 'direction':result['direction'], 'actual_receiver_mbps':recomputed, 'receiver_seconds':rx['seconds'],
        'receiver_bytes':rx['bytes'], 'tcp_retransmits':result['sender'].get('retransmits'),
        'valid_full_window':profile['valid_full_window'],
        'sampled_continuity':profile['continuity'],
        'recovery_verified':profile.get('recovery_verified'),
        'throughput_target_passed':profile.get('dl_over_100mbps'),
        'full_profile_acceptance_passed':profile['acceptance_passed'],
        'receiver_interval_accounting':windows,
        'zero_byte_interval_runs':zeros,
        'minimum_interval_duration_seconds':min(r['end']-r['start'] for r in rows),
        'maximum_interval_duration_seconds':max(r['end']-r['start'] for r in rows),
        'UE_event_observation':{
            'LF_lines':[first_line,last_line], 'diagnostic_rows':traces,
            'first_trace_seconds_after_command':first_time-result['started_unix'],
            'last_trace_seconds_after_command':last_time-result['started_unix'],
            'event_counts_in_interior':counts,
            'excluded_edge_seconds':{'start':first_time-interior_start,'end':interior_end-last_time},
        },
        'source_sha256':source_hashes,
        'limitations':[
            'A completed test is a finite observation, not a future uptime guarantee.',
            'No zero-byte one-second interval does not exclude shorter interruptions.',
            'Event counts cover only the conservative interior log-line span, not unlogged events or edge uncertainty.',
            'TCP throughput and process continuity do not establish application latency, one-way delay or robot safety.',
            'No radio conformance certification or calibrated transmit-power claim follows from this report.',
        ],
    }
    target = ROOT/'audit_validity_20261114'/(case+'-service-window.json')
    target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return {k:report[k] for k in ('case','actual_receiver_mbps','receiver_seconds','zero_byte_interval_runs',
                                'UE_event_observation','full_profile_acceptance_passed')}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('case')
    print(json.dumps(analyze(p.parse_args().case)))
