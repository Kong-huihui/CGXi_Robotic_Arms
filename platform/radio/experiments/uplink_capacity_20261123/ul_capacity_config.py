"""Derive a bounded capacity test config from the exact deployed SO101 config."""
import hashlib
import re

from nr_tdd_profile import field, values

BASE_SHA = '7482ebc486959f0b9857c65d0a0ed3b2eaf1406fbd4008102a8e953c1d4238bb'
PROFILES = {
    'k6': (6, 'dl5ul4', 18, 2, 135),
    'k4': (4, 'dl5ul4', 18, 2, 135),
    'k6-mcs28': (6, 'dl5ul4', 28, 2, 135),
    'k6-al8x3': (6, 'dl5ul4', 28, 3, 135),
    'ul6-mcs28': (4, 'dl3ul6s10', 28, 2, 135),
    'ul6-al8x3': (4, 'dl3ul6s10', 28, 3, 135),
    'ul6-al2x4': (4, 'dl3ul6s10', 28, 0, 135),
    'ul6-al8x3-prb145': (4, 'dl3ul6s10', 28, 3, 145),
    'ul6-al8x3-prb160': (4, 'dl3ul6s10', 28, 3, 160),
    'ul6-al8x3-prb200': (4, 'dl3ul6s10', 28, 3, 200),
    'ul6-al8x3-prb220': (4, 'dl3ul6s10', 28, 3, 220),
    'ul6-al8x3-prb273': (4, 'dl3ul6s10', 28, 3, 273),
    'k6-al8x3-prb160': (6, 'dl5ul4', 28, 3, 160),
    'k6-al8x3-prb200': (6, 'dl5ul4', 28, 3, 200),
    'original': (8, 'dl5ul4', 18, 2, 135),
    'ul5-al8x3': (4, 'dl4ul5', 28, 3, 135),
    'ul5-al8x3-bler11': (4, 'dl4ul5', 28, 3, 135),
    'ul5-al8x3-prb145-bler11': (4, 'dl4ul5', 28, 3, 145),
    'ul5-al8x3-prb160': (4, 'dl4ul5', 28, 3, 160),
    'ul5-al8x3-prb160-bler11': (4, 'dl4ul5', 28, 3, 160),
    'ul5-al8x3-prb200-bler11': (4, 'dl4ul5', 28, 3, 200),
    'ul5-al8x3-prb180-bler11': (4, 'dl4ul5', 28, 3, 180),
    'ul5-al8x3-prb220-bler11': (4, 'dl4ul5', 28, 3, 220),
    'ul5-al8x3-prb240-bler11': (4, 'dl4ul5', 28, 3, 240),
    'ul5-al8x3-prb260-bler11': (4, 'dl4ul5', 28, 3, 260),
    'ul5-al8x3-prb255-bler11': (4, 'dl4ul5', 28, 3, 255),
    'ul5-al8x3-l123-bler11': (4, 'dl4ul5', 28, 3, 123),
    'ul5-al8x3-m123-bler11': (4, 'dl4ul5', 28, 3, 123),
    'ul5-al8x3-h123-bler11': (4, 'dl4ul5', 28, 3, 123),
    'ul5-al8x3-shifted200-bler11': (4, 'dl4ul5', 28, 3, 200),
    'ul5-al8x3-prb200': (4, 'dl4ul5', 28, 3, 200),
    'ul4s10-al8x3-prb160': (6, 'dl5ul4s10', 28, 3, 160),
    'k6-al8x3-prb160-bler11': (6, 'dl5ul4', 28, 3, 160),
    'k6-al8x3-prb160-ct1': (6, 'dl5ul4', 28, 3, 160),
    'k6-al8x3-prb160-ct1-bler11': (6, 'dl5ul4', 28, 3, 160),
    'k6-al8x3-prb200-bler11': (6, 'dl5ul4', 28, 3, 200),
    'ul6-al8x3-prb160-bler11': (4, 'dl3ul6s10', 28, 3, 160),
    'ul6-al8x3-bler11': (4, 'dl3ul6s10', 28, 3, 135),
    'ul6-al8x3-prb200-bler11': (4, 'dl3ul6s10', 28, 3, 200),
    'k6-al8x3-prb160-min6': (6, 'dl5ul4', 28, 3, 160),
    'k6-al8x3-l123': (6, 'dl5ul4', 28, 3, 123),
    'k6-al8x3-m123': (6, 'dl5ul4', 28, 3, 123),
    'k6-al8x3-h123': (6, 'dl5ul4', 28, 3, 123),
}
PRB_PLACEMENT = {
    'k6-al8x3-m123':75,
    'k6-al8x3-h123':139,
    'ul5-al8x3-m123-bler11':75,
    'ul5-al8x3-h123-bler11':139,
    'ul5-al8x3-shifted200-bler11':36,
}
PROFILES.update({name+'-ra70': fields for name,fields in list(PROFILES.items())})


