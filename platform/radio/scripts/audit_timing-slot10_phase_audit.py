"""Pure local phase and sampled-CRC audit. No SSH, RF, or source mutations."""
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'audit_timing' / 'slot10_phase_review'
OUT.mkdir(exist_ok=True)
F, S, P_GNB, P_UE, D_UE = 1228800, 61440, 2048, 960, 1473
cases = {}
for name in ['trace132', 'four133', 'feedback135', 'pipeline136']:
    p = ROOT / 'private_snapshots' / 'recent' / name / 'ue' / 'radio.log'
    if not p.exists():
        continue
    raw = p.read_text(encoding='utf-8', errors='replace')
    rows = []
    for lineno, line in enumerate(raw.splitlines(), 1):
        if 'HARQ_LINK site=UE_CRC ' not in line:
            continue
        fields = dict(re.findall(r'(\w+)=(-?\d+)', line))
        rows.append({'line': lineno, **{k: int(v) for k, v in fields.items()}})
    chosen = [r for r in rows if r['mcs'] == 19 and r['rv'] == 0]
    counts = {}
    for slot in sorted({r['dl_s'] for r in chosen}):
        rr = [r for r in chosen if r['dl_s'] == slot]
        counts[slot] = {
            'n': len(rr), 'fail': sum(r['crc'] == 0 for r in rr),
            'TBS_hist': dict(collections.Counter(r['tbs_bits'] for r in rr)),
            'C_hist': dict(collections.Counter(r['segments'] for r in rr)),
            'large_C_at_least14_n': sum(r['segments'] >= 14 for r in rr),
        }
    matched_tbs = {}
    for tbs in sorted({r['tbs_bits'] for r in chosen if r['dl_s'] == 10}):
        by = {}
        for label, pred in [('slot0', lambda r: r['dl_s'] == 0),
                            ('slot10', lambda r: r['dl_s'] == 10),
                            ('other', lambda r: r['dl_s'] not in (0, 10))]:
            rr = [r for r in chosen if r['tbs_bits'] == tbs and pred(r)]
            by[label] = {'n': len(rr), 'fail': sum(r['crc'] == 0 for r in rr)}
        matched_tbs[tbs] = by
    offsets = [int(x) for x in re.findall(r'Resynchronizing RX by (\d+) samples', raw)]
    # OAI's firstTS subtraction/addition cancels. readFrame advances whole frames,
    # then syncInFrame shifts by offset. These are INITIAL logical phases only;
    # later time-tracking changes and any unknown FPGA analog group delay are not inferred.
    phases = []
    for r in offsets[:1]:
        physical_zero_in_rx_nr = (-r) % F
        off_hole_air_q_phase = (-D_UE-r) % F
        phases.append({'initial_rx_offset': r, 'hardware_ring_zero_nr_phase': physical_zero_in_rx_nr,
                       'hardware_ring_zero_nr_slot_float': physical_zero_in_rx_nr/S,
                       'OFF_prefix_513_sample_hole_packet_phase_nr': off_hole_air_q_phase,
                       'OFF_prefix_hole_slot_float': off_hole_air_q_phase/S})
    low = collections.defaultdict(lambda: {'n': 0, 'fail': 0, 'failed_done_hist': collections.Counter(),
                                         'failed_slot_hist': collections.Counter()})
    for r in rows:
        if r['rv'] != 0 or r['mcs'] > 4:
            continue
        k = f"mcs{r['mcs']}_C{r['segments']}_TBS{r['tbs_bits']}"
        low[k]['n'] += 1
        if not r['crc']:
            low[k]['fail'] += 1
            low[k]['failed_done_hist'][r['done_segments']] += 1
            low[k]['failed_slot_hist'][r['dl_s']] += 1
    cases[name] = {'crc_rows': len(rows), 'mcs19_rv0_slots': counts,
                   'matched_TBS_mcs19_rv0': matched_tbs,
                   'initial_UE_hardware_vs_NR_phases': phases,
                   'later_resync_offsets_not_phase_mapped': offsets[1:],
                   'low_mcs_RV0_by_C_TBS': dict(low)}

