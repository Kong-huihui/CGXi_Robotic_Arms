"""Compact followup for validated fresh captures: candidate-only CFO/SNR estimates."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from analyze_iq_capture import pss,sss,N,SSS_OFFSET,SAMPLE_RATE,BINS,ACTIVE
HERE=Path(__file__).resolve().parent
root=Path(sys.argv[1]);base=json.loads(Path(sys.argv[2]).read_text());outpath=Path(sys.argv[3])
meta=json.loads((root/'capture.json').read_text());mask=np.fromfile(root/'packet-validity.u8',dtype=np.uint8);assert len(mask)==5120 and np.all(mask==1)
bins=BINS[ACTIVE];pseq=pss(0)[ACTIVE];sseq=sss(0,0)[ACTIVE]
guard=(3946+np.r_[np.arange(56),np.arange(183,240)])%N;guard=guard[guard!=0]
def coh(a,b):return float(abs(np.vdot(a,b))**2/(np.vdot(a,a).real*np.vdot(b,b).real+1e-30))
def db(x):return float(10*np.log10(x)) if x>0 else None
out={'case':root.parent.name,'scope':'Only two 20ms-separated SSB candidates; no PBCH CRC or attach proof','channels':[],'assumptions':['CFO from OFDM CP is ambiguous modulo30kHz; four adjacent SSB OFDM symbols use288sample CP and the matched PSS start approximates useful-symbol start. Multipath and noise create uncertainty.','PSS-to-SSS phase CFO subtracts known NR transmit symbol phase rotation -2*pi*f0*8768/Fs, then assumes a stable channel; it is ambiguous modulo14014.5985Hz. Cached nr_modulation.c perform_symbol_rotation lines575-613 and ofdm_mod.c apply_nr_rotation establish the rotation sign.','Guard SNR assumes no other signal within the unused PSS-symbol subcarriers of the240-subcarrier SSB. Channel-smoothing residual is not a calibrated EVM or decoder SNR.','No digital receive shift was applied to the capture. DC bin is excluded.']}
for ch in range(2):
 raw=np.fromfile(root/f'rx-channel-{ch}.iq16',dtype='<i2');v=raw[::2].astype(np.float64)+1j*raw[1::2];v-=v.mean()
 peaks=next(r['peaks'] for r in base['records'] if r['channel']==ch and r['nid2']==0)[:2]
 channel={'channel':ch,'max_abs_component':int(np.abs(raw.astype(np.int32)).max()),'near_int16_rail_components':int(np.sum(np.abs(raw.astype(np.int32))>=32760)),'symbols':[]}
 for peak in peaks:
  pos=peak['sample'];record={'sample':pos,'sss_best_pci':peak['sss_best_pci'],'pss_coherence':peak['pss_flat_channel_coherence'],'sss_coherence':peak['sss_equalized_coherence']}
  cps=[]
  for cp_len in (96,192,256):
   cs=[];aall=[];ball=[]
   for symbol in range(4):
    start=pos+symbol*(N+288);a=v[start-cp_len:start];b=v[start+N-cp_len:start+N]
    c=np.vdot(a,b);cs.append({'symbol':symbol,'cfo_hz':float(np.angle(c)*SAMPLE_RATE/(2*np.pi*N)),'coherence':coh(a,b)})
    aall.extend(a);ball.extend(b)
   c=np.vdot(aall,ball);cps.append({'cp_tail_samples':cp_len,'aggregate_cfo_hz':float(np.angle(c)*SAMPLE_RATE/(2*np.pi*N)),'aggregate_coherence':coh(np.asarray(aall),np.asarray(ball)),'per_symbol':cs})
  record['cp_estimates']=cps
  y0=np.fft.fft(v[pos:pos+N])/np.sqrt(N);z0=np.fft.fft(v[pos+SSS_OFFSET:pos+SSS_OFFSET+N])/np.sqrt(N)
  phase=float(np.angle(np.vdot(y0[bins]*pseq,z0[bins]*sseq)))
  nr_rotation=float(np.angle(np.exp(-2j*np.pi*((meta['nominal_hz']*SSS_OFFSET)%SAMPLE_RATE)/SAMPLE_RATE)))
  cfo=float(np.angle(np.exp(1j*(phase-nr_rotation)))*SAMPLE_RATE/(2*np.pi*SSS_OFFSET))
  record['raw_pss_sss_phase_radians']=phase;record['known_nr_symbol_rotation_delta_radians']=nr_rotation
  record['pss_sss_phase_cfo_hz']=cfo
  record['phase_cfo_is_weak_on_ch1']=ch==1
  y=np.fft.fft(v[pos:pos+N]*np.exp(-2j*np.pi*cfo*np.arange(N)/SAMPLE_RATE))/np.sqrt(N)
  h=y[bins]*pseq;pp=float(np.mean(abs(h)**2));npow=float(np.mean(abs(y[guard])**2))
  record['phase_corrected_pss_rms']=float(np.sqrt(pp));record['pss_guard_rms']=float(np.sqrt(npow));record['guard_based_snr_db']=db(max(0,pp-npow)/npow)
  residual=[]
  # Treat each side of excluded DC separately, preserving adjacent bins.
  left=h[BINS[ACTIVE]<N/2];right=h[BINS[ACTIVE]>N/2]
  for w in (3,5,9):
   err=[];powers=[]
   for block in (left,right):
    smooth=np.convolve(block,np.ones(w)/w,mode='valid');center=block[w//2:len(block)-w//2]
    err.extend(abs(center-smooth)**2/(1-1/w));powers.extend(abs(center)**2)
   noise=float(np.mean(err));power=float(np.mean(powers));residual.append({'smoothing_bins':w,'estimated_snr_db':db(max(0,power-noise)/noise),'residual_power':noise})
  record['local_channel_smoothing_snr']=residual;channel['symbols'].append(record)
 channel['pss_spacing_samples']=channel['symbols'][1]['sample']-channel['symbols'][0]['sample'];channel['pss_spacing_ms']=channel['pss_spacing_samples']*1000/SAMPLE_RATE
 out['channels'].append(channel)
prov=json.loads((HERE/(root.parent.name+'-independent.json')).read_text());out['raw_provenance']={k:prov[k] for k in ('all_mask_fresh','all_packet_to_ring_equal','all_q_targets_match','all_selected_payloads_constant')}
out['source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();outpath.write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'case':out['case'],'channels':[{'channel':c['channel'],'spacing_ms':c['pss_spacing_ms'],'max_component':c['max_abs_component'],'peaks':[{'sample':r['sample'],'pci':r['sss_best_pci'],'phase_cfo':r['pss_sss_phase_cfo_hz'],'cp192':r['cp_estimates'][1]['aggregate_cfo_hz'],'guard_snr':r['guard_based_snr_db'],'smoothing':r['local_channel_smoothing_snr']} for r in c['symbols']]} for c in out['channels']]},indent=2))
