"""Offline repeated PSS timing and blind SSS identity comparison on intact 40 ms captures."""
import argparse
import json
import sys
from pathlib import Path
import numpy as np
from scipy.ndimage import maximum_filter1d
from scipy.signal import fftconvolve

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from analyze_iq_capture import N, BINS, ACTIVE, SAMPLE_RATE, SSS_OFFSET, pss, sss

def measure(case, channel=0):
    folder=ROOT/'private_snapshots/iq_current'/case/'ue'
    meta=json.loads((folder/'capture.json').read_bytes())
    assert meta['sample_rate']==SAMPLE_RATE and meta['categories']['fresh']==5120
    assert np.all(np.fromfile(folder/'packet-validity.u8',dtype='u1')==1)
    raw=np.fromfile(folder/f'rx-channel-{channel}.iq16',dtype='<i2')
    assert raw.size == 2 * meta['samples_per_channel']
    v=raw[::2].astype(np.float32)+1j*raw[1::2].astype(np.float32)
    v-=v.mean(dtype=np.complex128)
    rms=float(np.sqrt(np.mean(np.abs(v)**2,dtype=np.float64)))
    result={'case':case,'channel':channel,'complex_rms_adc_units':rms,'fresh_packets':5120}
    if not rms:
        return dict(result,constant_input=True)
    bins=BINS[ACTIVE]
    period=20*SAMPLE_RATE//1000
    size=min(period,len(v)-period-SSS_OFFSET-N)
    tol=12
    # Select timing independently for each primary sequence, before computing
    # any secondary-sequence identities. Include every PCI in the comparison.
    all_scores={w:np.zeros((2,1008)) for w in (1,15)}
    for n2 in range(3):
        seq=pss(n2)[ACTIVE]
        bank=np.array([sss(n,n2)[ACTIVE] for n in range(336)])
        ref=np.zeros(N,np.complex64)
        ref[bins]=seq
        corr=np.abs(fftconvolve(v,np.fft.ifft(ref).astype(np.complex64)[::-1].conj(),mode='valid'))**2
        first=corr[:size]
        second=corr[period:period+size]
        k=int(np.argmax(first*maximum_filter1d(second,2*tol+1,mode='nearest')))
        lo=max(0,k-tol)
        j=lo+int(np.argmax(second[lo:min(size,k+tol+1)]))
        for idx,i in enumerate([k,j+period]):
            h=np.fft.fft(v[i:i+N])[bins]*seq
            z=np.fft.fft(v[i+SSS_OFFSET:i+SSS_OFFSET+N])[bins]
            for w,score in all_scores.items():
                sm=h if w==1 else np.convolve(h,np.ones(w)/w,'same')
                score[idx,n2::3]=np.abs(bank@(z*sm.conj()))**2/(np.vdot(z,z).real*np.vdot(sm,sm).real)
        if n2==0:result['nid2_zero_pair_ms']=[k*1000/SAMPLE_RATE,(j+period)*1000/SAMPLE_RATE]
    for w,scores in all_scores.items():
        joint=scores.mean(axis=0)
        result[f'width_{w}']=dict(pci_by_period=[int(x.argmax()) for x in scores],
                                   joint_pci=int(joint.argmax()),pci0_rank=1+int(np.count_nonzero(joint>joint[0])),
                                   pci0_score=float(joint[0]),top_joint_score=float(joint.max()))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases',nargs='+')
    parser.add_argument('--channel',type=int,choices=(0,1),default=0)
    args=parser.parse_args()
    output={'method':'Candidate timing for each of three primary sequences chosen by a pair 20 ms apart with up to 12 samples relative drift. All 1008 identities ranked on the two secondary symbols, either binwise or using a 15-bin smoothed PSS channel estimate. Width chosen during exploratory analysis. No PBCH decode or RF power calibration.','cases':[measure(c,args.channel) for c in args.cases]}
    print(json.dumps(output,indent=2))
