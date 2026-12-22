"""Local-only negative-writer/CRC frame association; no RF or remote mutation."""
from pathlib import Path
import collections
import hashlib
import json
import re
import statistics

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'audit_timing' / 'slot0_boundary_review'
OUT.mkdir(exist_ok=True)
F, S, RATE, EXT, ADV = 1228800, 61440, 122880000, 320, 93


def records(text, site):
    return [{k: int(v) for k, v in re.findall(r'(\w+)=(-?\d+)', line)}
            for line in text.splitlines() if f'HARQ_LINK site={site} ' in line]


cases = {}
for case in ['stride139', 'cubic140', 'iter141']:
    base = ROOT / 'private_snapshots' / 'recent' / case
    gpath, upath = base / 'gnb/radio.log', base / 'ue/radio.log'
    g, u = gpath.read_text(errors='replace'), upath.read_text(errors='replace')
    manifest = json.loads((base / 'gnb/manifest.json').read_text())
    assert manifest['env'].get('DPDKRF_QUIET_HOTPATH') != '1'
    assert 'DPDKRF_QUIET_HOTPATH enabled=1' not in g
    epoch = int(re.search(r'first slot 0.*?timestamp\D+(\d+)', g).group(1))
    bounds = []
    for off, e, t in re.findall(r'error: txaddr_offset (-?\d+), slot0_timestamp \((\d+)\), timestamp \((\d+)\)', g):
        off, e, t = map(int, (off, e, t))
        # All observed starts are burst extension starts (slot0 or10) or normal
        # slot starts. +320 identifies intended slot0 for the -413 case only.
        r = {'offset': off, 'epoch': e, 'timestamp': t,
             'sample_seconds': (t-epoch)/RATE}
        if off == -EXT-ADV:
            assert (t + EXT - epoch) % F == 0
            af = (t + EXT - epoch) // F
            r.update(slot0_absolute_frame=af, slot0_sfn=af % 1024)
        bounds.append(r)
    slot0_bounds = [r for r in bounds if 'slot0_sfn' in r]
    crc = records(u, 'UE_CRC')
    selected = [r for r in crc if r['rv'] == 0 and r['dl_s'] == 0 and r['dl_f'] % 2
                and (r['mcs'], r['tbs_bits']) in [(19, 118896), (20, 131176)]]
    failed = [r for r in selected if r['crc'] == 0]
    rejected_sfn = {r['slot0_sfn'] for r in slot0_bounds}

    # Lift radio frames in chronological event order. The initial cycle is
    # UNKNOWN: first recorded SFN992 may actually be absolute2016. Enumerate
    # every cycle origin after manifest process start; do not classify loaded
    # vs shutdown from a guessed firstcycle. SFN set intersection needs none.
    mac = sorted(records(g, 'GNB_MAC'), key=lambda r: r['mono_ns'])
    prev = mac[0]['f']
    origins = []
    for r in mac:
        f = r['f']
        af = f + 1024 * round((prev-f)/1024)
        if af < prev-3:
            raise AssertionError((case, 'unexpected large radio reordering', prev, af))
        prev = max(prev, af)
        r['absolute_frame'] = af
        origins.append(r['wall_ns']/1e9 - (af*.01+r['s']*.0005))
    origin = statistics.median(origins)
    result = json.loads((ROOT/'evidence'/f'{case}-tcp/result.json').read_text())
    before = result['transport_before']['radio_threads']['gnb']['sample_wall_ns']/1e9
    after = result['transport_after']['radio_threads']['gnb']['sample_wall_ns']/1e9
    cycle_candidates=[]
    for n in range(10):
        candidate_origin=origin-n*10.24
        if candidate_origin < manifest['started_unix']:
            break
        window=[before-candidate_origin,after-candidate_origin]
        cycle_candidates.append({'first_trace_extra_cycles':n,
                                 'hardware_origin_wall_s':candidate_origin,
                                 'hardware_origin_seconds_after_manifest':candidate_origin-manifest['started_unix'],
                                 'approx_before_after_in_radio_seconds':window,
                                 'minus413_in_window':sum(window[0]<=r['sample_seconds']<=window[1] for r in slot0_bounds)})
    phases = {str(mcs): {'n': sum(r['mcs']==mcs for r in selected),
                        'fail': sum(r['mcs']==mcs for r in failed)} for mcs in (19,20)}
    cases[case] = {
        'log_sha256': {'gnb':hashlib.sha256(gpath.read_bytes()).hexdigest(),
                       'ue':hashlib.sha256(upath.read_bytes()).hexdigest()},
        'quiet_hotpath_enabled': False,
        'bounds_logging': 'Every bounds rejection calls printf when quiet is off; no cntErr limiter on this path.',
        'first_epoch':epoch, 'bounds_events':len(bounds),
        'bounds_offsets':dict(collections.Counter(r['offset'] for r in bounds)),
        'minus413_events':len(slot0_bounds),
        'minus413_frame_parity':dict(collections.Counter(r['slot0_absolute_frame']%2 for r in slot0_bounds)),
        'minus413_sfn':sorted(rejected_sfn),
        'minus413_sample_seconds_range':[min(r['sample_seconds'] for r in slot0_bounds),
                                        max(r['sample_seconds'] for r in slot0_bounds)],
        'first_gnb_trace_frame':mac[0]['f'],
        'first_cycle_zero_hypothesis_wall_minus_radio_seconds':origin,
        'trace_mapping_median_absolute_residual_us':statistics.median(abs(v-origin) for v in origins)*1e6,
        'radio_wall_cycle_candidates':cycle_candidates,
        'wall_cycle_limit':'First recorded SFN does not identify its absolute cycle. Both0/+1 may fit startup; do not label bounds as shutdown solely from candidate0.',
        'selected_odd_slot0_RV0_by_mcs':phases,
        'selected_failures':[{'sfn':r['dl_f'],'mcs':r['mcs'],'tbs_bits':r['tbs_bits'],
                              'segments':r['segments'],'done_segments':r['done_segments'],
                              'mono_ns':r['mono_ns'],'any_rejected_slot0_same_sfn':r['dl_f'] in rejected_sfn}
                             for r in failed],
        'failed_crc_sfn_overlap_with_rejected_slot0':sorted(rejected_sfn & {r['dl_f'] for r in failed}),
        'bounds':bounds,
    }

