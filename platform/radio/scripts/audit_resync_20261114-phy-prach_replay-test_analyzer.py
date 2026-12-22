"""Numerical diagnostic checks, not a certification or full RF validation."""
import json
from pathlib import Path
import numpy as np
import analyze_pracf as a

HERE=Path(__file__).resolve().parent
rng=np.random.default_rng(194)
center=-47010000
bank=a.read_bank(HERE/'private/templates/amp2048',center)
results=[]
for name, x in [('zero',np.zeros(4096,np.complex64)),('constantDC',np.full(4096,15+29j,np.complex64)),('exactZeroAmpTemplate',a.load_iq(HERE/'private/templates/amp0/preamble-23.iq16'))]:
    q=a.quality(x);assert not q['accepted'];results.append({'case':name,'pass':True,'reason':q['reason']})
for pre,cfo in [(23,800),(63,-1200),(1,0)]:
    raw=(rng.normal(0,6,400000)+1j*rng.normal(0,6,400000)+100-70j).astype(np.complex64)
    t=a.load_iq(HERE/('private/templates/amp2048/preamble-%02d.iq16'%pre))
    pos=100000
    raw[pos:pos+len(t)]+=.05*t*np.exp(2j*np.pi*cfo*np.arange(len(t))/a.FS)
    candidates=a.correlate_bank(a.downmix(raw,center),bank)
    accepted=[c for c in candidates if c['candidate_passes_heuristic_gates']]
    matching=[c for c in accepted if c['preamble']==pre and abs(c['useful_start_candidate_offset_samples']-(pos+1216))<=16]
    assert matching,(pre,candidates[:2])
    best=max(matching,key=lambda c:c['four_period_coherence'])
    assert abs(best['residual_cfo_hz_modulo_30000']-cfo)<100,best
    results.append({'case':'injected_waveform','preamble':pre,'cfo_hz':cfo,'pass':True,'matched':best})
raw=(rng.normal(0,6,400000)+1j*rng.normal(0,6,400000)+100-70j).astype(np.complex64)
noise=a.correlate_bank(a.downmix(raw,center),bank)
assert not any(c['candidate_passes_heuristic_gates'] for c in noise),noise[:2]
results.append({'case':'seeded_white_noise_only','pass':True,'maximum_coherence':max(c['four_period_coherence'] for c in noise),'note':'One seeded noise realization does not calibrate global false-alarm probability.'})
(HERE/'analyzer-tests.json').write_text(json.dumps({'tests':results,'passed':len(results)},indent=2,allow_nan=False)+'\n',encoding='utf-8')
print(json.dumps({'passed':len(results),'noise_maximum_coherence':results[-1]['maximum_coherence']}))