def configure(raw, profile):
    if hashlib.sha256(raw).hexdigest() != BASE_SHA:
        raise ValueError('Capacity profile input differs from the sealed SO101 configuration')
    k2, tdd, max_mcs, al8, prbs = PROFILES[profile]
    variant=profile.removesuffix('-ra70')
    min_mcs=6 if max_mcs == 18 or variant.endswith('-min6') else 0
    start=PRB_PLACEMENT.get(variant,0)
    lower_bler=0.11 if variant.endswith('-bler11') else 0.05
    text = raw.decode('utf-8')

    def replace(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError('Expected exactly one sealed configuration field')
        text = text.replace(old, new)

    replace('min_rxtxtime = 8;', f'min_rxtxtime = {k2};')
    if tdd != 'dl5ul4':
        fields = {'nrofDownlinkSlots':'downlink_slots', 'nrofUplinkSlots':'uplink_slots',
                  'nrofDownlinkSymbols':'special_downlink_symbols',
                  'nrofUplinkSymbols':'special_uplink_symbols'}
        before, after = values('dl5ul4'), values(tdd)
        for native, key in fields.items():
            assert field(text,native) == before[key]
            pattern = rf'(?m)^(\s*{native}\s*=\s*)\d+(\s*;)'
            text, count = re.subn(pattern, lambda m:m[1]+str(after[key])+m[2], text)
            assert count == 1
    if max_mcs == 28:
        replace('ul_min_mcs = 6;\n  ul_max_mcs = 18;', f'ul_min_mcs = {min_mcs};\n  ul_max_mcs = 28;')
    if lower_bler != 0.05:
        replace('  ul_max_mcs = 28;', '  ul_max_mcs = 28;\n  ul_bler_target_lower = 0.11;')
    if al8 == 0:
        replace('uess_agg_levels = [0, 0, 0, 2, 0];', 'uess_agg_levels = [0, 4, 0, 0, 0];')
    elif al8 == 3:
        replace('uess_agg_levels = [0, 0, 0, 2, 0];', 'uess_agg_levels = [0, 0, 0, 3, 0];')
    threshold=70 if profile.endswith('-ra70') else 120
    if threshold!=120:
        replace('prach_dtx_threshold = 120;',f'prach_dtx_threshold = {threshold};')
    if prbs != 135:
        pattern = r'(?m)^(\s*ul_prbblacklist\s*=\s*")([^"\n]*)(")'
        match, = re.finditer(pattern, text)
        if match[2] != ','.join(map(str,range(135,272))):
            raise ValueError('Unexpected original PUSCH resource limit')
        # Retain the low PRACH/control island and high PUCCH edge when testing a shifted band.
        permitted = set(range(start,start+prbs)) | set(range(12)) | {272}
        mask = ','.join(str(rb) for rb in range(273) if rb not in permitted)
        text = text[:match.start(2)] + mask + text[match.end(2):]
    config = text.encode('utf-8')
    proof = {'profile':profile, 'min_rxtxtime':k2, 'tdd':tdd, 'ul_mcs':[min_mcs,max_mcs], 'ul_bler_target_lower':lower_bler,
             'al8_candidates':al8, 'max_low_prbs':prbs, 'PUSCH_test_region_start':start, 'prach_dtx_threshold_x10':threshold, 'parent_sha256':BASE_SHA,
             'config_sha256':hashlib.sha256(config).hexdigest()}
    if '-ct1' in variant:
        proof['gnb_chest_time'] = 1
    if al8 == 0:
        proof['uess_candidates'] = [0, 4, 0, 0, 0]
    return config, proof
