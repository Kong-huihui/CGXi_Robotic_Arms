"""Local-only UL TDA/periodicity comparison and falsifiable frequency hypothesis."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def main():
    tags = ['tdd-UL-DL-ConfigurationCommon', 'pusch-TimeDomainAllocationList', 'srs-Config',
            'pusch-Config', 'csi-ReportConfigToAddModList', 'phr-Config', 'bsr-Config']
    snapshots = {}
    proofs = {}
    for case in ('long170', 'robust214', 'uplink217'):
        p = ROOT / f'private_snapshots/recent/{case}/ue/radio.log'
        raw = p.read_bytes()
        text = raw.decode('utf-8', errors='replace')
        snapshots[case] = {tag: sorted(set(re.sub(r'\s+', ' ', b).strip() for b in
            re.findall('<' + tag + '>(.*?)</' + tag + '>', text, re.S))) for tag in tags}
        proofs[str(p.relative_to(ROOT))] = hashlib.sha256(raw).hexdigest()
    equality = {case: {tag: snapshots[case][tag] == snapshots['long170'][tag] for tag in tags}
                for case in ('robust214', 'uplink217')}
    assert all(all(v.values()) for v in equality.values())
    p = ROOT / 'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c'
    raw = p.read_bytes()
    source = raw.decode('utf-8')
    block = source.split('table_6_3_3_2_3_prachConfig_Index[256] = {', 1)[1].split('\n};', 1)[0]
    rows = re.findall(r'\{([^{}]+)\}', block)
    row = [int(x.strip(), 0) for x in rows[98].split(',')]
    assert row == [0xa2, -1, 2, 1, 512, 0, 1, 3, 4]
    # This is the explicit FR1 TDD/mu1 guard in get_nr_prach_sched_from_info.
    phases = [(f, s) for f in range(8) for s in range(20)
              if f % row[2] == row[3] and (row[4] >> (s >> 1)) & 1 and s % 2]
    assert phases == [(1, 19), (3, 19), (5, 19), (7, 19)]
    proofs[str(p.relative_to(ROOT))] = hashlib.sha256(raw).hexdigest()
    ra_source_path = ROOT / 'audit_resync_20261114/timing/ul_outcome/gNB_scheduler_RA.current.c'
    ra_source = ra_source_path.read_bytes()
    assert b'n_ra_rb * fdm' in ra_source and b'N_t_slot * N_dur' in ra_source
    proofs[str(ra_source_path.relative_to(ROOT))] = hashlib.sha256(ra_source).hexdigest()
    tdas = [dict(index=0, k2=6, start=0, length=13, dmrs_symbols=[0, 5, 10]),
            dict(index=1, k2=6, start=0, length=12, dmrs_symbols=[0, 5, 10]),
            dict(index=2, k2=6, start=10, length=3, dmrs_symbols=[10])]
    for tda in tdas:
        assert all(tda['start'] <= d < tda['start'] + tda['length'] for d in tda['dmrs_symbols'])
    report = {
        'scope': 'Cached source and real historical ASN1; no RF, SSH or production change',
        'normalized_ASN_blocks_identical_to_long170': equality,
        'TDD': {'mu': 1, 'slots_per_frame': 20, 'period_ms': 5, 'full_DL_slots': 7,
                'mixed_DL_symbols': 6, 'guard_symbols': 4, 'mixed_UL_symbols': 4, 'full_UL_slots': 2},
        'PUSCH': {'TDAs': tdas, 'mapping_type': 'B', 'DMRS_type': 1, 'maxLength': 1,
                  'default_additional_position': 2, 'frequency_hopping_config_present': False,
                  'mixed_slots': [7, 17], 'full_UL_slots': [8, 9, 18, 19]},
        'orthogonal_UL_resources': {'PUCCH_symbol': 13, 'SRS_symbol': 12,
            'SRS_slots_period_offset': [160, 8], 'CSI_report_slots_period_offset': [160, 8],
            'SRS_CSI_frequency_hz': 12.5, 'SR_slots_period_offset': [10, 7],
            'PHR_period_ms': 10, 'BSR_period_ms': 5},
        'PRACH98': {'actual_table_row': row, 'frame_modulus': 2, 'frame_residue': 1,
            'slot': 19, 'frequency_hz': 50, 'table_RO_start_symbols': [0, 4, 8],
            'single_SSB_oneHalf_associated_RO_start_symbols': [0, 4],
            'duration_symbols_per_RO': 4, 'reserved_low_RBs_from_config': [0, 11],
            'actual_source_reserved_symbols': [0, 11],
            'reservation_note': 'Single activeSSB/oneHalf uses two of three table ROs, but current source reserves N_t_slot*N_dur=12 symbols for all three.',
            'first_8frame_schedule': phases},
        'frequency_switch_hypothesis': {
            'status': 'Falsifiable; actual per-grant rb_start and CRC phase not yet observed',
            'blacklist_RBs': [135, 136, 137, 138],
            'normal_free_ranges': [[0, 134], [139, 272]],
            'normal_largest_range': {'start': 0, 'length': 135},
            'if_RO_low12_reservation_overlaps_PUSCH': {'free_ranges': [[12, 134], [139, 272]],
                'largest_range': {'start': 139, 'length': 134}},
            'prediction': 'New-TB CRC failures concentrate in odd-frame slot19 with rb_start139/size134; next retransmission on lower band succeeds.',
            'basis': 'gNB scheduler reserves PRACH before UL scheduling; get_best_ul_tda searches longest unblocked contiguous RB range for each time mask.',
            'reservation_source_confirmed': 'Actual current gNB_scheduler_RA.current.c535-544 passes n_ra_rb*fdm=12, BWPStart+msg1FrequencyStart=0, start_symb0 and N_t_slot*N_dur12 to fill_vrb;315-317 sets the exact symbol bits.',
            'missing_proof': 'Actual chosen grant and CRC outcome still require bounded runtime evidence; source prediction is not a measured failure phase.',
            'limits': 'Existing RRC configuration is unchanged from170, so a current failure would additionally require signal quality or implementation/runtime differences; it would not itself prove RF front-end passband defect.',
        },
        'PBCH_timing_scope': [
            'PBCH timing estimate runs on successful serving PBCH, typically even-frame slot0.',
            'D3 means RXslot19 timing correction/read-length adjustment prepares TXslot2 of next frame; RXslot0 PBCH processing prepares TXslot3. Both target slots are DL in this TDD pattern.',
            'Thus neither source point directly truncates a scheduled ULslot19 in the same iteration. Queue propagation or global timestamp changes remain possible and require observed phase/timestamp evidence.',
            'N_TA_offset1600 and RAR TA31 are identical in170 and214 startup logs.',
        ],
        'diagnostics': {
            'existing_HARQ_LINK': 'DL decode/ACK chain only; no scheduled PUSCH CRC outcome',
            'old_phase_patch': 'Prepared but not deployed; PUSCH event counts DTX only, insufficient for high-SNR CRC failures',
            'bounded_new_candidate': 'timing/ul_outcome/oai_ul_outcome_diag.h counts actual rx frame/slot/parity/round and saves RB/TDA/DMRS/MCS/K2/CRC/DTX metadata; does not touch payload or decisions',
            'LOG_D_caveat': 'NR_IF_Module Calling rx_sdu CRC log prints outer UL_info.frame/slot, whereas the actual callback uses rx_ind.sfn/slot. Prefer actual callback time key and avoid full hot-path debug logs.',
        },
        'lower_band_config_control_plane_correction': {
            'finding': 'ul_prbblacklist seeds the common UL VRB map; it is NOT a PUSCH-only filter.',
            'unsafe_full_upper_exclusion': [135, 272],
            'common_PUCCH_resource0': {'symbols': [12, 13], 'r_pucch_values_with_delta_PRI0': [0, 1],
                'first_hop_rb': 0, 'second_hop_rb': 272},
            'consequence': 'In the common-PUCCH Msg4 path, the second hop at symbol13/RB272 is marked occupied by the full upper blacklist, so nr_acknack_scheduling rejects the candidate and may never schedule Msg4.',
            'minimal_configuration_candidate': 'Exclude135..271 and leave272 available; the isolated upper1RB cannot beat left135 normally or left123 during PRACH.',
            'dedicated_PUCCH': 'Actual RRC format0 uses RB8/symbol13 and format2 CSI uses RB0..7/symbol13; these remain available.',
            'SRS_limit': 'Periodic codebook SRS spans a broad resource and old blacklist already included135..138. No cached SRS scheduler body here; preservation must be checked separately, not assumed from unchanged RRC.',
            'sources': [
                ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c', 1390, 'common resource0 symbols12,13'],
                ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c', 1427, 'delta_PRI0 gives common r_PUCCH0 or1'],
                ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c', 1679, 'common hop PRBs0 and272'],
                ['audit_harq_link/source/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_uci.c', 1083, 'PUCCH availability checks same VRB map'],
                ['audit_resync_20261114/timing/ul_outcome/gNB_scheduler_RA.current.c', 1933, 'Msg4 requires nr_acknack_scheduling success'],
            ],
        },
        'source_navigation': [
            ['audit_timing/gnb/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c', 23, 'UL TDA validity by UL symbol bitmap'],
            ['audit_timing/gnb/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c', 68, 'largest free contiguous RB range'],
            ['audit_timing/gnb/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler.c', 187, 'PRACH reservation before PUSCH scheduler'],
            ['audit_resync_20261114/timing/ul_outcome/gNB_scheduler_RA.current.c', 535, 'Actual PRACH low12RB/full12symbol reservation call'],
            ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c', 886, 'FR1 TDD PRACH table; row98'],
            ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c', 1714, 'frame parity/subframe/mu1 slot PRACH guard'],
            ['audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c', 2201, 'DMRS symbol mask'],
            ['audit_resync_20261114/phy/prach_diag/private/preview/openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c', 2714, 'UE frame/slot +K2 with no extra Msg3 delta for connected grants'],
            ['audit_timing/ue/ran/executables/nr-ue.c', 944, 'RX frame-end correction and D3 future TX slot'],
        ],
        'evidence_sha256': proofs,
    }
    out = HERE / 'ul-periodic-failure-resource-review.json'
    out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(out), 'sha256': hashlib.sha256(out.read_bytes()).hexdigest()}))


if __name__ == '__main__':
    main()
