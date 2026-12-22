"""Read-only local reconstruction of the selected tiny-TB phase association."""
from pathlib import Path
import collections, hashlib, json, sys

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R / 'audit_harq_link'))
from correlate import read_trace

spec = {'cap18224': (18, 2024), 'uliter225': (17, 1864),
        'timer227': (18, 2024), 'uechest228': (18, 2024)}
cases = {}
combined = {'even_frame_slot0': {'ok': 0, 'fail': 0}, 'other_phases': {'ok': 0, 'fail': 0}}
for case, (mcs, tbs) in spec.items():
    path = R / 'private_snapshots/recent' / case / 'ue/radio.log'
    traces, status = read_trace(path, 'ue', 0)
    selected = [x for x in traces if x.get('tag') == 2 and x.get('rv') == 0
                and x.get('mcs') == mcs and x.get('tbs_bits') == tbs]
    identities = [(x['site'], x['seq'], x['mono_ns']) for x in selected]
    assert len(identities) == len(set(identities)), 'Duplicate selected emission identity'
    assert all(x['prb'] == -1 for x in selected), 'Reassess field meaning if changed'
    grouped = collections.defaultdict(lambda: {'ok': 0, 'fail': 0})
    for x in selected:
        key = (x['dl_f'] % 2, x['dl_s'])
        field = 'ok' if x['crc'] else 'fail'
        grouped[key][field] += 1
        combined['even_frame_slot0' if key == (0, 0) else 'other_phases'][field] += 1
    cases[case] = {
        'mcs': mcs, 'TBS_bits': tbs, 'RV': 0,
        'records': len(selected), 'distinct_emission_identities': len(set(identities)),
        'by_phase': [{'frame_parity': k[0], 'slot': k[1], **v} for k, v in sorted(grouped.items())],
        'failed_records': [{k: x[k] for k in ('seq', 'mono_ns', 'dl_f', 'dl_s', 'mcs', 'tbs_bits', 'rv', 'crc', 'segments', 'done_segments', 'iter_limit', 'prb')}
                           for x in selected if not x['crc']],
        'trace_status': status,
        'log_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
    }