report = {
    'scope': 'Pure local cached-source/log audit. No RF, SSH, deployment or source edits.',
    'sample_math': {'sample_rate': 122880000, 'frame': F, 'slot': S,
                    'half_frame': F//2, 'long_cp': 352, 'normal_cp': 288, 'fft': 4096,
                    'mu1_slot_samples': 14*4096+352+13*288,
                    'slot10_minus0_gnb_packets': (F//2)//P_GNB,
                    'slot10_minus0_ue_packets': (F//2)//P_UE,
                    'half_frame_mod_gnb_packet': (F//2)%P_GNB,
                    'half_frame_mod_ue_packet': (F//2)%P_UE},
    'cases': cases,
    'conclusions': [
        'At mu1 every slot starts with CP352 and has thirteen CP288, so slot0 and slot10 have identical CP construction.',
        '614400 half-frame samples are exactly300 gNB packets and640 UE packets. No inherent half-frame packet-straddle asymmetry.',
        'Both slots follow two full UL slots for configured 7DL+6D/4U mixed+2UL per5ms. Both gNB first-DL writes prepend the same320-sample extension.',
        'Original gNB writer negative-offset/reject race is tied to whole-frame epoch0, not half-frame10. It cannot alone explain preferential slot10 failure; normal admitted timestamps have same ring phase.',
        'Sampled slot0 and10 are not equivalent allocation controls: MCS19 large-C group has no slot0. Exact-TBS controls against other slots are reported separately.',
        'get_dl_tda has no SSB branch. The smaller sampled slot0 TBS must not be described as proven later PDSCH symbols. Fresh gNB_scheduler_bch.c proves even-SFN first-half-frame SSB reserves20+extra PRBs for4 symbols; largest_free_block cannot cross occupied centralPRBs. With --ssb1488 the modeled SSB startsPRB124, leaving124/129 contiguousPRBs. This explains why sampled slot0 is usuallyTBS56368/C7 rather than fullbandTBS118896/C15; actual PRB/startSymbol should still be logged.',
        'ON paired UE layout eliminates the known513-sample old-prefix clear hole. Its original initial hardware phase maps near NRslot6.6 in132/133, not slot10; later tracking and analog timing remain unmeasured.',
        'UE1473 paired transform preserves generation t+1473 for each packet. It is not an intentional extra1473 TA change. N_TA_offset1600 is common to both halves; TA is not reset every half-frame.',
        'UE time-tracking correction happens at slot19/frame boundary, not slot9/10. It is another asymmetry favoring slot0 exposure, not standalone evidence for slot10.',
        'A shared UL-to-DL transient could still preferentially fail large/fullband slot10 while smaller slot0 survives. Host/radio mechanism remains unproven and requires changing sampled SFN parity plus per-symbol evidence.',
    ],
    'proposed_diagnostics_order': [
        'Use relatively-prime rotating SFN sample stride31 (PHYagent preparing) to obtain odd/non-SSB slot0 and equal-TBS/PRB controls, while retaining bounded records.',
        'Add sampled DL allocation fields PRB start/size,start symbol,number symbols,DMRS symbol bitmap,SSB presence plus CRC, C,TB size. Compare equal configurations and actor IDs.',
        'At the gNB upper write record sampled actual timestamp,RF frame/slot,length,slot0 epoch,accepted offset,copy completion; at poll record per-bank RX gaps and TX generation freshness/margin aggregated by NRslot0..19, without hotpath printf.',
        'Only if slot10 persists with matched resources: capture bounded UE post-TX/RX early-symbol energy and DMRS EVM/LLR per symbol for slots0 and10, and last-UL packet energy/clear generation. Compare transient first symbols against later symbols.',
        'If gNB old ring is tested, use gNB-only guarded model-validated change and keep UE paired fixed; improvement must correlate to admitted-write and TX freshness counts rather than assuming all CRCs are ring bugs.'
    ],
    'source_refs': {
        'gnb_cp': 'audit_timing/gnb/ran/openair1/SCHED_NR/nr_ru_procedures.c:26-105',
        'gnb_burst_extension': 'audit_timing/gnb/ran/executables/nr-ru.c:308-375',
        'gnb_original_ring': 'audit_timing/gnb_ring_audit/current_oai_if.c:200-364',
        'UE_timestamp_read_firstTS': 'audit_vendor_rf/ue_shared_reference/executables/nr-ue-ru.c:448-491',
        'UE_sync_and_TA': 'audit_timing/ue/ran/executables/nr-ue.c:632-700,850-870,946-1012',
        'UE_pair_packet_clear': 'audit_vendor_rf/ue_pair_reliable_compat/ue_tx_layout_preview/dpdkrf_lib.c:205-230',
        'UE_pair_writer': 'vendor_rf_ue_tx_layout.h:50-81',
        'TDA': 'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_dlsch.c:33-50',
        'largest_contiguous_RB': 'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_dlsch_default_policies.c:248-276',
        'SSB_VRB_and_even_SFN': 'audit_timing/coding_boundary_audit/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_bch.c:69-84,149-194',
    },
}
(OUT/'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
print(json.dumps({'output': str(OUT/'report.json'), 'cases': list(cases),
                  'mu1_slot_samples': report['sample_math']['mu1_slot_samples'],
                  'initial_phases': {k:v['initial_UE_hardware_vs_NR_phases'] for k,v in cases.items()}}, indent=2))
