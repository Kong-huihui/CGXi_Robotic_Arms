"""Offline NR carrier/SSB arithmetic audit. Writes no production config."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).parent
sources = json.loads((OUT / 'vendor_primary_sources.json').read_text())


def href(key, clauses):
    s = sources[key]
    return dict(url=s['url'], sha256=s.get('sha256'), clauses=clauses)


def hz(n):
    return 3_000_000_000 + (n - 600_000) * 15_000


def placement(point_a, ssb, center):
    nrbs, scs, bw, guard = 273, 30_000, 100_000_000, 845_000
    fa, fs, fc = hz(point_a), hz(ssb), hz(center)
    assert fc == fa + nrbs * 12 // 2 * scs
    assert (fs - 3_000_000_000) % 1_440_000 == 0
    gscn = 7499 + (fs - 3_000_000_000) // 1_440_000
    lowest_re_edge = fa - scs // 2
    highest_re_edge = fa + (nrbs * 12 - 1) * scs + scs // 2
    ssb_first_re = fs - 120 * scs
    assert (ssb_first_re - fa) % (12 * 15_000) == 0
    return dict(point_a_nr_arfcn=point_a, point_a_hz=fa, ssb_nr_arfcn=ssb, ssref_hz=fs,
                center_nr_arfcn=center, center_hz=fc, channel_raster_30khz=bool(center % 2 == 0),
                center_in_n78_raster=620000 <= center <= 653332 and center % 2 == 0,
                ssb_gscn=gscn, ssb_gscn_in_n78_case_c=7711 <= gscn <= 8051,
                transmission_grid_span_hz=nrbs * 12 * scs,
                lowest_re_edge_hz=lowest_re_edge, highest_re_edge_hz=highest_re_edge,
                nominal_channel_lower_hz=fc - bw // 2, nominal_channel_upper_hz=fc + bw // 2,
                minimum_guardband_hz=guard,
                latest_possible_channel_lower_with_minimum_guard_hz=lowest_re_edge - guard,
                channel_within_n78=fc - bw // 2 >= 3_300_000_000 and fc + bw // 2 <= 3_800_000_000,
                lower_channel_margin_to_n78_hz=fc - bw // 2 - 3_300_000_000,
                ssb_first_re_hz=ssb_first_re,
                ssb_lowest_re_edge_hz=ssb_first_re - scs // 2,
                ssb_highest_re_edge_hz=ssb_first_re + 239 * scs + scs // 2,
                offset_to_point_a_15khz_prbs=(ssb_first_re - fa) // (12 * 15_000),
                k_ssb=0, ue_ssb_start_subcarrier_30khz=(ssb_first_re - fa) // scs,
                prach_rb_allocation_first=0, prach_rb_allocation_count=12,
                prach_allocation_lowest_re_edge_hz=lowest_re_edge,
                prach_allocation_highest_re_edge_hz=fa + (12 * 12 - 1) * scs + scs // 2)


old = placement(620016, 623232, 623292)
new = placement(620112, 623328, 623388)
assert not old['channel_within_n78'] and new['channel_within_n78']
assert old['lower_channel_margin_to_n78_hz'] == -620000
assert new['lower_channel_margin_to_n78_hz'] == 820000
assert new['ssb_gscn'] == old['ssb_gscn'] + 1
for key in ('offset_to_point_a_15khz_prbs', 'k_ssb', 'ue_ssb_start_subcarrier_30khz'):
    assert old[key] == new[key]

report = dict(
    status='Current declared n78 100MHz channel placement fails the audited band-edge constraint; coordinated +1.44MHz candidate fixes the arithmetic boundary/raster issue, not a completed RF conformance test.',
    no_actions='No RF, SSH, production configuration or source changes. Proposed fields are a reviewable plan only.',
    interpretation_zh='ARFCN落在n78栅格内只是必要条件。当前100MHz频道下边3299.38MHz低于n78下界3300MHz 620kHz，不能以273PRB资源跨度落带内证明100MHz频道合法。该项是具体配置符合性缺陷，而不仅仅缺少认证。历史112/200Mbps仍是真实吞吐记录，但必须披露当时频率配置；修正后需要新case重新验证。',
    standards=[
        href('ue_rf38_101_1_v1814', ['3.2 Fc definition', '5.2 Table5.2-1 n78', '5.3.3 Table5.3.3-1 p58', '5.4.2.1 Table5.4.2.1-1 p75', '5.4.2.2 Table5.4.2.2-1 p76', '5.4.2.3 Table5.4.2.3-1 NOTE1 pp76-78']),
        href('rf38_104', ['3.1 channel edge', '5.3.2 Table5.3.2-1', '5.3.3 Table5.3.3-1 p41', '5.4.2.3 Table5.4.2.3-1 n78 p54', '5.4.3.1 Table5.4.3.1-1 p58', '5.4.3.2 Table5.4.3.2-1 p59', '5.4.3.3 Table5.4.3.3-1 n78 p61']),
        href('rrc38_331', ['6.3.2 RACH-ConfigGeneric: msg1-FrequencyStart p277']),
        href('physical38_211', ['6.3.3.2 Table6.3.3.2-1 p77: L_RA139, PRACH30kHz/PUSCH30kHz =>12RB,kbar2', '6.3.3.2 Table6.3.3.2-3 FR1 unpaired index98 p86'])],
    normative_paraphrase='TS38.101-1 Table5.4.2.3-1 Note1 excludes channels extending beyond the operating-band edge. The100MHz/30kHz minimum guard is845kHz. The n78 raster includes623292, but carrier placement must also satisfy the edge rule. For273 RB, FREF maps to k6 in PRB136; the lowest resource-element edge is FREF−49.155MHz. Its minimum-guard boundary is FREF−50MHz.',
    clarification='98.28MHz is the configured resource-grid span, not a measured99%-power occupied bandwidth. Calling it occupied bandwidth without RF measurement is imprecise. The asymmetric-guard allowance cannot repair this case: any channel lower edge respecting845kHz below the lowest RE must be <=3299.38MHz.',
    old=old, proposed=new,
    exact_changes=[
        {'field':'gNB servingCellConfigCommon.absoluteFrequencySSB','old':623232,'new':623328},
        {'field':'gNB servingCellConfigCommon.dl_absoluteFrequencyPointA','old':620016,'new':620112},
        {'field':'UE -C / initial nominal carrier Hz','old':3349380000,'new':3350820000},
        {'field':'UE reliable startup expected rx/tx LO Hz and software-FO verification expected nominal','old':3349380000,'new':3350820000},
        {'field':'gNB derived carrier Hz / hardware target','old':3349380000,'new':3350820000},
        {'field':'explicit UL absoluteFrequencyPointA only if a template/override actually contains it','old':620016,'new':620112,'condition':'Current cached template omits an explicit UL PointA and inherits it; do not inject an unregistered field.'}],
    unchanged={'band':78,'channel_bandwidth_mhz':100,'carrier_prb':273,'SCS_khz':30,'dl_ul_offset_to_carrier':0,'initial_DL_UL_BWP_RIV':1099,'offsetToPointA':248,'k_SSB':0,'UE_ssb_start_subcarrier':1488,'SSB_case':'C','SSB_SCS_khz':30,'TDD':'5ms,7DL slots+6DL/4guard/4UL mixed symbols+2UL slots','prach_ConfigurationIndex':98,'prach_format':'A2','prach_msg1_FDM_enum':0,'prach_msg1_FDM_occasions':1,'prach_msg1_FrequencyStart':0,'prach_RootSequenceIndex_PR':2,'prach_RootSequenceIndex':1,'msg1_SubcarrierSpacing_enum':1},
    PRACH_reasoning='PRACH30kHz/PUSCH30kHz short139 sequence occupies the same12-RB allocation starting at UL-BWP PRB0. Translation preserves BWP-relative frequency allocation, root, FDM, SCS and TDD timing. TableFR1-unpaired index98 remains A2 with x2/y1/subframe9/start-symbol0; this absolute-frequency translation does not alter the time occasions. This is a mapping check, not a complete RA conformance or RF proof.',
    required_preflight=['Use a new case and preserve old results/config hashes; no rewriting old measurement provenance.', 'Check generated gNB config values and derived radio center, both hardware ACK target/readback fields, UE command and software-FO/control verifier frequency allowlists; these currently hardcode3349380000 and must be coordinated.', 'Verify SIB/UE offsetToPointA248/kSSB0/273PRB/30kHz and PDU/security gates after restart.', 'Verify new SSB GSCN7742 and n78/raster/channel edges before RF; do not apply only+630kHz LO because that breaks the coherent SSB/grid configuration.', 'Run the same receiver-based profile after correction to establish a distinct standards-placement-corrected result; passing this arithmetic check still does not certify EVM/ACLR/spectral mask/receiver characteristics.'],
    provenance=[dict(path=p,sha256=hashlib.sha256((ROOT/p).read_bytes()).hexdigest()) for p in ['private_snapshots/bearer_audit/gnb-config.conf','private_snapshots/bearer_audit/link-gnb.conf','private_snapshots/bearer_audit/vendor_gnb-config.conf','private_snapshots/recent/long170/ue/manifest.json','private_snapshots/recent/long170/ue/control-verification.json']],
    provenance_limit='The cached pre-long170 templates give exact original PointA/SSB values. Actual long170 manifest/ACK establishes nominal center and actual UE SIB establishes relative offsets. The complete generated long170run.conf is not locally cached; its remote saved SHA is in long170 gNB manifest. Preflight must inspect the newly generated exact config rather than assuming cached templates remain current.')
(OUT/'vendor_channel_placement.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'old':old,'proposed':new,'written':'audit_validity_20261114/vendor_channel_placement.json'}))
