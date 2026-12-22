"""Retain the legacy identity tests and add strict adaptive-scale negatives."""
from pathlib import Path
import json,sys
A=Path(__file__).resolve().parent;W=A.parents[1];sys.path.insert(0,str(W))
legacy=W/'audit_validity_20261114/test_sync_gain_gates.py'
code=legacy.read_text().replace('DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=', 'DPDKRF_UE_SYNC_IQ_GAIN requested_gain=2 gain=2 samples=')
code=code.replace("('negative_min_exact',GOOD.replace('peak_input=100 peak_output=200','peak_input=16384 peak_output=32768'),True)","('negative_min_requires_downshift',GOOD.replace('peak_input=100 peak_output=200','peak_input=16384 peak_output=32768'),False)")
code=code.replace("HERE=Path(__file__).resolve().parent",'HERE=Path('+repr(str(A))+')')
code=code.replace("raise SystemExit(0 if proof['passed'] else 1)","assert proof['passed']")
d={'__file__':str(legacy)};exec(compile(code,str(legacy),'exec'),d)
g=d['g'];check=d['check'];results=d['RESULTS']
def row(peak,gain,requested=4):
 return f'DPDKRF_UE_SYNC_IQ_GAIN requested_gain={requested} gain={gain} samples=2457600 clipped_components=0 components=4915200 input_rx_shift=1 effective_shift={ {1:1,2:2,4:3}[gain]} peak_input={peak} peak_output={peak*gain} antenna=0 gscn=0\n'
for peak,actual in [(614,4),(8191,4),(8192,2),(13468,2),(16383,2),(16384,1),(32767,1),(32768,1)]:
 check(f'headroom_{peak}',lambda peak=peak,actual=actual:g.verify_log(row(peak,actual),4))
for name,text in [('requested_wrong',row(100,2,2)),('unnecessary_downshift',row(100,1)),('overflow',row(13468,4)),('clipping',row(13468,2).replace('clipped_components=0','clipped_components=1799')),('legacy',row(100,4).replace('requested_gain=4 ','')),('outside_int16',row(32769,1)),('truncated',row(100,4).split(' peak_output')[0])]:
 check(name,lambda text=text:g.verify_log(text,4),False)
check('all_operations_checked',lambda:g.verify_log(row(13468,4)+row(614,4),4),False)
check('mixed_batches_correctly_scaled',lambda:g.verify_log(row(13468,2)+row(614,4),4))
proof={'passed':all(x['passed'] for x in results),'tests':len(results),'failed':[x for x in results if not x['passed']]}
(A/'gate-tests.json').write_text(json.dumps(proof,indent=2)+'\n');print(json.dumps(proof));assert proof['passed']
