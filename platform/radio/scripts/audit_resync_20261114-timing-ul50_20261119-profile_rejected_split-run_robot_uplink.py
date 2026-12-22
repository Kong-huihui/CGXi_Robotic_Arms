"""Reproduce the selected UL profile with real receiver accounting and automatic cleanup.

This runs a bounded test, not a permanent service. The 50 Mbps target is never
substituted for a receiver measurement. The historical generic wrapper remains
available for older experiments; this entry point pins the installed profile.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT/'audit_resync_20261114/timing/ul50_20261119/robot-uplink-profile.json'
PROFILE_SHA = '60568be929804168575c7c916a40061b848050b46486f09e29b09b94ee5ec757'
MANIFEST_SHA = '2d95befbcae923a1f569f3d0e15555af4fd8dde4c9945f9a5dca9587697b6c51'


def selected_manifest(case):
    raw = (PROFILE.parent/'selected-manifest-fields.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == MANIFEST_SHA
    expected = json.loads(raw)
    matches = {}
    for role in ('gnb', 'ue'):
        m = json.loads((ROOT/'private_snapshots/recent'/case/role/'manifest.json').read_bytes())
        normalize = lambda x: x.replace('/private/'+case+'/', '/private/CASE/')
        observed = {'experiment_options':m['experiment_options'], 'env':m['env'],
            'files':{normalize(p):h for p,h in m['files'].items()},
            'command':[normalize(x) for x in m['command']]}
        matches[role] = {key: observed[key] == expected[role][key] for key in observed}
    return {'verified':all(all(v.values()) for v in matches.values()), 'fields':matches,
            'expected_sha256':MANIFEST_SHA}


def command(case, seconds=900, congestion='bbr', direction='ul', recover=False, tcp_mbps=0):
    assert re.fullmatch(r'[A-Za-z0-9_-]+', case) and 10 <= seconds <= 3600
    assert congestion in ('bbr', 'cubic') and direction in ('ul', 'dl')
    assert isinstance(tcp_mbps, int) and 0 <= tcp_mbps <= 100
    assert not recover or (direction == 'dl' and not tcp_mbps)
    raw = PROFILE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PROFILE_SHA, 'Selected profile changed; review it before running'
    profile = json.loads(raw)
    assert profile['entrypoint'] == 'run_controlled_case.py'
    args = profile['arguments'][:]
    args[0] = case
    for flag, value in [('--measure-seconds', seconds), ('--congestion', congestion), ('--direction', direction)]:
        assert args.count(flag) == 1
        args[args.index(flag)+1] = str(value)
    extra = ['--recovery-cycles', '1', '--outage-seconds', '30'] if recover else []
    if tcp_mbps:
        extra += ['--tcp-mbps', str(tcp_mbps)]
    pos = args.index('--radio-options')
    args[pos:pos] = extra
    return [sys.executable, '-u', '-X', 'utf8', str(ROOT/profile['entrypoint']), *args]


def stable_target(result, windows, continuity, gates, events):
    """A short peak, paced load, outage, or missing proof cannot pass UL50."""
    worst = windows.get('minimum_rolling_60_interval_window') or {}
    return bool(gates and result.get('direction') == 'ul' and result.get('protocol') == 'TCP'
        and result.get('full_window') is True and not result.get('error')
        and not result.get('application_paced_tcp_mbps')
        and result.get('requested_seconds', 0) >= 600
        and result.get('receiver_mbps', 0) >= 50
        and continuity.get('required') is True and continuity.get('passed') is True
        and windows.get('all_received_bytes_accounted') is True
        and windows.get('zero_byte_intervals') == 0
        and worst.get('seconds', 0) >= 59 and worst.get('receiver_mbps', 0) >= 50
        and all(events.get(k) == 0 for k in ('t310_expired', 'idle_transition', 'resync_detection',
                                            'rx_alignment', 'rrc_setup_fallback', 'assertion')))


def audit(case):
    from run_communication_profile import evaluate_acceptance
    from pdcch_candidate_profile import verify_received
    data = ROOT/'evidence'/(case+'-tcp')
    control = ROOT/'evidence'/(case+'-control')
    result = json.loads((data/'result.json').read_text())
    outcome = json.loads((control/'outcome.json').read_text())
    recovery = outcome.get('recovery')
    report = {'case': case, 'selected_profile_sha256': PROFILE_SHA,
        'receiver_mbps': result.get('receiver_mbps'), 'receiver': result.get('receiver'),
        'TCP_retransmits': result.get('sender', {}).get('retransmits'),
        'full_window': result.get('full_window'), 'direction': result.get('direction'),
        'application_paced_tcp_mbps': result.get('application_paced_tcp_mbps', 0),
        'stable_UL50_passed': False, 'conformance_certification': False,
        'scope': 'Real air-interface receiver accounting. Finite test; not RF certification, permanent uptime or image latency.'}
    if recovery:
        report['recovery'] = recovery
        report['scope'] += ' Recovery is separately evaluated by fresh epoch gates; no uninterrupted-throughput claim.'
    elif not result.get('application_paced_tcp_mbps'):
        args = SimpleNamespace(case=case, seconds=result['requested_seconds'], direction=result['direction'],
            congestion=result['congestion'], recovery_cycles=0, gnb_rx_burst_limit=64,
            gnb_rx_digital_shift=3, gnb_ul_outcome_diag=True, force_ul_64qam=True,
            tdd_profile='dl3ul6s10', prach_linear_amp=128, mcs_ceiling=17,
            pdcp_reordering_ms=100, fo_phase_continuous=True, ul_lower_band_only=True)
        profile = evaluate_acceptance(result, outcome, args, ROOT/'evidence')
        (control/'profile-acceptance.json').write_text(json.dumps(profile, indent=2)+'\n')
        source = ROOT/'audit_validity_20261114/analyze_service_window.py'
        spec = importlib.util.spec_from_file_location('service_window', source)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        mod.analyze(case)
        service = json.loads((ROOT/'audit_validity_20261114'/(case+'-service-window.json')).read_text())
        pdcch = verify_received((ROOT/'private_snapshots/recent'/case/'ue/radio.log').read_bytes(), 4)
        events = service['UE_event_observation']['event_counts_in_interior']
        selection = selected_manifest(case)
        gates = selection['verified'] and all(profile.get(k) is True for k in ('valid_full_window', 'cleanup_verified',
            'gnb_rx_burst_final_verified', 'gnb_ul_outcome_final_verified',
            'ul_table_live_and_final_verified', 'tdd_received_verified')) and pdcch['verified']
        report.update(profile=profile, received_pdcch=pdcch, selected_manifest=selection, measured_window_events=events,
            receiver_intervals=service['receiver_interval_accounting'], configuration_gates_passed=gates)
        report['stable_UL50_passed'] = stable_target(result, report['receiver_intervals'],
            profile['continuity'], gates, events)
    else:
        from analyze_tcp_windows import summarize
        report['receiver_intervals'] = summarize(case)
        report['scope'] += ' Application-paced TCP load is explicitly not an unlimited-capacity acceptance.'
    (control/'robot-uplink-acceptance.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('profile', 'received_pdcch', 'receiver_intervals', 'recovery')}))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('case'); p.add_argument('--seconds', type=int, default=900)
    p.add_argument('--congestion', choices=['bbr', 'cubic'], default='bbr')
    p.add_argument('--direction', choices=['ul', 'dl'], default='ul')
    p.add_argument('--recover', action='store_true', help='One30s gNB outage; requires --direction dl')
    p.add_argument('--tcp-mbps', type=int, default=0, help='Explicit application pacing; never UL50 capacity acceptance')
    p.add_argument('--dry-run', action='store_true'); p.add_argument('--audit-only', action='store_true')
    a = p.parse_args()
    cmd = command(a.case, a.seconds, a.congestion, a.direction, a.recover, a.tcp_mbps)
    if a.dry_run:
        print(json.dumps({'command':cmd, 'profile_sha256':PROFILE_SHA, 'RF_started':False})); return 0
    if not a.audit_only:
        assert not (ROOT/'evidence'/(a.case+'-control')).exists(), 'Use a new unique case name'
        done = subprocess.run(cmd, cwd=ROOT)
        if done.returncode: return done.returncode
        subprocess.run([sys.executable, '-u', '-X', 'utf8', str(ROOT/'collect_recent_cases.py'), a.case], cwd=ROOT, check=True)
    report = audit(a.case)
    if report.get('recovery'): return 0 if report['recovery'].get('passed') is True and report['full_window'] else 2
    if a.direction == 'ul' and not a.tcp_mbps: return 0 if report['stable_UL50_passed'] else 2
    return 0 if report['full_window'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
