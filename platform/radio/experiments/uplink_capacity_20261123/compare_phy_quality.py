"""Compare recorded gNB diagnostics without exporting raw radio logs."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import statistics


ROOT = Path(__file__).resolve().parent.parent
OUTCOME_SAMPLE = re.compile(rb'^OAI_UL_OUTCOME_SAMPLE [^\r\n]*', re.M)
MAC_SAMPLE = re.compile(rb'ulsch_rounds (\d+)/[^\r\n]*?MCS \(\d+\) (\d+) [^\r\n]*?NPRB (\d+) SNR (-?\d+(?:\.\d+)?)')


def read_case(case):
    directory = ROOT / 'private_snapshots' / 'recent' / case / 'gnb'
    raw = (directory / 'radio.log').read_bytes()
    counters = json.loads((directory / 'ul-outcome-final.json').read_bytes())
    manifest = json.loads((directory / 'manifest.json').read_bytes())
    profile = manifest['ul_capacity_profile']
    width = profile['max_low_prbs']
    matching = []
    for record in OUTCOME_SAMPLE.findall(raw):
        fields = dict(token.split(b'=', 1) for token in record.split()[1:])
        if (fields[b'kind'] == b'success_phase' and fields[b'pass'] == b'1' and int(fields[b'call']) > 5000
                and fields[b'round'] == b'0' and int(fields[b'rb_size']) == width
                and int(fields[b'cqi']) != 255):
            matching.append(fields)

    def sample_median(key):
        return statistics.median(int(fields[key]) for fields in matching) if matching else None

    mac = [m for m in MAC_SAMPLE.findall(raw) if int(m[0]) >= 5000 and int(m[2]) == width]
    phase_rows = [row for row in counters['buckets'] if row['window'] == 'after5000' and row['round'] == 0]
    assert counters['live_identity_verified'] and counters['log_sha256'] == hashlib.sha256(raw).hexdigest()
    cqi = sample_median(b'cqi')
    result = json.loads((ROOT / 'evidence' / (case + '-tcp') / 'result.json').read_bytes())
    return {'case': case, 'profile': profile, 'receiver_mbps': result.get('receiver_mbps'),
            'receiver_seconds': (result.get('receiver') or {}).get('seconds'),
            'full_window': result.get('full_window', False), 'full_width_successful_phy_samples': len(matching),
            'PHY_CQI_median': cqi, 'PHY_CQI_equivalent_energy_ratio_dB': (5*cqi-640)/10 if cqi is not None else None,
            'PHY_RSSI_code_median': sample_median(b'rssi'),
            'full_width_MAC_sample_count': len(mac),
            'MAC_MCS_by_sample': dict(sorted(Counter(int(row[1]) for row in mac).items())),
            'MAC_MCS_median': statistics.median(int(row[1]) for row in mac) if mac else None,
            'MAC_compensated_SNR_median_dB': statistics.median(float(row[3]) for row in mac) if mac else None,
            'first_transmission_by_phase_after_5000_calls': phase_rows,
            'raw_gnb_log_sha256': counters['log_sha256']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert all(re.fullmatch(r'ulcap_[a-zA-Z0-9_]+', name) for name in args.cases)
    payload = {'cases': [read_case(name) for name in args.cases],
               'scope': ('Native successful full-width first-transmission samples retained by the diagnostic, '
                         'and independent full-width MAC ticks. PHY samples are selective and report '
                         'digital receive metrics. MAC SNR contains averaging and estimated TPC in flight. '
                         'Startup exclusion is diagnostic only. Receiver throughput retains its full window.')}
    args.output.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
