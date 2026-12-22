"""Small paired-capture summary, including known-RO context. No network access."""
import argparse,hashlib,json,re,sys
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
import analyze_iq_capture as sync
import analyze_pracf as pr
p=argparse.ArgumentParser();p.add_argument('case');a=p.parse_args();directory=ROOT/'private_snapshots/recent'/a.case
g=directory/'gnb';raw=pr.load_iq(g/'gnb-rx-40ms.iq16');meta=json.loads((g/'gnb-rx-40ms.json').read_text(encoding='utf-8'))
integrity=pr.validate_gnb(meta,len(raw));analysis=sync.analyze_samples(raw)
(HERE/(a.case+'-gnb-psssss.json')).write_text(json.dumps(analysis,indent=2,allow_nan=False)+'\n',encoding='utf-8')
strong=[dict(nid2=r['nid2'],**v) for r in analysis['records'] for v in r['peaks'] if v['pss_flat_channel_coherence']>.5 and (v.get('sss_equalized_coherence') or 0)>.5]
text=(directory/'ue/radio.log').read_text(encoding='utf-8',errors='replace')
logs=[];prior=None;absolute=None
for m in re.finditer(r'PRACH scheduler: Selected RO Frame (\d+), Slot (\d+), Symbol (\d+), Fdm (\d+).*?PRACH \[UE 0\] in frame.slot (\d+)\.(\d+)[^\n]*preambleIndex = (\d+)',text,re.S):
 frame,slot,symbol,fdm,f2,s2,pre=map(int,m.groups());assert (frame,slot)==(f2,s2)
 absolute=frame if prior is None else absolute+(frame-prior)%1024
 logs.append({'frame':frame,'unwrapped_frame':absolute,'slot':slot,'symbol':symbol,'fdm':fdm,'preamble':pre,'log_line':text.count('\n',0,m.start())+1});prior=frame
first=meta['requested_start_relative'];end=first+len(raw)
known=[r for r in logs if first<=r['unwrapped_frame']*1228800+r['slot']*61440<end]
bank=pr.read_bank(HERE/'private/templates/amp2048',-47010000);x=pr.downmix(raw,-47010000)
for r in known:
 expect=r['unwrapped_frame']*1228800+r['slot']*61440+(1216 if r['symbol']==0 else 18752)-first
 # Only test a bounded vicinity around this RO, preserving four full periods.
 start=max(0,expect-4096);stop=min(len(raw),expect+4*4096+4096)
 start=(start//16)*16;stop=(stop//16)*16
 subbank=[b for b in bank if b[0]==r['preamble']]
 candidates=pr.correlate_bank(x[start//16:stop//16],subbank)
 best=candidates[0] if candidates else None
 r.update(expected_useful_sample=expect,search_raw_samples=[start,stop],best_local_match=best)
 if best:r['best_delay_from_expected_samples']=start+best['useful_start_candidate_offset_samples']-expect
slots=[]
for i in range(80):
 v=raw[i*61440:(i+1)*61440];rms=float(np.sqrt(np.mean(abs(v)**2)/2));rel=first+i*61440
 slots.append({'sfn':rel//1228800%1024,'slot':rel%1228800//61440,'component_rms':rms,'peak_component':float(max(abs(v.real).max(),abs(v.imag).max()))})
out={'schema':1,'case':a.case,'input_sha256':hashlib.sha256((g/'gnb-rx-40ms.iq16').read_bytes()).hexdigest(),'integrity':integrity,'strong_DL_candidates':strong,'known_ROs_from_UE_log':known,'frame_alignment_method':'gNB adapter returns relative timestamp directly to OAI; source nr-ru frame=floor(timestamp/1228800)%1024. UE RO sequence unwrapped monotonically from first decoded-cell epoch without hidden >1024-frame gaps; first UE frame before1024 is assumed to lie in initial gNB cycle, consistent with startup/MIB. It is not a shared host-clock timestamp measurement.','strong_slots':[r for r in slots if r['component_rms']>5],'quiet_slots':sum(r['component_rms']<=5 for r in slots),'all_slots':slots,'limits':['gNB read continuity does not prove NIC/FPGA sample freshness.','UE first16 adapter/NIC captures are earlier than gNB fixed25s window; later RO logs plus 64-template coverage do not prove those later packets reached the air.','Strong PSS/SSS identifies downlink structure but does not distinguish RF leakage, loopback or digital I/O contamination.','No calibrated detection probability or gNB PRACH decoder acceptance is claimed.']}
(HERE/(a.case+'-paired-summary.json')).write_text(json.dumps(out,indent=2,allow_nan=False)+'\n',encoding='utf-8')
print(json.dumps({k:out[k] for k in ['case','integrity','strong_DL_candidates','known_ROs_from_UE_log','strong_slots','quiet_slots']},indent=2))