report = {
    'scope':'Local cached log/source analysis plus read-only gNB nr_init_ru.c fetch; no ownUE connection, RF, build, or deployment.',
    'supersedes':'Old SFN%128 slot10 association does not generalize. Stride31 odd-slot0 exact-TBS association is the current question.',
    'cases':cases,
    'conclusions':[
        'Visible gNB -413 (slot0 burst-prefix) rejected writes have no SFN intersection with any selected odd-slot0 MCS19/20 exact-TBS CRC failure in139,140,141. This remains true without choosing the10.24s cycle; clock alignment cannot turn these disjoint SFNs into matching events.',
        'Quiet hotpath is off and the bounds path has no legacy cntErr throttle. Thus the empty intersection is not merely its8-detail limiter. Unobserved/crashed output is not mathematically excluded, but these complete normal logs give no rejected-write explanation for the sampled hotspot.',
        'Whole-frame modulo removes a real admission defect but cannot improve old-admitted write addresses: both accepted paths map identically. It remains a useful isolated robustness trial, not evidence that the odd-slot0 failures must improve.',
        'nr_init_ru.c allocates sf_extension+frame, zeroes it, then advances txdata by sf_extension. Therefore slot0 txdata[-320] is valid allocated zero padding, not an out-of-bounds read. Slot10 preceding UL storage is also normally zero.',
        'Accepted-but-late publication remains possible: slot0 wraps, so writer copies413 frame-tail samples before61347 frame-head samples. A write may be accepted before RXepoch changes yet miss poll lead64 copying of early symbols. The modulo patch does not change this accepted-path copy order or deadline.',
        'Neither CP nor half-frame2048-packet straddling distinguishes0 vs10. Both precede identical5ms TDD DL bursts with320sample extension. New exact-TBS evidence removes the earlier SSB allocation confound but does not identify RF versus host cause.',
        'UE frame transition has a unique path: slot19 applies timing drift to read length, then separately reads the next frame first4448samples into rxdata[0]; slot9 reads the next first symbol together with its normal block. This is a concrete remaining boundary mechanism to observe, not an established bug.',
    ],
    'recommended_diagnostics':[
        'Use a bounded asynchronous collector for sampled gNB writes, recording nominal RF frame/slot, hardware timestamp, sample count, epoch, completion and lastFrameIdxRx/poll cursor. Compare slot0 and10 host-copy publication margin with CRC, rather than restoring full per-block generation instrumentation.',
        'For sampled UE frame boundaries record iq_shift_to_apply, timing drift estimate, both read lengths/timestamps and first-symbol completion. Add per-symbol DMRS/LLR quality if later needed; do not disable tracking blindly.',
        'A gNB-only modulo A/B must preserve UE paired/reliable path, gains, MCS and workers. Improvement is meaningful only if new-admitted writes occur during the loaded window or host-margin/CRC association changes; accepted-normal paths are otherwise byte-identical.',
    ],
    'limits':[
        'A CRCfailure record already implies a decoded DCI; whollymissing earlyPDCCH events may appear as no CRC record. Do not infer allframe loss from only CRC-conditioned counts.',
        'Hardware-to-radio mapping assumes the demonstrated adapter initial epoch subtraction and normal continuous RU ts_offset. Bounds SFN comparison uses modulo only. Wallclock windows explicitly enumerate initial-cycle ambiguity; a first trace of992 does not prove absolute992 rather than2016.',
        'Counter snapshots reveal no maximum delay; poll being100%CPU does not exclude a short memory/stdio/hardware stall. Valid ring address does not prove the producer met its packet-copy deadline.',
    ],
    'source_refs':{
        'allocation':'source/openair1/PHY/INIT/nr_init_ru.c:40,47',
        'gnb_write':'source/executables/nr-ru.c:345,366-375',
        'old_lower':'../gnb_ring_audit/current_oai_if.c:329-363',
        'ue_frame_read':'../ue/ran/executables/nr-ue.c:705-711,942-982',
        'prior_model':'../gnb_ring_audit/audit-report.json',
    }
}
path=OUT/'report.json'
path.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'report':str(path),'cases':{k:{x:v[x] for x in ['bounds_events','minus413_events',
    'minus413_sample_seconds_range','radio_wall_cycle_candidates',
    'failed_crc_sfn_overlap_with_rejected_slot0']} for k,v in cases.items()}},indent=2))
