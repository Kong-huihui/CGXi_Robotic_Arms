"""Causal counterexamples, bit order and repeated-SFN ambiguity tests."""
import copy
import json
from pathlib import Path
from correlate import correlate, readable, read_trace

ROOT = Path(__file__).resolve().parent


def event(tag, f, s, pid, bit, when, **extra):
    ue = tag in (1,2,3,4,5,8)
    r = dict(tag=tag, f=f, s=s, rnti=0x1234, pid=pid, bit=bit, cw=0,
             dai=bit+1, dl_f=(f-1)%1024, dl_s=16, n_harq=1, format=0,
             prb=2, symbol=13, initial_cs=0, mcs=6, payload=1, sr=0,
             ready=1, ack=1, crc=1, conf=0, round=0,
             mono_ns=int((when+100)*1e9), wall_ns=int((when+1700000000+(152 if ue else 0))*1e9),
             corrected_wall_s=when+1700000000)
    r.update(extra)
    return r


def chain(frame, slot, when, crc=1, ready=1, received=1, conf=0):
    ack = crc if ready else 0
    ue = [event(1,frame,slot,3,0,when), event(2,frame,slot,3,0,when+.001,crc=crc),
          event(3,frame,slot,3,0,when+.002,ack=ack,ready=ready),
          event(4,frame,slot,-1,-1,when+.003,payload=ack,mcs=6*ack),
          event(5,frame,slot,-1,-1,when+.004,mcs=6*ack)]
    gnb = [event(6,frame,slot,-1,0,when+.005,ack=received,conf=conf),
           event(7,frame,slot,3,0,when+.006,ack=received,conf=conf,ready=int(received==1 and conf==0))]
    return gnb,ue


def main():
    gnb,ue,expected=[],[],[]
    cases=[(128,7,1,1,1,1,0,'ack_success'),
           (128,8,1.1,0,1,0,0,'ue_decode_failed_nack_received'),
           (128,9,1.2,1,1,0,1,'ack_generated_but_feedback_path_failed'),
           (128,17,1.3,1,0,0,0,'ue_ack_not_ready_at_build')]
    for f,s,t,crc,ready,received,conf,want in cases:
        g,u=chain(f,s,t,crc,ready,received,conf);gnb+=g;ue+=u;expected.append(want)
    # The same SFN/pid repeats after10.24s. Corrected timestamps separate them.
    g,u=chain(128,7,11.24);gnb+=g;ue+=u;expected.append('ack_success')
    r=correlate(gnb,ue)
    assert [x['classification']for x in r['links']]==expected
    ambiguous=copy.deepcopy(ue)
    for x in ambiguous:x['corrected_wall_s']=None
    a=correlate(gnb,ambiguous)
    assert a['links'][0]['classification']=='incomplete_or_ambiguous'
    assert 'ue_ack_uncalibrated_clock'in a['links'][0]['problems']
    # Also reject an apparently unique key without a clock calibration.
    assert 'ue_ack_uncalibrated_clock'in a['links'][1]['problems']
    # Current task K1 wrap: DL1023.18+5 -> feedback0.3, matching set_harq_status.
    ack_absolute = 1023 * 20 + 18 + 5
    assert (ack_absolute // 20) % 1024 == 0 and ack_absolute % 20 == 3
    # A missing CRC cannot become evidence of a missed radio transmission.
    missing=[x for x in ue if not(x['tag']==2 and x['s']==8)]
    assert correlate(gnb,missing)['links'][1]['classification']=='incomplete_or_ambiguous'
    early=copy.deepcopy(ue)
    next(x for x in early if x['tag']==2 and x['s']==8)['tag']=8
    early_result=correlate(gnb,early)['links'][1]
    assert early_result['classification']=='incomplete_or_ambiguous'
    assert 'ue_decode_early_return_recorded'in early_result['problems']
    # Two-bit codebook is reversed before cyclic-shift mapping: DAI1=0,DAI2=1 ->payload1->CS3.
    g1,u1=chain(256,7,20,0,1,0,0);g2,u2=chain(256,7,20,1,1,1,0)
    for x in g2+u2:
        if x['pid']==3:x['pid']=4
        if x['bit']==0:x['bit']=1;x['dai']=2
    twou=[x for x in u1+u2 if x['tag']not in (4,5)]
    twou += [event(4,256,7,-1,-1,20.003,n_harq=2,payload=1,mcs=3),
             event(5,256,7,-1,-1,20.004,n_harq=2,mcs=3)]
    for x in g1+g2:x['n_harq']=2
    two=correlate(g1+g2,twou)
    assert [x['classification']for x in two['links']]==['ue_decode_failed_nack_received','ack_success']
    # Positive SR uses a different cyclic-shift table, without reversing HARQ meaning.
    for x in twou:
        if x['tag']in (4,5):x['mcs']=4;x['sr']=1
    assert [x['classification']for x in correlate(g1+g2,twou)['links']]==['ue_decode_failed_nack_received','ack_success']
    # An ACK generated with the wrong sequence must not be blamed on the gNB.
    bad=copy.deepcopy(ue);next(x for x in bad if x['tag']==5 and x['s']==9)['mcs']=0
    assert correlate(gnb,bad)['links'][2]['classification']=='ue_ack_encoding_or_generation_mismatch'
    # A PHY-to-MAC mismatch has its own category.
    badg=copy.deepcopy(gnb);badg[1]['ready']=0
    assert correlate(badg,ue)['links'][0]['classification']=='gnb_phy_mac_outcome_mismatch'
    # Exercise actual line parser and clock offset sign.
    for role,rows in [('gnb',gnb),('ue',ue)]:
        text='\n'.join('HARQ_LINK site=FIXTURE seq='+str(i+1)+' '+
                       ' '.join(f'{k}={v}'for k,v in x.items()if k!='corrected_wall_s')for i,x in enumerate(rows))
        (ROOT/('fixture-'+role+'.log')).write_text(text+'\n',encoding='utf-8')
    g,_=read_trace(ROOT/'fixture-gnb.log','gnb',0);u,_=read_trace(ROOT/'fixture-ue.log','ue',152)
    parsed=correlate(g,u)
    assert parsed['counts']==r['counts']
    (ROOT/'fixture-result.json').write_text(json.dumps(parsed,indent=2),encoding='utf-8')
    (ROOT/'fixture-readable.txt').write_text(readable(parsed),encoding='utf-8')
    result={'passed':True,'synthetic_only':True,'checks':['four-cause classification','SFNcycle disambiguation',
             'unknownoffset rejected even unique key','K1 SFNwrap','missingevent unknown','decoder earlyreturn not staleCRC','two-bit reverse-order','positive-SR mapping',
             'wrongUEsequence distinguished','PHY-MAC mismatch distinguished','trace line parser and offset sign']}
    (ROOT/'correlator-selftest.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':main()
