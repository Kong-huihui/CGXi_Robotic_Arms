"""Local PSS/SSS frequency-offset scan of fresh IQ. No cell acceptance claim."""
from pathlib import Path
import sys,argparse,json,hashlib
import numpy as np
from scipy.fft import fft,ifft,next_fast_len
from scipy.signal import find_peaks
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from analyze_iq_capture import pss,sss,N,SSS_OFFSET,SAMPLE_RATE
p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--offsets',default='0,-48,48,-96,96');p.add_argument('--output',required=True);p.add_argument('--channels',default='0,1');a=p.parse_args();root=Path(a.directory)
mask=np.fromfile(root/'packet-validity.u8',dtype=np.uint8);assert len(mask)==5120 and np.all(mask==1),'This compact scan requires all packets fresh'
results=[];offsets=list(map(int,a.offsets.split(',')));channels=list(map(int,a.channels.split(',')))
for ch in channels:
 raw=np.fromfile(root/f'rx-channel-{ch}.iq16',dtype='<i2');v=(raw[::2].astype(np.float32)+1j*raw[1::2]).astype(np.complex64);v-=v.mean();ac=float(np.mean(abs(v)**2))
 if ac<=1e-12:results.append({'channel':ch,'status':'rejected_zero_ac'});continue
 length=next_fast_len(len(v)+N-1);V=fft(v,length);validlen=len(v)-SSS_OFFSET-N+1
 for delta in offsets:
  bins=(3946+delta+56+np.arange(127))%N;active=bins!=0
  for nid2 in range(3):
   seq=pss(nid2);freq=np.zeros(N,np.complex64);freq[bins[active]]=seq[active];ref=(ifft(freq)*np.sqrt(N)).astype(np.complex64)
   corr=ifft(V*fft(ref[::-1].conj(),length));power=abs(corr[N-1:N-1+validlen])**2
   found,_=find_peaks(power,distance=100000);found=sorted(found,key=lambda k:float(power[k]),reverse=True)[:3];peaks=[]
   for pos in found:
    pos=int(pos);y=fft(v[pos:pos+N])/np.sqrt(N);z=fft(v[pos+SSS_OFFSET:pos+SSS_OFFSET+N])/np.sqrt(N)
    h=y[bins[active]]*seq[active];z=z[bins[active]];ep=float(np.vdot(h,h).real);ez=float(np.vdot(z,z).real)
    coherence=float(abs(np.sum(h))**2/(len(h)*ep+1e-30));matches=[float(abs(np.vdot(h,z*sss(k,nid2)[active]))**2/(ep*ez+1e-30)) for k in range(336)];best=int(np.argmax(matches))
    peaks.append({'sample':pos,'time_ms':pos*1000/SAMPLE_RATE,'power':float(power[pos]),'pss_coherence':coherence,'sss_best_pci':3*best+nid2,'sss_coherence':matches[best]})
   results.append({'channel':ch,'offset_subcarriers':delta,'offset_hz':delta*30000,'ssb_first_bin':(3946+delta)%N,'nid2':nid2,'peaks':peaks})
 out={'scope':'Frequency-scanned offline candidates only; all5120hostpackets fresh','source':str(root),'offsets_subcarriers':offsets,'results':results,'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
 Path(a.output).write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'channel':ch,'candidates':[r for r in results if r.get('channel')==ch and r.get('peaks') and r['peaks'][0]['pss_coherence']>.3]},indent=2),flush=True)
