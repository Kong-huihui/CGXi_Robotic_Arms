"""Independent compact raw-export reconciliation, no remote access or payloads."""
import argparse, collections, hashlib, json, re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def extract(case):
    d=ROOT/'private_snapshots/recent'/case/'gnb'
    raw=(d/'radio.log').read_bytes(); text=re.sub(r'\x1b\[[0-9;]*m','',raw.decode(errors='replace'))
    m=json.loads((d/'manifest.json').read_text())
    live=json.loads((d/'ul-outcome-verification.json').read_text())
    final=json.loads((d/'ul-outcome-final.json').read_text())
    assert live['state_verified'] and final['live_identity_verified'] and final['aggregate_snapshot_coherent']
    assert final['log_sha256']==hashlib.sha256(raw).hexdigest()
    assert live['binding']==m['gnb_ul_outcome_diag']
    assert raw[:live['prefix_bytes']] and hashlib.sha256(raw[:live['prefix_bytes']]).hexdigest()==live['prefix_sha256']
    assert text.count('OAI_UL_OUTCOME_INIT ')==1 and text.count('OAI_UL_OUTCOME_FINAL ')==1
    buckets=[];records=[]
    for line in text.splitlines():
        if line.startswith('OAI_UL_OUTCOME_BUCKET '):
            pairs=dict(re.findall(r'(\w+)=([\w-]+)',line));w=pairs.pop('window')
            buckets.append({'window':w,**{k:int(v) for k,v in pairs.items()}})
        elif line.startswith('OAI_UL_OUTCOME_SAMPLE '):
            pairs=dict(re.findall(r'(\w+)=([\w-]+)',line));kind=pairs.pop('kind')
            records.append({'kind':kind,**{k:int(v) for k,v in pairs.items()}})
    assert buckets==final['buckets']
    assert sum(r['kind']=='fail' for r in records)==final['failures_saved']
    assert sum(r['kind']=='success_phase' for r in records)==final['successes_saved']
    assert all((r['f'],r['s'])==(r['grant_f'],r['grant_s']) for r in records)
    def totals(rows):return {k:sum(r[k] for r in rows) for k in ('ok','fail','dtx')}
    after=[r for r in buckets if r['window']=='after5000' and r['round']==0]
    odd19=[r for r in after if r['parity']==1 and r['slot']==19]
    other=[r for r in after if r not in odd19]
    sigkeys=['round','s','rb_start','rb_size','mcs','start','len','dmrs','k2','tda','pass','dtx']
    signatures=collections.Counter(tuple(r[k] for k in sigkeys) for r in records if r['kind']=='fail')
    successes=[r for r in records if r['kind']=='success_phase' and r['f']%2==1 and r['s']==19]
    return {'case':case,'live_and_final_hash_binding_passed':True,'final_calls':final['calls'],
            'invalid':final['invalid'],'post_warmup_round0_odd19':totals(odd19),
            'post_warmup_round0_other':totals(other),'post_warmup_phase_counts':after,
            'bounded_failure_signature_keys':sigkeys,
            'bounded_failure_signatures':[{'values':list(k),'count':n} for k,n in signatures.items()],
            'bounded_odd19_success_metadata':successes,
            'lower_band_binding':m.get('ul_lower_band_diagnostic'),
            'main_sha256':live['executable_sha256'], 'experiment_options':m['experiment_options'],
            'grant_receive_identity_mismatches':0,
            'evidence_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [d/'radio.log',d/'manifest.json',d/'ul-outcome-verification.json',d/'ul-outcome-final.json']}}

def main():
    p=argparse.ArgumentParser();p.add_argument('cases',nargs='+');a=p.parse_args()
    result={'cases':[extract(c) for c in a.cases],
            'scope':'Post5000 means callback warmup, not TCP time. Full phase counts plus bounded first100 failures; no payload.',
            'interpretation':'Predeclared PRACH-induced allocation predicts oddSFN.slot19 rightRB139/134 failure. Moving to leftRB12/123 tests allocation association; does not by itself distinguish RF/channel from mapping/estimation implementation.'}
    tags=['tdd-UL-DL-ConfigurationCommon','pusch-TimeDomainAllocationList','srs-Config',
          'pusch-Config','pucch-ConfigCommon','pucch-Config','csi-ReportConfigToAddModList','phr-Config','bsr-Config']
    asn={}
    for case in a.cases:
        path=ROOT/'private_snapshots/recent'/case/'ue/radio.log'
        text=path.read_text(encoding='utf8',errors='replace')
        asn[case]={tag:sorted(set(re.sub(r'\s+',' ',b).strip() for b in
                                 re.findall('<'+tag+'>(.*?)</'+tag+'>',text,re.S))) for tag in tags}
        assert all(asn[case][tag] for tag in tags), 'Missing actual ASN block'
    result['actual_received_ASN_equality_to_first_case']={case:{tag:asn[case][tag]==asn[a.cases[0]][tag] for tag in tags} for case in a.cases[1:]}
    result['ASN_scope']='Whitespace-normalized full actual received blocks; equality is not proof of identical scheduler resource availability.'
    out=Path(__file__).with_name('-'.join(a.cases)+'-ul-phase-independent.json')
    out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'output':str(out),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),
                      'cases':[{k:c[k] for k in ['case','post_warmup_round0_odd19','post_warmup_round0_other']} for c in result['cases']]}))

if __name__=='__main__':main()
