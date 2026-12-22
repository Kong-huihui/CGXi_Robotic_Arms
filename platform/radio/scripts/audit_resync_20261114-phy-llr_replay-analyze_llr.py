"""Aggregate signed LLR and Qm bit-position statistics; no decoding or RF.

Accepts only finalized, SHA-verified RV0 capture metadata. The source is AFTER
unscrambling and BEFORE deinterleave/rate-unmatch. These statistics cannot prove
wrong sign/order without known transmitted bits or identify post-combine int8
clipping. Never transforms samples or overrides a CRC result.
"""
from array import array
from collections import Counter
from pathlib import Path
import argparse, hashlib, json, math, sys
from metadata import load_capture

def aggregate(values):
    hist=Counter(values);n=sum(hist.values())
    if not n:raise ValueError('Empty LLR population')
    absolute=Counter()
    for x,count in hist.items():absolute[abs(x)]+=count
    def quantile(q):
        target=max(1,math.ceil(q*n));seen=0
        for x,count in sorted(absolute.items()):
            seen+=count
            if seen>=target:return x
    negative=sum(c for x,c in hist.items() if x<0);positive=sum(c for x,c in hist.items() if x>0)
    outside=sum(c for x,c in hist.items() if x<-128 or x>127)
    return {'samples':n,'min':min(hist),'max':max(hist),'negative':negative,'zero':hist[0],'positive':positive,
      'signed_mean':sum(x*c for x,c in hist.items())/n,'mean_abs':sum(x*c for x,c in absolute.items())/n,
      'RMS':math.sqrt(sum(x*x*c for x,c in hist.items())/n),'negative_fraction_nonzero':negative/(negative+positive) if negative+positive else None,
      'absolute_quantiles':{str(q):quantile(q) for q in (.5,.9,.99,.999,1)},
      'int16_boundary_count':hist[-32768]+hist[32767],
      'pre_unmatch_outside_int8_range_count':outside,'pre_unmatch_outside_int8_range_fraction':outside/n,
      'absolute_threshold_counts':{str(t):sum(c for x,c in absolute.items() if x>=t) for t in (1,2,4,8,16,32,64,128,256,1024,16384,32767)}}

def analyze(path):
    m,raw,validation=load_capture(path);v=array('h');v.frombytes(raw)
    if sys.byteorder!='little':v.byteswap()
    require=len(v)==m['G']
    if not require:raise ValueError('Element count mismatch')
    cbs=[]
    for seg in m['segments']:
        start=seg['llr_offset'];end=start+seg['E'];values=v[start:end]
        cbs.append({'r':seg['r'],'E':seg['E'],'R':seg['R'],'online_completed':m['online_decode_success'][seg['r']],
                    'statistics':aggregate(values),'Qm_position_statistics':[aggregate(values[i::m['Qm']]) for i in range(m['Qm'])]})
    return {'record_id':m['record_id'],'metadata_sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'llr_sha256':m['llr_sha256'],
      'synthetic':m.get('synthetic'),'input_domain':m['input_domain'],'metadata_validation':validation,
      'TB':{k:m[k] for k in ('mcs','A','G','C','K','Z','F','Qm','layers','max_iterations','online_accepted','online_tb_crc_ok','online_zero_pdu_rejected')},
      'statistics':aggregate(v),'Qm_position_statistics':[aggregate(v[i::m['Qm']]) for i in range(m['Qm'])],'CBs':cbs,
      'limits':['No transmitted reference bits: a sign bias or unusual Qm-position distribution is a clue, not proof of wrong sign/bit order.',
                'Positions are indices modulo Qm in post-unscrambling interleaved LLR. They are not decoded bit values.',
                'Pre-unmatch int16 samples outside int8 range do not equal actual post-unmatch/clipping counts: RV0 repetitions can sum and filler/puncture are inserted.',
                'A CB not marked completed may have been skipped by shared abort, not independently failed.',
                'No IQ/RF SNR, EVM or absolute LLR calibration follows from these amplitude statistics.']}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('capture');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    report=analyze(a.capture)
    with a.output.open('x',encoding='utf-8') as f:json.dump(report,f,indent=2);f.write('\n')
    a.output.chmod(0o600);print(json.dumps({'output':str(a.output),'record_id':report['record_id'],'online_accepted':report['TB']['online_accepted']}))
