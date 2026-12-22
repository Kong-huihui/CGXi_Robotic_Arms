"""Offline fixed 80/90 MHz candidates at the historical LO. No RF/SSH/config writes."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).parent
SOURCES = json.loads((OUT / 'vendor_primary_sources.json').read_text())


def candidate(mhz, nrb, point_a, guard, riv, offset, ue_ssb):
    fc, fs, scs = 3349380000, 3348480000, 30000
    fa = 3000000000 + (point_a - 600000) * 15000
    first_ssb = fs - 120 * scs
    low, high = fc - mhz * 500000, fc + mhz * 500000
    edge_low, edge_high = fa - scs // 2, fa + (nrb * 12 - 1) * scs + scs // 2
    assert fc == fa + nrb * 12 // 2 * scs
    assert low >= 3300000000 and high <= 3800000000
    assert edge_low - low == guard and high - edge_high >= guard
    assert (first_ssb - fa) // 180000 == offset and (first_ssb - fa) % 180000 == 0
    assert (first_ssb - fa) // scs == ue_ssb
    assert riv == 275 * (275 - nrb + 1) + 274  # long-BWP branch, start=0
    assert first_ssb >= fa and fs + 119 * scs <= fa + (nrb * 12 - 1) * scs
    assert 0 + 12 <= nrb  # unchanged short139/30kHz PRACH allocation
    fft = 512
    while fft < nrb * 12:
        fft *= 2
    cp, cp0 = fft // 128 * 9, fft // 128 * 11
    samples_ms = 2 * (fft + cp0) + 26 * (fft + cp)
    assert fft == 4096 and samples_ms == 122880
    return dict(channel_bandwidth_mhz=mhz, carrier_prb=nrb, scs_hz=scs,
                center_hz=fc, center_nr_arfcn=623292,
                point_a_hz=fa, point_a_nr_arfcn=point_a,
                ssref_hz=fs, ssb_nr_arfcn=623232, ssb_gscn=7741,
                offset_to_point_a_15khz_prbs=offset, k_ssb=0,
                ue_ssb_start_subcarrier_30khz=ue_ssb,
                initial_DL_UL_BWP_RIV=riv, bwp_start_prb=0, bwp_length_prb=nrb,
                channel_edges_hz=[low, high], resource_element_edges_hz=[edge_low, edge_high],
                guardbands_hz=[edge_low-low, high-edge_high], minimum_guardband_hz=guard,
                ssb_first_re_hz=first_ssb,
                prach=dict(configuration_index=98, format='A2', root_sequence_length=139,
                           msg1_scs_hz=30000, pus_ch_scs_hz=30000,
                           msg1_fdm_enum=0, fd_occasions=1, frequency_start_prb=0,
                           allocation_prbs=12, allocation_within_UL_BWP=True,
                           time_parameters_unchanged=True),
                threequarter_fs_required=0, fft_size=fft,
                sample_rate_mathematical_hz=samples_ms*1000,
                UE_DPDK_rate_at_this_sample_rate=1,
                supported_by_cached_gnb_samplerate_switch=(nrb == 217))


c80 = candidate(80, 217, 620688, 925000, 16499, 192, 1152)
c90 = candidate(90, 245, 620352, 885000, 8799, 220, 1320)
samplerate_path = ROOT / 'audit_vendor_rf/link_adaptation_gnb/common/utils/nr/nr_common.c'
text = samplerate_path.read_text(encoding='utf-8')
mu1 = text.split('} else if (mu == 1) {', 1)[1].split('} else if (mu == 3) {', 1)[0]
assert 'case 217:' in mu1 and 'case 245:' not in mu1
assert '*sample_rate=122.88e6;' in mu1.split('case 217:', 1)[1].split('case 189:', 1)[0]

def ref(key, clauses):
    s = SOURCES[key]
    return dict(url=s['url'], sha256=s.get('sha256'), clauses=clauses)


paths = [
    'audit_vendor_rf/link_adaptation_gnb/common/utils/nr/nr_common.c',
    'audit_vendor_rf/link_adaptation_gnb/manifest.json',
    'audit_timing/gnb/ran/executables/nr-ru.c',
    'audit_resync_20261114/timing/source/ue/openair1/PHY/INIT/nr_parms.c',
    'audit_vendor_rf/ue_control_fixture/ue_control_preview/ran/radio/DPDKRF/dpdkrf_oai.c',
    'private_snapshots/recent/recovery175/gnb/radio.log',
    'private_snapshots/recent/recovery175/ue/radio.log',
]
report = dict(
    status='Fixed 80MHz/217PRB candidate is consistent with the audited raster, band-edge, guardband, SSB and BWP arithmetic and has a cached OAI samplerate implementation. This is an unexecuted synchronization diagnostic, not an RF-conformance certificate or throughput result.',
    no_actions='Local source/official-document analysis only. No SSH, RF, production edits or deployment.',
    candidate_80=c80, candidate_90=c90,
    source_findings=[
        'Own gNB nr_common.c SHA6787dd9c... get_samplerate_and_bw lines812-915: mu1/217 with threequarter_fs=false returns122.88e6 and tx/rx_bw80e6. mu1/245 has no case and reaches AssertFatal. nr-ru.c405 invokes this mapping during RF configuration.',
        'UE nr_parms.c set_scs_parameters lines99-120 selects power-of-two FFT4096 for217PRB or245PRB when threequarter_fs=0. The normal-CP mu1 formula gives122880 samples/ms in either case.',
        'UE adapter sample_rate122880000 case sets g_rate=1. It overwrites tx_bw/rx_bw with100e6; reducing resource-grid/channel allocation therefore does not prove the hardware analog filter narrows. No FPGA-rate or wire/DMA reduction should be claimed.',
        'recovery175 logs explicitly show both gNB fp->threequarter_fs=0 and UE threequarter_fs0. The new fixed plan must retain this and verify runtime4096 FFT/122880000 sample rate; threequarter mode would select92.16e6 for217PRB and is not the proposed experiment.'
    ],
    required_fixed_plan_changes=[
        'From original100MHz/oldLO: DL/UL carrierBandwidth273->217; DL PointA620016->620688; both initial BWP RIV1099->16499; UE -r273->217 and --ssb1488->1152.',
        'SSB ARFCN623232, center3349380000, band78, SCS30kHz, kSSB0 remain original values. Compared with the new100MHz legal plan, also restore SSB623328->623232 and nominal LO3350820000->3349380000 coherently.',
        'Keep actual threequarter_fs0 and hardware sample-rate configuration. Only existing registered configuration fields may be changed; an absent UL PointA inherits the DL value and should not be replaced with an unregistered field.',
        'Keep TDD/PRACH timing and BWP-relative PRACH start0. Verify actual SIB BWP217/offsetToPointA192, hardware frequency state, sample rate and security after starting under parent control.',
        'Use a new case with fixed80MHz identity in manifests/reports; preserve old100MHz results and do not describe this diagnostic as100MHz or restored200Mbps.'
    ],
    limitations=[
        '80MHz changes digital resource allocation and PHY workload; it isolates some old-LO versus new-LO questions but is not a pure frequency-only or throughput-fair comparison.',
        'The245PRB90MHz candidate is standards-arithmetic feasible but unsupported by the audited gNB sampling-rate switch. Do not run it as a configuration-only candidate or silently substitute another sample rate.',
        'The source receipt for nr_common.c is dated2026-11-13; no later known patch touched it. This audit did not freshly inspect the remote binary. Runtime sample-rate and grid assertions remain required.',
        'SSB/PRACH allocation and unchanged timing checks are not full PRACH/RF certification. EVM, ACLR, emission spectrum and PLL locking remain unmeasured.'
    ],
    standards=[
        ref('rf38_104', ['5.2 n78 band', '5.3.2 Table5.3.2-1 p40:80MHz/217 and90MHz/245 at30kHz', '5.3.3 Table5.3.3-1 p41:925/885kHz minimum guards', '5.3.5 Table5.3.5-1 p44 n78 supports80/90MHz', '5.4.2 channel raster', '5.4.3.3 Table5.4.3.3-1 p61 n78 GSCN7711..8051']),
        ref('ue_rf38_101_1_v1814', ['5.3.2/5.3.3 resource grid and guardband', '5.4.2.3 Table5.4.2.3-1 NOTE1:channel must stay within band']),
        ref('rrc38_331', ['6.3.2 BWP locationAndBandwidth uses NRBmax275', '6.3.2 RACH-ConfigGeneric msg1-FrequencyStart relative to UL-BWP PRB0']),
        ref('physical38_211', ['6.3.3.2 Table6.3.3.2-1:short139/30kHz/30kHz occupies12PRB', '6.3.3.2 Table6.3.3.2-3 index98 FR1-unpaired timing'])
    ],
    provenance=[dict(path=p, sha256=hashlib.sha256((ROOT/p).read_bytes()).hexdigest()) for p in paths]
)
(OUT / 'old-lo-80mhz-diagnostic-plan.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(json.dumps(dict(candidate_80=c80, candidate_90=c90)))
