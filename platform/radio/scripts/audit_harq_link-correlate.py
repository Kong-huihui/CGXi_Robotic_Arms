"""Correlate sparse metadata traces; absence and ambiguous cycles stay unknown.

Clock offsets are host clock minus common reference (positive means host ahead).
The protocol key is feedback SFN/slot + RNTI + HARQ PID/DAI. Corrected timestamps
only disambiguate repeated 10.24-second SFN cycles, not identify the HARQ process.
"""
import argparse
import collections
import json
import re
from pathlib import Path

TAGS = {1:'UE_DCI', 2:'UE_CRC', 3:'UE_ACK', 4:'UE_CONFIG', 5:'UE_GEN',
        6:'GNB_PHY', 7:'GNB_MAC', 8:'UE_DECODE_EARLY_RETURN', 9:'GNB_MAC_MISSING'}

class TraceRows(list):
    """Index only the pre-existing exact radio-key filter; cycle/time checks stay unchanged."""
    def __init__(self,rows=()):
        super().__init__(rows)
        self.by_radio_key=collections.defaultdict(list)
        for row in self:
            self.by_radio_key[(row['tag'],row['f'],row['s'],row['rnti'])].append(row)

def read_trace(path, role, offset):
    records, statuses = [], []
    for line_no, line in enumerate(Path(path).read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        if 'HARQ_LINK ' not in line and 'HARQ_LINK_STATUS ' not in line:
            continue
        payload = line.split('HARQ_LINK_STATUS ' if 'HARQ_LINK_STATUS ' in line else 'HARQ_LINK ', 1)[1]
        raw = dict(re.findall(r'(\w+)=([^\s]+)', payload))
        row = {key: int(value) if re.fullmatch(r'-?\d+', value) else value for key, value in raw.items()}
        row.update(role=role, line=line_no)
        if 'tag' in row:
            row['tag_name'] = TAGS.get(row['tag'], 'UNKNOWN')
            row['corrected_wall_s'] = row['wall_ns'] / 1e9 - offset if offset is not None else None
            records.append(row)
        else:
            statuses.append(row)
    return TraceRows(records), statuses


def same_radio(a, b):
    return all(a.get(k) == b.get(k) for k in ('f', 's', 'rnti'))


def choose(rows, anchor, tag, constraints=(), tolerance=0.5, cross_host=False):
    pool=rows.by_radio_key.get((tag,anchor['f'],anchor['s'],anchor['rnti']),()) if isinstance(rows,TraceRows) else rows
    candidates = [r for r in pool if r['tag'] == tag and same_radio(r, anchor)
                  and all(r.get(key) == value for key, value in constraints)]
    if cross_host:
        if anchor.get('corrected_wall_s') is None or any(r.get('corrected_wall_s') is None for r in candidates):
            return None, 'uncalibrated_clock'
        candidates = [r for r in candidates if abs(r['corrected_wall_s']-anchor['corrected_wall_s']) <= tolerance]
    else:
        # All TU clocks use the same host CLOCK_MONOTONIC_RAW.
        candidates = [r for r in candidates if abs(r['mono_ns']-anchor['mono_ns']) <= tolerance * 1e9]
    return (candidates[0], None) if len(candidates) == 1 else (None, 'missing' if not candidates else 'ambiguous')


def expected_cyclic_shift(n_harq, payload, sr):
    if n_harq == 1:
        return ([3, 9] if sr else [0, 6])[payload & 1]
    if n_harq == 2:
        return ([1, 4, 10, 7] if sr else [0, 3, 9, 6])[payload & 3]
    return None


def correlate(gnb, ue, statuses=(), tolerance=0.5):
    results = []
    for mac in (r for r in gnb if r['tag'] == 7):
        chain = {'gnb_mac': mac}
        problems = []
        phy, why = choose(gnb, mac, 6, [('bit', mac['bit'])], tolerance)
        if phy: chain['gnb_phy'] = phy
        else: problems.append('gnb_phy_' + why)
        ack, why = choose(ue, mac, 3, [('pid', mac['pid']), ('cw', 0), ('bit', mac['bit'])], tolerance, True)
        if ack:
            chain['ue_ack'] = ack
            dci, why = choose(ue, ack, 1, [('pid', ack['pid']), ('cw', 0), ('dai', ack['dai'])], tolerance)
            if dci: chain['ue_dci'] = dci
            else: problems.append('ue_dci_' + why)
            crc_constraints = [('pid', ack['pid']), ('cw', 0)]
            if dci:
                crc_constraints += [('dl_f', dci['dl_f']), ('dl_s', dci['dl_s'])]
            crc, why = choose(ue, ack, 2, crc_constraints, tolerance)
            if crc: chain['ue_crc'] = crc
            else:
                early, _ = choose(ue, ack, 8, crc_constraints, tolerance)
                if early:
                    chain['ue_decode_early_return'] = early
                    problems.append('ue_decode_early_return_recorded')
                else:
                    problems.append('ue_crc_' + why)
            config, why = choose(ue, ack, 4, [('format', 0)], tolerance)
            if config:
                chain['ue_config'] = config
                gen, why = choose(ue, config, 5,
                                  [(k, config[k]) for k in ('format','prb','symbol','initial_cs')], tolerance)
                if gen: chain['ue_gen'] = gen
                else: problems.append('ue_gen_' + why)
            else:
                problems.append('ue_config_' + why)
        else:
            problems.append('ue_ack_' + why)
        result = {'key': {k:mac[k] for k in ('f','s','rnti','pid','bit')},
                  'classification': 'incomplete_or_ambiguous', 'problems': problems, 'chain': chain}
        if not problems:
            crc, ack, config, gen, phy = (chain[k] for k in ('ue_crc','ue_ack','ue_config','ue_gen','gnb_phy'))
            bit, n = mac['bit'], config['n_harq']
            if n not in (1, 2) or bit < 0 or bit >= n or ack['dai'] != bit + 1:
                result['problems'].append('unsupported_codebook_or_dai')
            else:
                # get_downlink_ack reverses the DAI-ordered bit string before F0 mapping.
                emitted_ack = (config['payload'] >> (n - 1 - bit)) & 1
                expected_cs = expected_cyclic_shift(n, config['payload'], config['sr'])
                result.update(emitted_ack=emitted_ack, expected_cyclic_shift=expected_cs,
                              crc_to_ack_build_us=(ack['mono_ns']-crc['mono_ns'])/1000,
                              ack_build_to_generation_us=(gen['mono_ns']-ack['mono_ns'])/1000)
                if emitted_ack != ack['ack'] or config['mcs'] != expected_cs or gen['mcs'] != expected_cs:
                    result['classification'] = 'ue_ack_encoding_or_generation_mismatch'
                elif any(config[k] != phy[k] for k in ('n_harq','prb','symbol','initial_cs','format')):
                    result['classification'] = 'ue_gnb_pucch_configuration_mismatch'
                elif ack['ready'] == 0:
                    result['classification'] = 'ue_ack_not_ready_at_build'
                elif crc['mono_ns'] > ack['mono_ns'] or gen['mono_ns'] < ack['mono_ns']:
                    result['classification'] = 'ue_state_or_event_order_mismatch'
                elif ack['ack'] != crc['crc']:
                    result['classification'] = 'ue_crc_ack_state_mismatch'
                elif phy['ack'] != mac['ack'] or phy['conf'] != mac['conf'] or mac['ready'] != (mac['ack'] == 1 and mac['conf'] == 0):
                    result['classification'] = 'gnb_phy_mac_outcome_mismatch'
                elif crc['crc'] == 1 and (phy['ack'] != 1 or phy['conf'] != 0):
                    result['classification'] = 'ack_generated_but_feedback_path_failed'
                elif crc['crc'] == 0:
                    result['classification'] = ('ue_decode_failed_and_feedback_dtx' if phy['conf'] != 0 else
                                                'ue_decode_failed_nack_received' if phy['ack'] == 0 else
                                                'nack_generated_but_gnb_received_ack')
                else:
                    result['classification'] = 'ack_success'
        results.append(result)
    sites = {}
    for row in statuses:
        key = row['role'] + ':' + row['site']
        old = sites.get(key)
        if not old or row.get('attempted',0) >= old.get('attempted',0):
            sites[key] = row
    expected_sites = {'gnb:GNB_MAC','gnb:GNB_PHY','ue:UE_CRC','ue:UE_MAC','ue:UE_GEN'}
    return {'counts':dict(collections.Counter(r['classification'] for r in results)),
            'links':results, 'collector_status':sites,
            'missing_collector_sites':sorted(expected_sites-set(sites)),
            'capture_has_reported_drops': any(r.get('dropped',0) or r.get('output_errors',0) for r in statuses),
            'unmatched_gnb_mac_missing_events':[r for r in gnb if r['tag']==9],
            'limitations':[
                'Matched generator completion proves digital PUCCH0 generation, not timely IFFT/DMA/radio emission.',
                'A generated ACK followed by gNB DTX/NACK identifies the feedback path, not uniquely a gNB decoder bug.',
                'decodeResult=0 is a UE decoding failure; it does not by itself distinguish RF damage from software decoder failure.',
                'Missing records can arise from missed DCI, unsampled/unsupported format, collector startup/drop/termination, or key mismatch; never infer an absent transmission.',
                'Only SISO codeword0 and PUCCH0 one/two-bit HARQ codebooks are classified.',
                'Calibrated clock offsets are required across hosts: even a unique radio key could be from the wrong SFN cycle if other records were dropped.',
                'Status counters are asynchronous snapshots; process termination can omit an unflushed tail. Require ready status for all five sites and a later clean status covering the compared interval.'
            ]}


def readable(result, limit=30):
    lines = ['feedback | RNTI | PID/bit | UE MCS/TBSbits/segments | UE CRC/ready/ACK | generation CS | gNB ACK/conf | classification']
    for link in result['links'][:limit]:
        key, c = link['key'], link['chain']
        get = lambda section, field: c.get(section,{}).get(field,'?')
        lines.append(f"{key['f']}.{key['s']} | {key['rnti']:04x} | {key['pid']}/{key['bit']} | "
                     f"{get('ue_crc','mcs')}/{get('ue_crc','tbs_bits')}/{get('ue_crc','done_segments')}:"
                     f"{get('ue_crc','segments')} | "
                     f"{get('ue_crc','crc')}/{get('ue_ack','ready')}/{get('ue_ack','ack')} | "
                     f"{get('ue_gen','mcs')} | {get('gnb_phy','ack')}/{get('gnb_phy','conf')} | {link['classification']}")
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gnb', required=True)
    parser.add_argument('--ue', required=True)
    parser.add_argument('--gnb-clock-offset-s', type=float, default=0)
    parser.add_argument('--ue-clock-offset-s', type=float)
    parser.add_argument('--tolerance-s', type=float, default=0.5)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if not 0 < args.tolerance_s < 5:
        raise SystemExit('Tolerance must be below half an SFN cycle')
    g, gs = read_trace(args.gnb, 'gnb', args.gnb_clock_offset_s)
    u, us = read_trace(args.ue, 'ue', args.ue_clock_offset_s)
    result = correlate(g, u, gs + us, args.tolerance_s)
    Path(args.output).write_text(json.dumps(result,indent=2),encoding='utf-8')
    Path(args.output).with_suffix('.txt').write_text(readable(result),encoding='utf-8')
    print(json.dumps(result['counts'], indent=2))
