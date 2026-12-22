"""Compare actual PRACH observations to the bounded UE transmission records."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import statistics

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('case')
args=parser.parse_args()
assert re.fullmatch(r'ulcap_[A-Za-z0-9_]+',args.case)
case=ROOT/'private_snapshots/recent'/args.case
raw={role:(case/role/'radio.log').read_bytes() for role in ('gnb','ue')}

def parse(fragment):
    return {k.decode():int(v) if re.fullmatch(rb'-?\d+',v) else v.decode()
            for k,v in re.findall(rb'(\w+)=([\w/-]+)',fragment)}

rows=[parse(l) for l in raw['gnb'].splitlines() if b'OAI_PRACH_RX_OBS ' in l]
tx=[parse(l) for l in raw['ue'].splitlines() if b'PRACH_LINEAR_AMP_CALL ' in l]
assert rows and len(tx)<=16
eligible=[r for r in rows if r['result']!='warming']
assert eligible
counts=Counter(r['result'] for r in rows)

def compact(row):
    return {dep:row[dep] for dep in ('elapsed_ms','frame','slot','symbol','preamble','energy_x10','i0_x10','threshold_x10','delay','result')}

matches=[]
for t in tx:
    candidates=[r for r in eligible if (r['frame'],r['slot'])==(t['frame'],t['slot'])]
    rows_matching_preamble=[compact(r) for r in candidates if r['preamble']==t['preamble']]
    matches.append({'ue_generated':t,'gnb_observed_occasions':len(candidates),
                    'opportunity_peak_margins_x10':[r['energy_x10']-r['i0_x10'] for r in candidates],
                    'winning_preamble_matches':rows_matching_preamble})

margins=[r['energy_x10']-r['i0_x10'] for r in eligible]
report={'case':args.case,'rx_count':len(rows),'rx_decisions':dict(counts),'rx_window_ms':rows[-1]['elapsed_ms'],
    'native_thresholds_x10':sorted({r['threshold_x10'] for r in rows}),
    'warmed_peak_margin_x10':{'median':statistics.median(margins),'max':max(margins)},
    'UE_generated_calls_retained':len(tx),'ue_initial_sync_success':raw['ue'].count(b'Initial sync successful'),
    'gnb_RA_accepted_total':raw['gnb'].count(b'Initiating RA procedure'),
    'candidate_frame_slot_preamble_matches':matches,
    'scope':'Receiver examined native slots. Frame numbers repeat every10.24s, so a matching index without time/symbol proof is not confirmation of reception. UE PHY prepares a waveform before host/DAC delivery.',
    'log_sha256':{role:hashlib.sha256(data).hexdigest() for role,data in raw.items()}}
(HERE/(args.case+'-rx-summary.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='candidate_frame_slot_preamble_matches'}))
print('Winning preamble matches',sum(len(x['winning_preamble_matches']) for x in matches))
