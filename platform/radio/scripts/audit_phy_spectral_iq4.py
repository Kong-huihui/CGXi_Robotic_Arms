from pathlib import Path
import numpy as np,json
from scipy.signal import welch
import sys
root=Path(sys.argv[1])
peaks_by_channel={r['channel']:r['peaks'] for r in json.loads((root/'signal-analysis4.json').read_text())['records'] if r['nid2']==0}
Fs=122880000;N=4096
bins=(2458+1488+56+np.arange(127))%N
x=np.zeros(127,dtype=int);x[:7]=[0,1,1,0,1,1,1]
x0=np.zeros(127,dtype=int);x1=x0.copy();x0[0]=x1[0]=1
for i in range(120):
 x[i+7]=(x[i+4]+x[i])%2;x0[i+7]=(x0[i+4]+x0[i])%2;x1[i+7]=(x1[i+1]+x1[i])%2
pss=1-2*x;sss=(1-2*x0)*(1-2*x1)
result=[]
for ch in range(4):
 q=np.fromfile(root/f'rx-channel-{ch}.iq16',dtype='<i2')
 v=q[0::2].astype(float)+1j*q[1::2].astype(float)
 m={'channel':ch,'mean_i':float(v.real.mean()),'mean_q':float(v.imag.mean()),'rms_i':float(np.std(v.real)),
    'rms_q':float(np.std(v.imag)),'abs_iq_correlation':float(abs(np.mean((v-v.mean())**2))/np.mean(abs(v-v.mean())**2)),
    'max_abs_component':int(abs(q.astype(np.int32)).max()),'pss_symbols':[]}
 # Whole-capture PSD, no DC removal, units IQ^2/bin (Hann Welch).
 f,p=welch(v,fs=Fs,nperseg=8192,noverlap=0,return_onesided=False,detrend=False,scaling='spectrum')
 top=np.argsort(p)[-12:][::-1]
 m['top_spectral_bins']=[{'frequency_hz':float(f[k]),'power':float(p[k])} for k in top]
 for pos in [p['sample'] for p in peaks_by_channel[ch][:2]]:
  # Estimate CFO from CP; maximum multipath prefix excluded by using its last 192 samples.
  cp=v[pos-192:pos];tail=v[pos+N-192:pos+N]
  cfo=float(np.angle(np.vdot(cp,tail))*Fs/(2*np.pi*N))
  y=np.fft.fft(v[pos:pos+N]*np.exp(-2j*np.pi*cfo*np.arange(N)/Fs))/np.sqrt(N)
  z=np.fft.fft(v[pos+8768:pos+8768+N]*np.exp(-2j*np.pi*cfo*np.arange(N)/Fs))/np.sqrt(N)
  h=y[bins]*pss;g=z[bins]*sss
  # Local channel smoothing estimates noise without imposing flat fading.
  noise={}
  for w in [3,5,9]:
   hs=np.convolve(h,np.ones(w)/w,mode='valid')
   center=h[w//2:len(h)-w//2]
   err=np.mean(abs(center-hs)**2)/(1-1/w)
   sig=max(0,np.mean(abs(center)**2)-err)
   noise[str(w)]={'signal_power':float(sig),'residual_noise_power':float(err),'estimated_snr_db':float(10*np.log10((sig+1e-20)/(err+1e-20)))}
  rec={'sample':pos,'cp_cfo_hz':cfo,'cp_coherence':float(abs(np.vdot(cp,tail))**2/(np.vdot(cp,cp).real*np.vdot(tail,tail).real)),
       'pss_rms':float(np.sqrt(np.mean(abs(h)**2))),'sss_rms':float(np.sqrt(np.mean(abs(g)**2))),
       'pss_sss_coherence':float(abs(np.vdot(h,g))**2/(np.vdot(h,h).real*np.vdot(g,g).real)),
       'pss_sss_phase_delta':float(np.angle(np.vdot(h,g))), 'local_noise_estimates':noise,
       'pss_subcarrier_power':(abs(h)**2).tolist(),
       'sss_subcarrier_power':(abs(g)**2).tolist(),
       'h_real':h.real.tolist(),'h_imag':h.imag.tolist(),'g_real':g.real.tolist(),'g_imag':g.imag.tolist()}
  m['pss_symbols'].append(rec)
 result.append(m)
(root/'spectral-analysis4.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
