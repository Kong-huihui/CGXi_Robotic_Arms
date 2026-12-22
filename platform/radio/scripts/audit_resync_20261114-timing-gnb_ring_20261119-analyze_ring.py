"""Offline channel0 IQ/CP diagnostics; not calibrated RF EVM or payload decoding."""
from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'private_snapshots/analysis_lib'))
import numpy as np
from scipy.signal import find_peaks

D=ROOT/'private_snapshots/gnb_ring_20261119/ring243'
manifest=json.loads((D/'manifest.json').read_text());rows=[]
N=4096;CP=256;FS=122880000
def window_sum(x,n):
    a=np.r_[np.zeros(1,dtype=x.dtype),np.cumsum(x,dtype=x.dtype)]
    return a[n:]-a[:-n]

for record in manifest['records']:
    if not record['producer_did_not_reach_copied_region']:continue
    p=D/record['file'];b=p.read_bytes();assert hashlib.sha256(b).hexdigest()==record['sha256']
    a=np.frombuffer(b,dtype='<i2').reshape(-1,2).astype(np.float64);x=a[:,0]+1j*a[:,1]
    c=window_sum(x[:-N]*x[N:].conj(),CP)
    e0=window_sum(abs(x[:-N])**2,CP);e1=window_sum(abs(x[N:])**2,CP)
    metric=abs(c)/np.sqrt(np.maximum(e0*e1,1))
    peaks,_=find_peaks(metric,height=.65,distance=4000,prominence=.25)
    symbols=[]
    for peak in peaks:
        spectrum=np.fft.fft(x[peak+CP:peak+CP+N]);energy=abs(spectrum)**2
        low=float(np.mean(energy[2458:4078]));high=float(np.mean(energy[30:1638]));noise=float(np.mean(energy[1700:2300]))
        symbols.append({'local_cp_offset':int(peak),'hardware_cp_offset_mod_slot':int((record['hardware_sample_start']+peak)%61440),
                        'cp_coherence':float(metric[peak]),'cp_CFO_Hz':float(-np.angle(c[peak])*FS/(2*np.pi*N)),
                        'rms_component':float(np.sqrt(e0[peak]/(2*CP))),
                        'low_to_guard_db':float(10*np.log10(max(low,1)/max(noise,1))),
                        'high_to_guard_db':float(10*np.log10(max(high,1)/max(noise,1))),
                        'low_to_high_db':float(10*np.log10(max(low,1)/max(high,1)))})
    rows.append({'snapshot':record['index'],'read_us':record['read_elapsed_ns']/1000,'rms_component':float(np.sqrt(np.mean(a*a))),
                 'peak':float(np.max(abs(a))),'components_at_int16_rail':int(np.sum(abs(a)>=32760)),
                 'nonzero_fraction':float(np.mean(a!=0)),'cp_symbols':symbols,'source_sha256':record['sha256']})
out=Path(__file__).with_name('ring243-iq-analysis.json');out.write_text(json.dumps({'case':manifest['case'],'scope':__doc__,'snapshots':rows},indent=2)+'\n')
for r in rows:
    ul=[s for s in r['cp_symbols'] if s['low_to_high_db']>8]
    print(json.dumps({'snapshot':r['snapshot'],'peak':r['peak'],'rails':r['components_at_int16_rail'],'CP_count':len(r['cp_symbols']),
                      'lower_band_symbols':len(ul),'lower_band_CP_median':float(np.median([s['cp_coherence'] for s in ul])) if ul else None,
                      'lower_band_CFO_median':float(np.median([s['cp_CFO_Hz'] for s in ul])) if ul else None,
                      'first_offsets':[s['hardware_cp_offset_mod_slot'] for s in ul[:8]]}))
