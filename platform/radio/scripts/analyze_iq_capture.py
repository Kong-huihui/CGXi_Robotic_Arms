"""DC-aware offline PSS/SSS candidates, not a validated cell/conformance detector.

Both audited fixed frequency plans place SSB first subcarrier at FFT bin3946.
Packet masks exclude entire PSS-to-SSS windows; constant IQ is rejected first.
"""
from pathlib import Path
import argparse,hashlib,json
import numpy as np
from scipy.signal import fftconvolve,find_peaks
N=4096
SSS_OFFSET=8768
SAMPLE_RATE=122880000
BINS=(3946+56+np.arange(127))%N
ACTIVE=BINS!=0  # DC alone is not synchronization evidence.
x=np.zeros(127,dtype=int);x[:7]=[0,1,1,0,1,1,1]
x0=np.zeros(127,dtype=int);x1=x0.copy();x0[0]=x1[0]=1
for i in range(120):
    x[i+7]=(x[i+4]+x[i])%2
    x0[i+7]=(x0[i+4]+x0[i])%2
    x1[i+7]=(x1[i+1]+x1[i])%2

def pss(nid2):return 1-2*x[(np.arange(127)+43*nid2)%127]
def sss(nid1,nid2):
    m0=15*(nid1//112)+5*nid2;m1=nid1%112
    return (1-2*x0[(np.arange(127)+m0)%127])*(1-2*x1[(np.arange(127)+m1)%127])

def analyze_samples(samples,valid_samples=None,peak_distance=100000):
    v=np.asarray(samples,dtype=np.complex64)
    good=np.ones(len(v),bool) if valid_samples is None else np.asarray(valid_samples,dtype=bool)
    if len(good)!=len(v):raise ValueError('Validity/sample length mismatch')
    selected=v[good];mean=complex(np.mean(selected,dtype=np.complex128)) if len(selected) else 0j
    ac=float(np.mean(np.abs(selected.astype(np.complex128)-mean)**2)) if len(selected) else 0.
    stats={'valid_samples':int(np.sum(good)),'total_samples':len(v),'mean_i':mean.real,'mean_q':mean.imag,
           'ac_power_complex':ac,'ac_rms_complex':float(np.sqrt(max(0,ac))),'dc_power_complex':float(abs(mean)**2),'dc_fft_bin_excluded':True}
    def rejected(reason):
        return {'status':'rejected','reject_reason':reason,'statistics':stats,
                'records':[{'nid2':n,'status':'rejected','reject_reason':reason,'peaks':[]} for n in range(3)]}
    if not len(selected):return rejected('no_valid_samples')
    if not np.isfinite(ac):return rejected('nonfinite_input')
    if ac<=1e-12:return rejected('zero_ac_energy_constant_iq')
    span=SSS_OFFSET+N
    if len(v)<span:return rejected('insufficient_contiguous_samples')
    v=(v-mean).astype(np.complex64);v[~good]=0
    # Zeros make the convolution finite; windows touching them are excluded,
    # never interpreted as measured zero IQ.
    bad=np.r_[0,np.cumsum(~good,dtype=np.int32)]
    window_good=(bad[span:]-bad[:-span])==0
    if not np.any(window_good):return rejected('no_valid_pss_sss_window')
    records=[]
    for nid2 in range(3):
        seq=pss(nid2);f=np.zeros(N,dtype=np.complex64);f[BINS[ACTIVE]]=seq[ACTIVE]
        ref=(np.fft.ifft(f)*np.sqrt(N)).astype(np.complex64)
        corr=np.abs(fftconvolve(v,ref[::-1].conj(),mode='valid'))**2
        corr[len(window_good):]=-np.inf;corr[:len(window_good)][~window_good]=-np.inf
        peaks,_=find_peaks(corr,distance=peak_distance)
        peaks=sorted((k for k in peaks if np.isfinite(corr[k]) and corr[k]>0),key=lambda k:float(corr[k]),reverse=True)[:6]
        rows=[]
        for pos in peaks:
            pos=int(pos);y=np.fft.fft(v[pos:pos+N])/np.sqrt(N);h=y[BINS[ACTIVE]]*seq[ACTIVE]
            z=np.fft.fft(v[pos+SSS_OFFSET:pos+SSS_OFFSET+N])/np.sqrt(N);z=z[BINS[ACTIVE]]
            hp=np.abs(h)**2;zp=np.abs(z)**2;ep=float(np.sum(hp));ez=float(np.sum(zp))
            support=float(ep**2/(np.sum(hp**2)+1e-30))
            row={'sample':pos,'time_ms':pos*1000/SAMPLE_RATE,'pss_correlation_power':float(corr[pos]),
                 'pss_subcarrier_rms':float(np.sqrt(np.mean(hp))),
                 'pss_flat_channel_coherence':float(abs(np.mean(h))**2/(np.mean(hp)+1e-30)),
                 'pss_effective_occupied_bins':support,'sss_subcarrier_rms':float(np.sqrt(np.mean(zp)))}
            if ep<=1e-12 or ez<=1e-12 or support<8:
                row.update(status='rejected',reject_reason='insufficient_ac_multibin_support',sss_best_pci=None,sss_equalized_coherence=None)
            else:
                matches=[float(abs(np.sum(z*np.conj(h)*sss(n,nid2)[ACTIVE]))**2/(ez*ep)) for n in range(336)]
                nid1=int(np.argmax(matches));row.update(status='unvalidated_candidate',sss_best_pci=3*nid1+nid2,sss_equalized_coherence=matches[nid1])
            rows.append(row)
        records.append({'nid2':nid2,'status':'diagnostic_candidates_only','peaks':rows})
    return {'status':'analyzable','statistics':stats,'records':records}

def analyze_directory(root):
    root=Path(root);valid=None;provenance='Legacy capture: no per-packet host-ring validity mask provided'
    if (root/'packet-validity.u8').exists():
        meta=json.loads((root/'capture.json').read_text());mask=np.fromfile(root/'packet-validity.u8',dtype=np.uint8)
        if not len(mask) or not np.all((mask==0)|(mask==1)):raise ValueError('Invalid packet validity mask')
        if int(np.sum(mask))!=meta['categories']['fresh']:raise ValueError('Mask/fresh disagreement')
        if len(mask)*meta['packet_samples']!=meta['samples_per_channel']:raise ValueError('Packet/sample count disagreement')
        if meta['sample_rate']!=SAMPLE_RATE:raise ValueError('Unsupported sampling rate')
        valid=np.repeat(mask.astype(bool),meta['packet_samples']);provenance='Entire PSS-to-SSS window must contain only valid packets'
    records=[];channels=[]
    for channel in range(2):
        path=root/f'rx-channel-{channel}.iq16';raw=np.fromfile(path,dtype='<i2')
        if len(raw)%2:raise ValueError('Truncated complex IQ record')
        v=(raw[0::2].astype(np.float32)+1j*raw[1::2]).astype(np.complex64)
        analysis=analyze_samples(v,valid);sha=hashlib.sha256(path.read_bytes()).hexdigest()
        channels.append({'channel':channel,'iq_sha256':sha,**{k:value for k,value in analysis.items() if k!='records'}})
        records += [{'channel':channel,'iq_sha256':sha,**r} for r in analysis['records']]
    return {'schema':2,'capture_directory':str(root),'status':'rejected' if all(c['status']=='rejected' for c in channels) else 'diagnostic_only',
            'note':'Offline synchronization candidates only; neither RF calibration nor confirmed cell detection. Constant/DC-only input is rejected.',
            'validity_scope':provenance,'fft_size':N,'ssb_first_bin':3946,'excluded_dc_bin':0,'channels':channels,'records':records,
            'analyzer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory');parser.add_argument('--output',default='signal-analysis.json')
    args=parser.parse_args();result=analyze_directory(args.directory)
    (Path(args.directory)/args.output).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result,indent=2))
