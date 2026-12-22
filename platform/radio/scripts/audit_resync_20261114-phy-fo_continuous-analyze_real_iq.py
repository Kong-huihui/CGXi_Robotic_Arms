"""Numerical oscillator error, NOT air-interface EVM or actual CRC decoding."""
from pathlib import Path
import hashlib,json,re
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
read=lambda p:np.fromfile(p,dtype='<i2').reshape(-1,2).astype(float)@np.array([1,1j])
runs=json.loads((HERE/'real-iq-execution.json').read_text())['results'];rows=[]
for run in runs:
 x=read(HERE/'private/iq'/(run['input']+'.iq16'));n=len(x);idx=np.arange(n)
 inc=-run['fo_hz']/122880000.0;phase=run['sample_offset']*inc;phase-=int(phase)
 reference=x*np.exp(2j*np.pi*(phase+idx*inc));power=np.vdot(reference,reference).real
 row={k:run[k] for k in ['input','fo_hz','sample_offset']};row['complex_samples']=n;row['metrics']={}
 for kind in ['old','new']:
  y=read(HERE/'private/iq'/(run['prefix']+'.'+kind+'.iq16'))
  gain=np.vdot(reference,y)/power
  z=y/gain if abs(gain)>0 else y
  v={'rms_error_percent_vs_continuous_double':float(100*np.sqrt(np.vdot(y-reference,y-reference).real/power)),
     'rms_error_percent_after_one_global_complex_gain_fit':float(100*np.sqrt(np.vdot(z-reference,z-reference).real/power)),
     'output_input_power_ratio':float(np.vdot(y,y).real/power),
     'peak_component':float(max(abs(y.real).max(),abs(y.imag).max()))}
  if run['input'].startswith('tone'):
   p=np.unwrap(np.angle(y));slope,intercept=np.polyfit(idx,p,1)
   v['oscillator_fitted_hz']=float(slope/(2*np.pi)*122880000)
   v['fitted_correction_error_hz']=float(slope/(2*np.pi)*122880000+run['fo_hz'])
  row['metrics'][kind]=v
 rows.append(row)
cfos={}
for case in ['long170','amp197']:
 log=ROOT/'private_snapshots/recent'/case/'ue/radio.log';txt=log.read_text(encoding='utf-8',errors='replace')
 values=[int(x) for x in re.findall(r'Got synch:[^\n]*carrier off (-?\d+) Hz',txt)]
 cfos[case]={'source_sha256':hashlib.sha256(log.read_bytes()).hexdigest(),'initial_estimates_hz':values,'count':len(values),
             'min':min(values),'max':max(values),'median':float(np.median(values)),'last':values[-1],
             'all_in_legacy_zero_chunk_increment':all(abs(f)<937.5 for f in values),'PI_runtime_fo_recorded':False}
out={'schema':1,'sampling_rate':122880000,'legacy_chunk_frequency_step_hz':1875,'legacy_identity_increment_abs_fo_strictly_below_hz':937.5,
 'CFO_logs':cfos,'rows':rows,
 'scope':['Actual compiled legacy/candidate functions with actual OAI SIMD helpers and get_sin_cos LUT; input includes captured RX and UL IQ plus synthetic tone.',
          'The frequency argument is supplied offline, not read from business-time UE->freq_offset. Initial sync estimates do not prove later PI state.',
          'Raw RX188 is a sync capture, not real PDSCH LLR/CRC; UL194 input already includes legacy rotation. Reapplying rotation tests numeric error, not complete RF receiver behavior.',
          'After-one-complex-gain residual is a mathematical waveform comparison only, not 3GPP measured transmitter/receiver EVM.',
          'DL calls reset phase from rx_offset each FFT symbol, retaining inter-symbol CPE compensation even where intra-call increment is frozen; UL calls cover larger generated write blocks.',
          'No change to per-call phase reference, signed int sample_offset, PI updates, frequency command/LO, gains, CRC or HARQ. No global cross-call phase-continuity guarantee.'],
 'physical_inference':{'constant_fo_513_hz_over_30kHz':{'normalized_frequency':513/30000,'single_tone_ici_to_signal_power_ratio':float(1/np.sinc(513/30000)**2-1),'ICI_RMS_percent':float(100*np.sqrt(1/np.sinc(513/30000)**2-1))},
 'limitation':'Ideal OFDM model only; this small common defect cannot alone explain current197 vs prior170 divergence because both initial CFO ranges overlap. Actual channel SNR, timing, rate-dependent decoder behavior remain unseparated.'}}
(HERE/'real-iq-comparison.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
for row in rows:
 if row['fo_hz']==-513:print(json.dumps(row))
print(json.dumps(cfos,indent=2))
