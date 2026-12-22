from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import numpy as np
from analyze_iq_capture import analyze_samples,pss,sss,N,BINS,SSS_OFFSET
tests=[]
for dc in (0j,2+25j,-11-6j):
    a=analyze_samples(np.full(60000,dc,np.complex64))
    assert a['status']=='rejected' and all(not r['peaks'] for r in a['records'])
    tests.append({'name':'constant_'+str(dc),'passed':True})
for dc in (0j,1000-2000j):
    v=np.full(60000,dc,np.complex64);pos=2048;nid2=1;nid1=42
    for where,seq in [(pos,pss(nid2)),(pos+SSS_OFFSET,sss(nid1,nid2))]:
        f=np.zeros(N,np.complex64);f[BINS]=seq
        v[where:where+N]+=(np.fft.ifft(f)*np.sqrt(N)*300).astype(np.complex64)
    a=analyze_samples(v);row=next(x for x in a['records'][nid2]['peaks'] if x['sample']==pos)
    assert row['status']=='unvalidated_candidate' and row['sss_best_pci']==3*nid1+nid2
    assert row['sss_equalized_coherence']>.999 and row['pss_flat_channel_coherence']>.999
    tests.append({'name':'synthetic_PSS_SSS_plus_DC_'+str(dc),'passed':True,'pci':row['sss_best_pci'],'coherence':row['sss_equalized_coherence']})
    valid=np.ones(len(v),bool);valid[pos:pos+960]=False;b=analyze_samples(v,valid)
    assert not any(x['sample']==pos for r in b['records'] for x in r['peaks'])
    tests.append({'name':'exclude_invalid_PSS_'+str(dc),'passed':True})
a=analyze_samples(np.ones(60000,np.complex64),np.zeros(60000,bool))
assert a['status']=='rejected' and a['reject_reason']=='no_valid_samples'
tests.append({'name':'no_valid_samples','passed':True})
result={'passed':len(tests),'tests':tests,'analyzer_sha256':hashlib.sha256((ROOT/'analyze_iq_capture.py').read_bytes()).hexdigest(),
        'scope':'Synthetic waveform/DC/mask regressions only; no real-cell detection or RF action'}
(Path(__file__).parent/'iq-dc-test-results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result))
