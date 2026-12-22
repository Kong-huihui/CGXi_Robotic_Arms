"""Offline PRACH matched filtering. No radio access, no modifications to raw IQ.

Matches an exact-source reference bank but does not certify over-air reception:
the gNB adapter capture lacks per-packet freshness evidence. Cyclic-shift/time
ambiguity and the fixed capture-window coverage are explicitly reported.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from scipy import signal, fft

FS=122880000
DEC=16
PERIOD=4096//DEC
HERE=Path(__file__).resolve().parent

def load_iq(path):
    path=Path(path)
    if path.stat().st_size%4:raise ValueError('Incomplete complex int16 IQ sample')
    x=np.fromfile(path,dtype='<i2').reshape(-1,2)
    return (x[:,0].astype(np.float32)+1j*x[:,1].astype(np.float32)).astype(np.complex64)

def quality(x):
    if not len(x):return {'accepted':False,'reason':'empty'}
    mean=np.mean(x,dtype=np.complex128)
    ac=np.mean(np.abs(x-mean)**2,dtype=np.float64)
    total=np.mean(np.abs(x)**2,dtype=np.float64)
    return {'accepted':bool(np.isfinite(ac) and ac>1e-8),'reason':None if ac>1e-8 else 'zero_AC_or_constant_DC',
            'complex_samples':len(x),'mean_i':float(mean.real),'mean_q':float(mean.imag),'ac_power':float(ac),'total_power':float(total),'peak_component':float(max(np.max(np.abs(x.real)),np.max(np.abs(x.imag))))}

def downmix(x,center_hz):
    x=x.astype(np.complex64,copy=True)
    x-=np.mean(x,dtype=np.complex128)
    for start in range(0,len(x),262144):
        end=min(len(x),start+262144)
        rotation=np.exp(-2j*np.pi*(center_hz/FS)*np.arange(start,end,dtype=np.float64)).astype(np.complex64)
        x[start:end]*=rotation
    return signal.resample_poly(x,1,DEC,window=('kaiser',8.6)).astype(np.complex64)

def read_bank(directory,center_hz):
    directory=Path(directory)
    metadata=json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    bank=[]
    for m in metadata:
        path=directory/('preamble-%02d.iq16'%m['preamble'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=m['sha256']:raise ValueError('Template hash changed')
        x=load_iq(path)
        if not quality(x)['accepted']:continue
        y=downmix(x,center_hz)
        start=(m['cp_samples']+m['dftlen'])//DEC
        t=y[start:start+PERIOD].copy();t-=np.mean(t)
        e=float(np.vdot(t,t).real)
        if e<=1e-8:continue
        bank.append((m['preamble'],t,e))
    if not bank:raise ValueError('All templates rejected: zero AC energy')
    return bank

def broad_spectrum(x):
    n=16384;blocks=[]
    for start in np.linspace(0,max(0,len(x)-n),min(64,max(1,len(x)//n)),dtype=int):
        block=x[start:start+n]
        if len(block)==n:
            block=block-np.mean(block);blocks.append(np.abs(fft.fft(block*np.hanning(n)))**2)
    if not blocks:return {}
    p=np.mean(blocks,axis=0);freq=fft.fftfreq(n,1/FS)
    indexes=np.argsort(p)[-12:][::-1]
    return {'fft_size':n,'averaged_blocks':len(blocks),'strongest_bins':[{'relative_hz':float(freq[i]),'power_relative_db':float(10*np.log10(max(p[i],1e-30)/max(np.median(p),1e-30)))} for i in indexes]}

def correlate_bank(x,bank,relative_start=None,min_coherence=.08):
    """Four repetition noncoherent match, with phase-derived residual CFO."""
    n=len(x);p=PERIOD;valid=n-p+1;scorelen=valid-3*p
    if scorelen<=0:return []
    cumulative=np.r_[0,np.cumsum(np.abs(x)**2,dtype=np.float64)]
    power=cumulative[p:]-cumulative[:-p]
    four_power=sum(power[j*p:j*p+scorelen] for j in range(4))
    nfft=fft.next_fast_len(n+p-1)
    rxF=fft.fft(x,nfft)
    candidates=[]
    for pre,t,te in bank:
        c=fft.ifft(rxF*fft.fft(np.conj(t[::-1]),nfft))[p-1:p-1+valid]
        numerator=sum(np.abs(c[j*p:j*p+scorelen])**2 for j in range(4))
        score=np.divide(numerator,te*four_power,out=np.zeros(scorelen,dtype=np.float64),where=four_power>1e-8)
        # Exclude lowpass edge transients; do not normalize a zero-energy segment.
        score[:32]=0;score[-32:]=0
        background=score[32:-32:8]
        med=float(np.median(background));q999=float(np.quantile(background,.999))
        peaks,_=signal.find_peaks(score,distance=p)
        chosen=sorted(peaks,key=lambda j:float(score[j]),reverse=True)[:4]
        for pos in chosen:
            cv=np.array([c[pos+j*p] for j in range(4)],dtype=np.complex128)
            adjacent=np.conj(cv[:-1])*cv[1:]
            phase=float(np.angle(np.sum(adjacent)))
            consistency=float(abs(np.sum(adjacent))/max(np.sum(np.abs(adjacent)),1e-30))
            cfo=phase/(2*np.pi)*(FS/DEC)/p
            peak=float(score[pos]);ratio=peak/max(med,1e-30)
            energy4=np.array([power[pos+j*p] for j in range(4)])
            energy_balance=float(np.min(energy4)/max(np.max(energy4),1e-30))
            correlation_power=np.abs(cv)**2
            correlation_balance=float(np.min(correlation_power)/max(np.max(correlation_power),1e-30))
            accepted=peak>=min_coherence and ratio>=10 and consistency>=.6 and energy_balance>=.2 and correlation_balance>=.15
            raw_useful=int(pos*DEC)
            item={'preamble':int(pre),'useful_start_candidate_offset_samples':raw_useful,'useful_start_candidate_offset_ms':raw_useful/FS*1000,
                  'four_period_coherence':peak,'background_median':med,'background_q999':q999,'peak_to_median_db':10*math.log10(max(ratio,1e-30)) if med>1e-12 else None,
                  'background_noise_reference_nonzero':med>1e-12,
                  'repeat_phase_consistency':consistency,'repeat_energy_balance':energy_balance,'repeat_correlation_balance':correlation_balance,
                  'residual_cfo_hz_modulo_30000':cfo,'candidate_passes_heuristic_gates':accepted,
                  'gate_thresholds':{'minimum_coherence':min_coherence,'minimum_peak_to_median_db':10,'minimum_repeat_phase_consistency':.6,'minimum_repeat_energy_balance':.2,'minimum_repeat_correlation_balance':.15}}
            if relative_start is not None:
                absolute=int(relative_start+raw_useful)
                # Useful start = leading CP start +1216 (symbol0) or1152(symbol4).
                phase_slot=absolute%61440
                item['relative_timestamp_useful_candidate']=absolute
                item['frame_mod1024']=absolute//1228800%1024
                item['slot']=absolute%1228800//61440
                item['sample_in_slot']=phase_slot
                item['delay_from_symbol0_useful_samples']=phase_slot-1216
                item['delay_from_symbol4_useful_samples']=phase_slot-(4*(4096+288)+64+1152)
            candidates.append(item)
    return sorted(candidates,key=lambda r:r['four_period_coherence'],reverse=True)[:40]

def validate_gnb(meta,n):
    if meta.get('schema')!=1 or meta.get('status')!='complete':raise ValueError('Capture metadata incomplete/error')
    if meta.get('sample_rate')!=FS or meta.get('format')!='int16_le_iq_ch0':raise ValueError('Unsupported rate/format')
    rows=meta.get('records',[])
    if len(rows)!=meta['records_expected']:raise ValueError('Record count mismatch')
    total=0
    for i,row in enumerate(rows):
        if row['output_sample_offset']!=total:raise ValueError('Output offsets discontinuous')
        if row['raw_timestamp']-row['relative_timestamp']!=meta['origin']:raise ValueError('Epoch mismatch')
        if i:
            prior=rows[i-1]
            if row['raw_timestamp']!=prior['raw_timestamp']+prior['nsamps']:raise ValueError('Read timestamps discontinuous')
            if row['monotonic_ns']<=prior['monotonic_ns']:raise ValueError('Nonmonotonic capture read times')
        total+=row['nsamps']
    if total!=n or meta['data_bytes']!=n*4:raise ValueError('IQ length mismatch')
    return {'read_timestamp_continuity':True,'raw_packet_freshness_proven':False,'record_count':len(rows),'raw_start':rows[0]['raw_timestamp'],'relative_start':rows[0]['relative_timestamp']}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('iq');ap.add_argument('--metadata');ap.add_argument('--bank',default=str(HERE/'private/templates/amp2048'));ap.add_argument('--prbs',type=int,choices=[217,273],default=273);ap.add_argument('--frequency-offset-hz',type=float,default=0);ap.add_argument('--conjugate-rx',action='store_true');ap.add_argument('--output',required=True);a=ap.parse_args()
    raw=load_iq(a.iq);q=quality(raw)
    result={'input_sha256':hashlib.sha256(Path(a.iq).read_bytes()).hexdigest(),'quality':q,'status':'rejected' if not q['accepted'] else 'analyzed',
            'limitations':['Matched-filter heuristics are not a calibrated false-alarm probability or gNB decoder acceptance.','Cyclic-shift/time ambiguity requires matching expected RO symbol/time and captured actual preamble; multiple bank hits may be the same burst.','Current gNB adapter captures verify continuous read timestamps, not per-packet freshness.','A negative match outside the actual UE captured-PRACH interval is inconclusive until template coverage and RF configuration are independently verified.']}
    if q['accepted']:
        if a.conjugate_rx:raw=np.conj(raw)
        validity=validate_gnb(json.loads(Path(a.metadata).read_text(encoding='utf-8')),len(raw)) if a.metadata else {'read_timestamp_continuity':'not_supplied','raw_packet_freshness_proven':False}
        result['capture_integrity']=validity;result['broad_spectrum']=broad_spectrum(raw)
        first_bin=4096-a.prbs*6+2
        center=(first_bin+69-4096)*30000+a.frequency_offset_hz
        bank=read_bank(a.bank,(first_bin+69-4096)*30000)
        x=downmix(raw,center)
        result['band']={'first_fft_bin':first_bin,'last_fft_bin':first_bin+138,'center_relative_hz':center,'decimated_rate':FS/DEC,'prach_occupied_hz':139*30000,'conjugate_rx':a.conjugate_rx,'filtered_ac_power':float(np.mean(np.abs(x)**2))}
        result['candidates']=correlate_bank(x,bank,validity.get('relative_start'))
        result['heuristic_pass_count']=sum(x['candidate_passes_heuristic_gates'] for x in result['candidates'])
    Path(a.output).write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'status':result['status'],'heuristic_pass_count':result.get('heuristic_pass_count'),'best':result.get('candidates',[None])[0] if result.get('candidates') else None}))

if __name__=='__main__':main()
