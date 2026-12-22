"""Offline PSS/SSS comparison; definitions follow the inspected OAI nr_pss/nr_sss sources."""
from pathlib import Path
import hashlib,json,sys
import numpy as np
from scipy.signal import fftconvolve,find_peaks
root=Path(sys.argv[1])
N=4096
bins=(2458+1488+56+np.arange(127))%N
x=np.zeros(127,dtype=int);x[:7]=[0,1,1,0,1,1,1]
x0=np.zeros(127,dtype=int);x1=x0.copy();x0[0]=x1[0]=1
for i in range(120):
 x[i+7]=(x[i+4]+x[i])%2
 x0[i+7]=(x0[i+4]+x0[i])%2
 x1[i+7]=(x1[i+1]+x1[i])%2
records=[]
for channel in range(4):
 p=root/f'rx-channel-{channel}.iq16'
 raw=np.fromfile(p,dtype='<i2');v=(raw[0::2].astype(np.float32)+1j*raw[1::2]).astype(np.complex64)
 for nid2 in range(3):
  seq=1-2*x[(np.arange(127)+43*nid2)%127]
  f=np.zeros(N,dtype=np.complex64);f[bins]=seq
  ref=(np.fft.ifft(f)*np.sqrt(N)).astype(np.complex64)
  corr=np.abs(fftconvolve(v,ref[::-1].conj(),mode='valid'))**2
  peaks,_=find_peaks(corr,distance=100000)
  peaks=sorted(peaks,key=lambda k:float(corr[k]),reverse=True)[:6]
  rows=[]
  for pos in peaks:
   pos=int(pos)
   if pos+8768+N>len(v):continue
   y=np.fft.fft(v[pos:pos+N])/np.sqrt(N)
   h=y[bins]*seq
   z=np.fft.fft(v[pos+8768:pos+8768+N])/np.sqrt(N)
   matches=[]
   for nid1 in range(336):
    m0=15*(nid1//112)+5*nid2;m1=nid1%112
    sss=(1-2*x0[(np.arange(127)+m0)%127])*(1-2*x1[(np.arange(127)+m1)%127])
    metric=float(abs(np.sum(z[bins]*np.conj(h)*sss))**2/(np.sum(abs(z[bins])**2)*np.sum(abs(h)**2)+1e-30))
    matches.append(metric)
   nid1=int(np.argmax(matches))
   rows.append({'sample':pos,'time_ms':pos/122880,'pss_correlation_power':float(corr[pos]),
       'pss_subcarrier_rms':float(np.sqrt(np.mean(abs(h)**2))),
       'pss_flat_channel_coherence':float(abs(np.mean(h))**2/(np.mean(abs(h)**2)+1e-30)),
       'sss_subcarrier_rms':float(np.sqrt(np.mean(abs(z[bins])**2))),
       'sss_best_pci':3*nid1+nid2,'sss_equalized_coherence':matches[nid1]})
  records.append({'channel':channel,'nid2':nid2,'iq_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'peaks':rows})
result={'capture_directory':str(root),'note':'Offline broadcast waveform diagnostics; not throughput or proof of RF calibration','records':records}
(root/'signal-analysis4.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