sources = [
    'audit_vendor_rf/quantization_own_ue_source/openair1/PHY/NR_UE_ESTIMATION/nr_dl_channel_estimation.c',
    'audit_vendor_rf/quantization_own_ue_source/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c',
    'audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_dlsch_default_policies.c',
    'audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_gNB/main.c',
    'audit_resync_20261114/phy/llr_replay/own_snapshot/ran/openair1/PHY/CODING/coding_defs.h',
    'audit_resync_20261114/phy/llr_replay/nr_segmentation.c',
    'audit_harq_link/ue-harq-link.patch', 'audit_harq_link/gnb-harq-link.patch',
]
report = {
    'schema': 1, 'scope': 'Existing local source/logs only. No RF, host connection, production change, new synthetic test, or performance recommendation requiring another run.',
    'selection': 'All parsed UE_CRC emissions with RV0 and exact case-specific MCS/TBS, across complete recorded sessions. Stride31 selects feedback frames; this is not an exhaustive or independent-random sample of all PDSCH attempts.',
    'cases': cases, 'combined': combined,
    'principal_finding': 'For these exact small-TB strata, all11 observed even-frame slot0 transmissions fail while all117 observed transmissions in other phases succeed. This is a phase-conditioned association across four sequential runs, including UE frequency-estimator1. It does not establish a physical or implementation cause.',
    'geometry_evidence': {
        'actual': 'Trace records actual downlink frame/slot, MCS, TBS, RV, C=1, doneSegments=0 for failures, and iteration limit8. The trace prb=-1 on CRC events; assignments to that field in UE/gnb hooks are PUCCH startPRB, not a missing PDSCH grant field.',
        'not_recorded': ['actual PDSCH firstRB/numRB', 'number of symbols', 'DMRS mask/count', 'G/E', 'BG/Z/K/F', 'per-RB channel estimate or rawDMRS', 'original TB bits', 'RLC-SN/TCP sequence association'],
        'source_minimum': 'gNB_scheduler_dlsch_default_policies.c188 sets min_rbSize=5. Normal PF new-data and no-data/TA-CE allocations are at least5RB, with retransmissions retaining original needed_rbs. main.c505 installs nr_dl_proportional_fair in the default policy. This is source-path evidence, not a recorded RB grant.',
        'conditional_allocation': 'At table0 MCS18(Qm6,R466), layer1,5RB,S1L13,two Type1 one-CDM DMRS symbols, the normal TBS formula is compatible with2024bits; MCS17(R438) with1864bits. Other geometry can map to the same TBS, so neither RBcount nor startingRB is proven by TBS.',
        'SSB_hypothesis': 'Current even-frame slot0 reserves centralSSB RB124..143. In an otherwise empty273RB map, largest-right free region144..272 exceeds left0..123, so PF would place a short allocation at144. Other occupants/actualgrant were not captured. Do not report this inferred location as measured.',
        'payload_limit': 'A minimum5RB TB may contain data or MAC control/padding. No payload/RLC-SN map was captured; an observed tiny-TB CRC failure is not by itself proof it caused any particular PDCP COUNT loss.'},
    'UE_chest1_review': {
        'branch': 'Type1 and continuous resourceAllocationType1; nr_dl_channel_estimation.c1297 asserts Type1 allocation. Function969 averages six DMRS perPRB, writes12 complex channel estimates, and skips estimated-delay/linear interpolation. Actual CRC/FEC/HARQ rules are unchanged.',
        'bounds': 'For N>=2, first+middle(N-2)+last consumes exactly6N pilots and writes12N RE; FFT source indices wrap moduloFFT. Current SISO port0 has delta0. Native NO_INTERP=1.',
        'existing_edge_hazard': 'N=1 still executes both first and lastPRB. Current normalPF min5 and recorded earlier trueLLR minimum5 do not trigger it, but this review is not a claim that every possible broadcast/RA allocation in all configurations is immune.',
        'result_limit': 'uechest228 still has the same selected even0 small-TB failure (0ok/1fail), versus36ok/0fail elsewhere. That one event does not prove universal ineffectiveness; it shows this candidate did not eliminate the observed condition in that run.'},
    'LDPC_iteration_review': {
        'independent_scope': 'gNB iterations16 in225 changes uplink decoding; UE decoder iteration limit remains8 as actualCRC traces show. Native UE --max-ldpc-iterations16 would be a separate receiver-budget treatment, not a CRC bypass, with additional timing cost. It is not required to continue testing after the user accepts approximate throughput.',
        'correct_small_geometry': 'For A=2024, lenWithCrc adds CRC16: B2040, not2048. UnderBG2, segmentation givesC1,Z208,K2080,F40. ForA1864: B1880,C1,Z192,K1920,F40. These are conditional code-derived values, not captured current TB metadata.',
        'known_upstream_fixes': 'No evidence of a specificBG2Z208 defect. Official parity-check32-CN bug is on the parity-only path, while normal segment decode suppliesCRC callback. Short-rate-matching fix requiresE<Foffset; with the conditional5RB/S1L13 geometry E4320 exceeds1624(A2024) or1496(A1864). Actual unknown geometry remains a qualification.',
        'replay_limit': 'Real213 inputs were MCS19/20 larger blocks: iterations12/16 rescued2 of4 failed records equally for own/vendor libraries, while2 remained failed. That result does not demonstrate recovery of the2024bit even0 condition.'},
    'residual_hypotheses_ranked': [
        'SSB-dependent resource placement or frequency-neighbor condition, including real frequency response/interference, TX/RX mapping or short-allocation estimator behavior; actual grant/rawDMRS needed to separate these.',
        'Receiver numerical behavior specific to short allocation and position; broader BG2/decoder-only failure is weakened by matched-TBS successes elsewhere and by bothZ192/Z208 cases.',
        'Real packet gaps amplified by PDCP100 expiration and transport congestion response.200 eliminated lateCOUNT in227 while selected even0 CRC failures remained; no measured gap-age distribution or one-to-one packet map proves exact causation.'
    ],
    'paper_limits': ['Report true receivergoodput, complete duration, CC, security, legal RF plan, allocation exclusion and recovery/continuity observations separately.',
                     'Do not call observed one-second service continuity zero microinterruptions, declare calibrated absolute RF power, or claim RF conformance certification.',
                     'Do not present approximate accepted throughput as a completed100Mbps requirement or assert the remaining root cause is solved.',
                     'Preserve historical failed and partial cases; configuration-dependent improvements are not interchangeable with a same-condition vendor comparison.'],
    'source_sha256': {p: hashlib.sha256((R / p).read_bytes()).hexdigest() for p in sources}
}
out = R / 'audit_validity_20261114/tiny-tb-even0-224-228-source-review.json'
out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
print(json.dumps({'path': str(out), 'sha256': hashlib.sha256(out.read_bytes()).hexdigest(), 'combined': combined}))
