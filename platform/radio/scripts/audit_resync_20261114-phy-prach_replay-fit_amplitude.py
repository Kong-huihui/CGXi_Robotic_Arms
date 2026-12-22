"""Fit exact fixed-point PRACH templates to observed writer input; offline only."""
import hashlib,json
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
cap=ROOT/'private_snapshots/recent/capture194/ue/prach-tx-capture'
receipt=json.loads((HERE/'amplitude-grid-receipt.json').read_text(encoding='utf-8'))
grid=np.fromfile(HERE/'private/amplitude-grid.iq16',dtype='<i2').reshape(161,15,4096,2).astype(np.float64)
grid=grid[:,:,:,0]+1j*grid[:,:,:,1]
validation=json.loads((HERE/'capture194-ue-validation.json').read_text(encoding='utf-8'))
rows=[]
for record in validation['rows']:
 pre=record['best_match']['preamble'];start=record['best_match']['useful_start_candidate_offset_samples']
 raw=np.fromfile(cap/('write-%02d-input.iq16'%record['id']),dtype='<i2').reshape(-1,2)
 y=raw[:,0].astype(float)+1j*raw[:,1]
 y=y[start:start+4096]
 candidates=[]
 for ai in range(161):
  amp=ai-128;x=grid[ai,receipt['pres'].index(pre)]
  # Unknown constant phase is allowed; gain magnitude remains exactly one.
  # Fit a complex DC term separately to account for fixed-point rotation bias.
  xc=x-x.mean();yc=y-y.mean();cross=np.vdot(xc,yc)
  phase=cross/abs(cross) if abs(cross)>0 else 1+0j
  residual=yc-phase*xc
  mse=float(np.mean(abs(residual)**2));offset=y.mean()-phase*x.mean()
  candidates.append({'amp':amp,'unit_gain_phase_rad':float(np.angle(phase)),'complex_dc':[float(offset.real),float(offset.imag)],'mse_complex':mse,'unconstrained_gain_magnitude':float(abs(cross)/np.vdot(xc,xc).real) if np.vdot(xc,xc).real else None,'template_ac_power':float(np.mean(abs(xc)**2))})
 candidates.sort(key=lambda x:x['mse_complex'])
 best=candidates[0]
 r={'id':record['id'],'preamble':pre,'frame_slot':record['expected_log_generation_by_order'],'input_sha256':record['input_sha256'],'observed_ac_power_useful_period':float(np.mean(abs(y-y.mean())**2)),'best':best,'top5':candidates[:5],'best_positive':min((x for x in candidates if x['amp']>=0),key=lambda x:x['mse_complex']),'all_four_periods_bit_identical':all(np.array_equal(raw[start:start+4096],raw[start+4096*k:start+4096*(k+1)]) for k in range(1,4))}
 rows.append(r)
out={'schema':1,'grid_sha256':receipt['grid_sha256'],'actual_DFT_sha256':receipt['actual_DFT_sha256'],'fit_model':'Exact fixed-point generator waveform; complex unit-magnitude rotation and a fitted constant complex DC offset only. No amplitude gain fit used to rank candidates. Positive/negative sign may be ambiguous without full actual CFO rotation model; examine runner-up errors.','no_RF_power_calibration':True,'rows':rows}
(HERE/'capture194-amplitude-fit.json').write_text(json.dumps(out,indent=2,allow_nan=False)+'\n',encoding='utf-8')
print(json.dumps([{'id':r['id'],'pre':r['preamble'],'best':r['best']['amp'],'mse':r['best']['mse_complex'],'next':r['top5'][1]['amp'],'nextmse':r['top5'][1]['mse_complex'],'gain':r['best']['unconstrained_gain_magnitude'],'positivebest':r['best_positive']['amp'],'positivemse':r['best_positive']['mse_complex'],'repeat_exact':r['all_four_periods_bit_identical']} for r in rows],indent=2))
