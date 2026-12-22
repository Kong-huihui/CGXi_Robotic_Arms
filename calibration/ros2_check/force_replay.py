"""Offline replay only. No driver, ROS topic, robot connection or deployable force limit."""
import json
import math
from pathlib import Path
from statistics import median
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1] / 'inspection'
BASE = '20261213_141856_969067.json'
STILL = '20261213_143056_728018.json'
TOUCH = 'touch_20261213_141724.jsonl'


def load_still(name):
    data = json.loads((ROOT / name).read_text())
    feedback = data['diagnostics']
    if feedback['moving'] != {'rc': 0, 'value': 0}:
        raise ValueError('expected stationary recording')
    return data['q_deg'], feedback['wrench']


def encode(row):
    xyz = row.get('raw', [])
    valid = (row.get('rc') == 0 and row.get('mode') == 0 and len(xyz) == 6
             and all(math.isfinite(x) for x in xyz)
             and 0 < row.get('duration', row.get('elapsed', math.inf)) < .05)
    if not valid:
        return '0 0 0 0'
    return '1 ' + ' '.join(map(str, xyz[:3]))


def main():
    ref_q, rest = load_still(BASE)
    q, fresh = load_still(STILL)
    touch = [json.loads(line) for line in (ROOT / TOUCH).read_text().splitlines()]
    for joints in [q] + [r['q'] for r in touch if 'q' in r]:
        if max(abs(x-y) for x,y in zip(joints, ref_q)) > .05:
            raise ValueError('different posture')
    assert len(rest) == len(fresh) == 21
    assert all(encode(r).startswith('1 ') for r in rest + fresh)
    center = list(map(median, zip(*(r['raw'][:3] for r in rest))))
    # Match the stationary noise multiplier in plush_review.py. Only a
    # discriminator for these stored traces, never a physical force setting.
    threshold = 4 * max(math.dist(center, r['raw'][:3]) for r in rest)
    received = [r['t'] + r['duration'] for r in fresh]
    intervals = [(b-a)*1000 for a,b in zip(received, received[1:])]
    assert all(0 < dt for dt in intervals)
    cases = {}

    def run(name, rows, scenario, expect, after):
        count = max(6, math.ceil(len(rows)/6)*6)
        payload = [' '.join(map(str, [scenario, count, threshold, *center]))]
        payload.extend(map(encode, rows))
        output = subprocess.check_output([sys.argv[1]], text=True,
            input='\n'.join(payload)+'\n', timeout=5)
        reason, sent, stops, outcome, ns = output.split()
        assert (reason, int(sent), int(stops), outcome) == (expect, after, 1,
            'success' if expect=='quiet' else ('canceled' if scenario=='normal' else 'abort'))
        cases[name] = dict(trigger=reason, mock_downloads=int(sent),
            mock_stop_requests=int(stops), result=outcome,
            local_mock_processing_ns=int(ns) if int(ns)>=0 else None)

    # Mock file execution generates six sends per segment. A separate quiet
    # prefix exercises a running stream. The touch trace begins under load.
    prefix = rest[:6]
    run('still',fresh[:18],'normal','quiet',18)
    for mode in ('normal','stop_timeout','moving','motion_timeout'):
        run('touch_'+mode, prefix + touch, mode, 'force_change',7)
    for name, bad in [('read_error',{'rc':4}),('late',dict(rest[0], duration=.12)),
                      ('nonfinite',dict(rest[0], raw=[math.nan]*6)),
                      ('missing',{}),('mode_change',dict(rest[0], mode=1))]:
        run(name,prefix+[bad]+fresh,'normal','feedback_invalid',7)
    assert all(math.dist(center, r['raw'][:3]) < threshold for r in fresh)
    print(json.dumps(dict(execution='disconnected mock only', stationary_record=STILL,
        baseline_record=BASE, touch_record=TOUCH, stationary_samples=len(fresh),
        median_response_interval_ms=median(intervals), max_response_interval_ms=max(intervals),
        touch_already_present_at_first_sample=True, synthetic_quiet_prefix=len(prefix),
        physical_stop_latency_ms=None, cases=cases), indent=2, allow_nan=False))


if __name__=='__main__':
    main()
