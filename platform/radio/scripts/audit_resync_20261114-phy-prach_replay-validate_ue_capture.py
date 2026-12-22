import argparse,hashlib,json,re
from pathlib import Path
import numpy as np
import analyze_pracf as a

def main():
    p=argparse.ArgumentParser();p.add_argument('capture');p.add_argument('--output',required=True);args=p.parse_args()
    directory=Path(args.capture);bank=a.read_bank(a.HERE/'private/templates/amp2048',-47010000)
    log=(directory.parent/'radio.log').read_text(encoding='utf-8',errors='replace')
    generated=[{'frame':int(m[0]),'slot':int(m[1]),'preamble':int(m[2])} for m in re.findall(r'PRACH \[UE 0\] in frame.slot (\d+)\.(\d+).*preambleIndex = (\d+)',log)]
    rows=[]
    for meta_path in sorted(directory.glob('write-*.json')):
        meta=json.loads(meta_path.read_text());stem=meta_path.stem
        inp=directory/(stem+'-input.iq16');scaled=directory/(stem+'-scaled.iq16')
        i=np.fromfile(inp,dtype='<i2');s=np.fromfile(scaled,dtype='<i2')
        assert len(i)==2*meta['complex_samples'] and len(s)==len(i)
        matches=np.array_equal(np.clip(i.astype(np.int32)*16,-32768,32767).astype(np.int16),s)
        q=a.quality(a.load_iq(inp))
        candidates=a.correlate_bank(a.downmix(a.load_iq(inp),-47010000),bank) if q['accepted'] else []
        accepted=[x for x in candidates if x['candidate_passes_heuristic_gates']]
        best=accepted[0] if accepted else (candidates[0] if candidates else None)
        raw_complex=i.reshape(-1,2);nz=np.flatnonzero(np.any(raw_complex!=0,axis=1))
        row={'id':meta['id'],'oai_timestamp':meta['oai_timestamp'],'hardware_timestamp':meta['hardware_timestamp'],'complex_samples':meta['complex_samples'],
             'scale16_sat_exact':matches,'input_sha256':hashlib.sha256(inp.read_bytes()).hexdigest(),'scaled_sha256':hashlib.sha256(scaled.read_bytes()).hexdigest(),
             'input_quality':q,'nonzero_span_samples':[int(nz[0]),int(nz[-1])+1] if len(nz) else None,
             'best_match':best,'expected_log_generation_by_order':generated[meta['id']] if meta['id']<len(generated) else None}
        row['preamble_matches_log_order']=bool(best and row['expected_log_generation_by_order'] and best['preamble']==row['expected_log_generation_by_order']['preamble'])
        rows.append(row)
    out={'schema':1,'rows':rows,'all_scale16_sat_exact':all(x['scale16_sat_exact'] for x in rows),
         'template_validation':'Exact-generator bank matched to actual adapter input, allowing phase/CFO/time offset. Log-order matching is a separate check; adapter metadata has no explicit frame/preamble.',
         'all_preambles_match_log_order':all(x['preamble_matches_log_order'] for x in rows),
         'observed_template_coherence_min':min(x['best_match']['four_period_coherence'] for x in rows if x['best_match']),
         'not_proven':'NIC transmission, RF radiation and gNB reception are not established by this UE adapter input/scaled capture.'}
    Path(args.output).write_text(json.dumps(out,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in out.items() if k!='rows'}))
    print(json.dumps([{'id':x['id'],'pre':x['best_match']['preamble'] if x['best_match'] else None,'coherence':x['best_match']['four_period_coherence'] if x['best_match'] else None,'cfo':x['best_match']['residual_cfo_hz_modulo_30000'] if x['best_match'] else None,'match_log':x['preamble_matches_log_order']} for x in rows]))

if __name__=='__main__':main()
