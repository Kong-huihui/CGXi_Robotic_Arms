import hashlib,json,math
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent
rows=[]
for amp in [-32,32,64,128,2048]:
 template_dir=HERE/'private/templates'/('amp'+str(amp));per=[]
 for p in sorted(template_dir.glob('preamble-*.iq16')):
  a=np.fromfile(p,dtype='<i2').reshape(-1,2).astype(np.int64)
  useful=a[1216:1216+4096];wave=a[:17600]
  per.append({'preamble':int(p.stem.split('-')[-1]),'peak_input_component':int(abs(wave).max()),'peak_scaled_component':int(abs(np.clip(wave*16,-32768,32767)).max()),'scaled_clipped_components':int(np.count_nonzero((wave*16<-32768)|(wave*16>32767))),'useful_complex_rms':float(np.sqrt(np.mean(np.sum(useful**2,axis=1)))),'waveform_complex_rms':float(np.sqrt(np.mean(np.sum(wave**2,axis=1)))),'input_sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
 assert len(per)==64
 rows.append({'amp':amp,'preambles':64,'peak_input_component_max':max(x['peak_input_component'] for x in per),'peak_scaled_component_max':max(x['peak_scaled_component'] for x in per),'total_scaled_clipped_components':sum(x['scaled_clipped_components'] for x in per),'useful_complex_rms_min':min(x['useful_complex_rms'] for x in per),'useful_complex_rms_max':max(x['useful_complex_rms'] for x in per),'nominal_linear_gain_db_vs_abs34':20*math.log10(abs(amp)/34),'detail':per})
report={'schema':1,'scope':'Exact current generator and actual DFT library, legal100 configuration A2 139 subcarriers, all 64 preambles. Pre-CFO generator input and mathematical saturating x16 adapter mapping; actual time-varying CFO rotation can change individual I/Q peaks. Digital headroom only, no measured radio connector power, PA linearity, EVM or hardware power authorization inferred.','rows':rows,'same_AMP_value_does_not_imply_same_signal_power':'PUSCH/PUCCH and PRACH occupy different resource elements and have different normalization/PAPR. Existing UE AMP=2048 in other generators is not a calibrated PRACH transmit-power limit.'}
(HERE/'bounded-amplitude-headroom.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps([{k:v for k,v in x.items() if k!='detail'} for x in rows],indent=2))
