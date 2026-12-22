"""Record reviewed source evidence and its limits; no remote operations."""
import hashlib
import json
import math
from pathlib import Path

P = Path(__file__).resolve().parent
def save(name, value):
    (P / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')

save('mcs-adaptation-audit.json', {
    'finding': 'Own and supplier default DL BLER-to-MCS numerical rules are equivalent; no SNR input or fixed throughput cap.',
    'own_source': {
        'gNB_scheduler_primitives.c': '889-928: nr_adapt_mcs_from_bler/update_bler_stats; 3087 init_bler_stats; 3198 connected-UE init',
        'gNB_scheduler_dlsch_default_policies.c': '145-171: select and persist MCS for new-transmission candidates',
        'gNB_scheduler_dlsch.c': 'new candidate after available HARQ and dlsch_to_schedule; BLER update before policy; retransmissions retain original MCS'
    },
    'vendor_source': 'gNB_scheduler_primitives.c:806-842 combined get_mcs_from_bler, 2981 init, 3086 connected-UE init',
    'rules': {
        'update_min_frame_interval': 10,
        'interval_ms': 100,
        'bler_window': 'delta(rounds[1]) / delta(rounds[0]), or previous BLER if no first transmissions',
        'filter': '0.9 * previous + 0.1 * window',
        'up': 'BLER strictly below lower AND new transmissions >3 AND MCS<max: +1',
        'down': 'BLER strictly above upper OR new transmissions <=3: -1',
        'hold': 'otherwise',
        'initial': 'MCS=min_mcs; BLER=(lower+upper)/2=0.10; counters zero in freshly allocated UE',
        'defaults': {'dl_bler_target_lower': .05, 'dl_bler_target_upper': .15, 'dl_min_mcs': 0},
        'configured_recent': 'clean102/quiet103/clean104/siso108 dl_min_mcs=0, no BLER override'
    },
    'sparse_traffic': 'A window with <=3 first transmissions decreases MCS even without RF errors. Function is only called on a new candidate, so fully idle time alone does not continuously decrement it.',
    'feedback_coupling': 'Missed/negative HARQ feedback causes HARQ retransmission and contributes to round1 numerator; detected PUCCH SNR is not an input to adaptation.',
    'recent_interpretation': {
        'clean102': 'One RNTI; MCS ramp 0->8->16, usually14-15; first two seconds sparse startup then recovery.',
        'quiet103': 'Initial RNTI reaches MCS12-15 and displayed MAC rate ~50Mbps; after RLC max retransmission/reestablishment new RNTI fc21 begins MCS0 and stays0. Residual BLER ~0.07-0.10 lies in hold region.',
        'clean104': 'Resync before first connected stats; MCS0-3 only, 34/51 samples at0. BLER0.05688 is above0.05 and cannot increase MCS; occasional sub0.05 windows allow1-3 before later decreases.',
        'sparsity_limit': 'Recent stable low-MCS intervals still have approximately1400 first transmissions per1.28sec. These coarse samples do not prove100ms burst patterns, but globally sparse traffic alone is insufficient to explain persistentMCS0.',
        'display_rate_caution': 'MAC goodput display in these sources is an EWMA of scheduled first-attempt TB bytes, not measured TCP delivery and not an exact128-frame interval rate.'
    },
    'experiments_not_executed_by_auditor': [
        'min_mcs10, then16 as separate trials, unchanged CRC/HARQ; diagnostic for low-MCS hold, not guaranteed throughput improvement.',
        'Alternative separate trial lower0.08/upper0.15 to allow ramp through residual6-8% HARQ retransmission; higher coding may increase errors.',
        'Measure PRB/TBS counters before interpreting lower TCP rate as a scheduler policy cap.'
    ],
    'important_update': 'Parent reports siso107/108 now stable MCS median15/max17 and TCP60/57.76Mbps; the earlierMCS0 lock is not current steady-state behavior.'
})

save('scheduler-rlc-cap-audit.json', {
    'finding': 'No default task-priority/PRB quota producing a60Mbps cap was found in current owned gNB source/config.',
    'active_default': {
        'bindings': 'main.c:452-464 binds default LCID, MCS, TDA and nr_dl_proportional_fair; repository-wide production assignments found only here.',
        'budget': 'gNB_scheduler_dlsch.c:891-904 initializes per-beam n_rb_sched to carrierBandwidth273.',
        'rb_allocation': 'default_policies.c:242-277 takes largest free block in full candidate BWP and uses nr_find_nb_rb with pending bytes; no fiveQI/priority/slice cap.',
        'lcid_allocation': 'default_policies.c:282-291 gives every LCID all its pending bytes; actual fill loops active channels until TB full.',
        'qos': 'Candidate carries fiveQI, priority and NSSAI for external policies, but built-in default policies do not use them as byte/PRB budgets.',
        'runtime_evidence': 'siso108: QFI1/5QI9 DRB1 carries all traffic onLCID4; DRB2/3 LCID5/6 remainTX0. No dynamic scheduler library appears in manifest mapped libraries.',
        'vendor': 'Vendor PF also starts from full BWP; it has optional ai_sched RB/MCS force but own current production default pipeline does not use those hooks.'
    },
    'rlc_pdcp': {
        'config_check': 'siso108/run.conf read-only filtered and supplier original273PRB config have no RLC/PDCP timer/mode override.',
        'source_comparison': 'Own vs supplier gnb_paramdef.h from NR_RLC_DRB_AM_GLOBALPARAMS_DESC onward are byte-identical.',
        'defaults': {'mode': 'AM', 't_poll_retransmit_ms': 45, 't_reassembly_ms': 15, 't_status_prohibit_ms': 15,
                     'poll_pdu': 64, 'poll_byte_kB': 500, 'max_retx_threshold': 32, 'rlc_sn_bits': 18,
                     'pdcp_reordering_ms': 100, 'pdcp_sn_bits': 18, 'pdcp_discard': 'infinity'},
        'interpretation': 'Timers may add head-of-line delay under actual losses/reordering, but same settings do not prove host-independent throughput cap. TCP RTT214-234ms alone cannot identify their contribution.',
        'rlc_status': 'siso108 contains some ack_sn<tx_next_ack status rejects, compatible with delayed/duplicate feedback; not proof of wrong RLC implementation.'
    },
    'remaining_capacity_questions': [
        'At ordinary no-CSI PUCCH, nr_acknack_scheduling refuses more than2 HARQ bits/ULslot. ThreeULoccasions per5ms imply at most1200 first+retransmission PDSCH attempts/s before other constraints; supplier has same rule.',
        'Need actual delta PRB/new PDSCH, attempts/s, HARQ RB fraction, TB/RLC bytes and pending-cache snapshots to distinguish allocated-resource limit from queue starvation.',
        'Many unrelated TC-RNTI PRACH detections in siso108 create RA workload, but are not established competing UEs or proof of a60Mbps cap.'
    ],
    'diagnostic': 'gnb-rate-diagnostic.patch is reporting-only defaultoff; read-only gitapplycheck passed. Parent owns deployment.'
})

save('matched-amplitude-experiment.json', {
    'formula': 'TX_AMP = int(min(32767 / 10^(backoff_dB/20),32767))',
    'source': ['openair2/GNB_APP/gnb_config.c:823', 'openair1/SCHED_NR/phy_procedures_nr_gNB.c:127-136',
               'openair1/PHY/NR_TRANSPORT/nr_pbch.c:306', 'openair1/PHY/NR_TRANSPORT/nr_dci.c:177',
               'openair1/PHY/NR_TRANSPORT/nr_dlsch.c:572-573'],
    'baseline': {'backoff_db': 30, 'tx_amp': 1036, 'ue_initial_rx_shift': 2, 'ue_post_tune_rx_shift': 1},
    'proposed': {'backoff_db': 36, 'tx_amp': 519, 'ue_initial_rx_shift': 3, 'ue_post_tune_rx_shift': 2},
    'ideal_digital_dl_amplitude_ratio': 2*519/1036,
    'ideal_digital_dl_amplitude_change_db': 20*math.log10(2*519/1036),
    'ssb': 'PSS,SSS,PBCH DMRS/PBCH all use gNB TX_AMP; they scale with backoff as do PDCCH/PDSCH.',
    'interpretation_limits': [
        'Equal desired digital signal amplitude does not mean equal SNR: receiver thermal/interference noise is not reduced by gNB TX backoff, then is amplified by extraRXshift.',
        'Lower TX amplitude also removes observed digital TX saturation before DAC; improvement distinguishes aggregate TX-path nonlinear effects, not uniquely analogPA compression.',
        'UE own uplink self-leakage does not decrease with gNB TX backoff; postshift2 may add clipping in UL portions. Do not mix UL leakage RMS with DL useful-signal amplitude.',
        'I/Q quantization and rounding make equality approximate. Parent controls execution; audit did not runRF.'
    ]
})
print('Saved MCS, scheduler/RLC and matched-amplitude evidence JSON.')
