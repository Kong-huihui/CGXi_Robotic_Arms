"""Offline observation model, not a replacement for actual helper disassembly."""
import json
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
meta=json.loads((HERE/'amplitude-grid-receipt.json').read_text(encoding='utf-8'))
fit=json.loads((HERE/'capture194-amplitude-fit.json').read_text(encoding='utf-8'))
valid=json.loads((HERE/'capture194-ue-validation.json').read_text(encoding='utf-8'))
grid=np.fromfile(HERE/'private/amplitude-grid.iq16',dtype='<i2').reshape(161,15,4096,2).astype(np.int32)
# Exact LUT construction in get_sin_cos.c, positive values round half away from0.
lut=np.floor(np.sin(np.arange(129)*np.pi/256)*16384+.5).astype(np.int32)
c=[];s=[]
for i in range(512):
 if i<128:a,b=lut[128-i],lut[i]
 elif i<256:a,b=-lut[i-128],lut[256-i]
 elif i<384:a,b=-lut[384-i],-lut[i-256]
 else:a,b=lut[i-384],-lut[512-i]
 c.append(a);s.append(b)
c=np.array(c)[:,None];s=np.array(s)[:,None]
rows=[]
for r,v in zip(fit['rows'],valid['rows']):
 start=v['best_match']['useful_start_candidate_offset_samples'];amp=r['best']['amp'];pre=r['preamble']
 raw=np.fromfile(ROOT/'private_snapshots/recent/capture194/ue/prach-tx-capture'/('write-%02d-input.iq16'%r['id']),dtype='<i2').reshape(-1,2).astype(np.int32)
 y=raw[start:start+4096];x=grid[amp+128,meta['pres'].index(pre)]
 # SIMD complex multiply uses arithmetic >>14 and saturating int16 output.
 pred_i=np.clip((x[:,0]*c-x[:,1]*s)>>14,-32768,32767)
 pred_q=np.clip((x[:,1]*c+x[:,0]*s)>>14,-32768,32767)
 error=((pred_i-y[:,0])**2+(pred_q-y[:,1])**2).reshape(512,32,128).sum(axis=1)
 best=error.argmin(axis=0);idx=best[np.arange(4096)%128]
 pred=np.column_stack((pred_i[idx,np.arange(4096)],pred_q[idx,np.arange(4096)]))
 diff=pred-y
 rows.append({'id':r['id'],'amp':amp,'phase_indices':np.unique(best).tolist(),'fraction_exact_components':float(np.mean(diff==0)),'max_abs_component_error':int(abs(diff).max()),'mse_complex':float(np.mean(np.sum(diff.astype(float)**2,axis=1))),'warning':'128 independent phase indices are fitted; exact fit corroborates repeated LUT quantization, does not prove runtime FO or unique phase trajectory.'})
out={'schema':1,'model':'Per-128-position Q14 512-phase LUT and integer arithmetic shift; best amp previously determined independently. The indices are fitted, not read from execution.','freq_quantum_hz':122880000/(128*512),'zero_rotvec_halfwidth_hz':122880000/(128*512*2),'rows':rows,'runtime_binary_verified':False}
(HERE/'capture194-quantized-rotation-fit.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8')
print(json.dumps(out,indent=2))
