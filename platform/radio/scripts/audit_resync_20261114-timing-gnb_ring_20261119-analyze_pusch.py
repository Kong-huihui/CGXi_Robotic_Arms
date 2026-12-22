"""Offline known-grid PUSCH DMRS check, retaining all candidate slots.

Gold reference follows NR PUSCH Type1 port0 / cell0, nSCID0. No payload decode,
CRC substitution or calibrated transmitter EVM. RRC and grant assumptions are explicit.
"""
from pathlib import Path
import json,sys,hashlib
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'private_snapshots/analysis_lib'))
import numpy as np
D=ROOT/'private_snapshots/gnb_ring_20261119/ring243';m=json.loads((D/'manifest.json').read_text())
N=4096;FS=122880000;SLOT=61440
def gold(slot,l,count=1638):
    length=1600+2*count+31;x1=np.zeros(length,dtype=np.int8);x2=x1.copy();x1[0]=1
    init=(2**17*(14*slot+l+1))%(2**31)
    for i in range(31):x2[i]=(init>>i)&1
    for i in range(length-31):
        x1[i+31]=x1[i+3]^x1[i];x2[i+31]=x2[i+3]^x2[i+2]^x2[i+1]^x2[i]
    c=x1[1600:1600+count*2]^x2[1600:1600+count*2]
    return ((1-2*c[0::2])+1j*(1-2*c[1::2]))/np.sqrt(2)
def start(l):return 0 if l==0 else 64+l*4384
refs={(s,l):gold(s,l) for s in (7,8,9,17,18,19) for l in (0,5,10)}
rows=[]
for r in m['records']:
    b=(D/r['file']).read_bytes();assert hashlib.sha256(b).hexdigest()==r['sha256']
    v=np.frombuffer(b,dtype='<i2').astype(float);x=v[0::2]+1j*v[1::2];hw=r['hardware_sample_start']
    for absolute_slot in range(hw//SLOT,(hw+len(x))//SLOT+2):
        s=absolute_slot%20
        if s not in (7,8,9,17,18,19):continue
        rbstart=12 if s==19 and ((absolute_slot//20)%2) else 0
        # Also inspect0 and12 if frame parity differs from MAC origin; choose no best-case exclusion.
        hypotheses=[]
        for rb in ([0,12] if s==19 else [0]):
            num=135-rb;pilots=2458+np.arange(rb*12,135*12,2);gold_offset=rb*6
            channels=[];symbols=[];fft_by_symbol={}
            for l in (range(10,13) if s in (7,17) else range(13)):
                at=absolute_slot*SLOT-1600+start(l)-hw;cp=352 if l==0 else 288
                fft_at=at+cp-32
                if at<0 or fft_at+N>len(x):continue
                # Remove standard per-symbol carrier phase, as OAI's receiver does.
                # Without this, deterministic NR phase rotations resemble residual CFO.
                phase=2*np.pi*((3350820000*(start(l)+cp+(s%2)*SLOT)/FS)%1)
                z=np.fft.fft(x[fft_at:fft_at+N])*np.exp(1j*phase);fft_by_symbol[l]=z
                if l not in (0,5,10):continue
                h=z[pilots]*refs[s,l][gold_offset:gold_offset+num*6].conj()
                hwrong=z[pilots]*refs[(s,l)][gold_offset:gold_offset+num*6] # conjugation negative control
                coherence=lambda q:float(abs(np.vdot(q[:-1],q[1:]))/np.sqrt(np.vdot(q[:-1],q[:-1]).real*np.vdot(q[1:],q[1:]).real))
                phase=float(np.angle(np.vdot(h[:-1],h[1:])))
                dephased=h*np.exp(-1j*phase*np.arange(len(h)))
                smooth=np.convolve(np.pad(dephased,(2,2),mode='edge'),np.ones(5)/5,mode='valid')*np.exp(1j*phase*np.arange(len(h)))
                channels.append((l,h,smooth))
                symbols.append({'symbol':l,'pilot_neighbor_coherence':coherence(h),'wrong_reference_coherence':coherence(hwrong),
                                'cp_CFO_Hz':float(-np.angle(np.vdot(x[at+64+N:at+cp+N],x[at+64:at+cp]))*FS/(2*np.pi*N)),
                                'phase_slope_per_two_subcarriers':phase,'raw_fft_pilot_rms':float(np.sqrt(np.mean(abs(h)**2))),
                                'pilot_fit_residual_fraction':float(np.mean(abs(h-smooth)**2)/np.mean(abs(h)**2))})
            if not channels:continue
            data=[]
            for l,z in fft_by_symbol.items():
                ref=min(channels,key=lambda a:abs(a[0]-l));sc=np.arange(rb*12,135*12)
                if l in (0,5,10):sc=sc[sc%2==1]
                h=ref[2];idx=(sc-rb*12)/2;hi=np.interp(idx,np.arange(len(h)),h.real)+1j*np.interp(idx,np.arange(len(h)),h.imag)
                eq=z[2458+sc]/np.where(abs(hi)>1e-6,hi,1e-6)
                # QPSK nearest quadrant distance; current low MCS uses QPSK.
                norm=np.sqrt(np.mean(abs(eq)**2));q=eq/max(norm,1e-12);nearest=(np.where(q.real>=0,1,-1)+1j*np.where(q.imag>=0,1,-1))/np.sqrt(2)
                cpe=float(np.angle(-np.mean(q**4))/4);rot=q*np.exp(-1j*cpe)
                decision=(np.where(rot.real>=0,1,-1)+1j*np.where(rot.imag>=0,1,-1))/np.sqrt(2)
                data.append({'symbol':l,'qpsk_decision_residual':float(np.mean(abs(q-nearest)**2)),
                             'common_phase_error_rad':cpe,'qpsk_residual_after_common_phase':float(np.mean(abs(rot-decision)**2)),
                             'phase_fourth_power':float(np.angle(np.mean(q**4))/4),'normalized_amplitude_p99':float(np.quantile(abs(q),.99))})
            phase_pairs=[{'from':a[0],'to':b[0],'phase_rad':float(np.angle(np.vdot(a[1],b[1])))} for a,b in zip(channels,channels[1:])]
            hypotheses.append({'rb_start':rb,'rb_count':num,'dmrs':symbols,'data':data,'dmrs_phase_changes':phase_pairs})
        rows.append({'snapshot':r['index'],'hardware_slot':int(absolute_slot),'slot_mod20':int(s),'hypotheses':hypotheses})
out=Path(__file__).with_name('ring243-pusch-analysis.json');out.write_text(json.dumps({'scope':__doc__,'timing_hypothesis':'hardware-slot grid minus1600samples; no per-TB CRC alignment','records':rows},indent=2)+'\n')
for row in rows:
    if not row['hypotheses']:continue
    q=row['hypotheses'][0];print(json.dumps({'capture':row['snapshot'],'slot':row['slot_mod20'],'dmrs':[(s['symbol'],round(s['pilot_neighbor_coherence'],3),round(s['wrong_reference_coherence'],3)) for s in q['dmrs']],
                 'data_residual':[(s['symbol'],round(s['qpsk_decision_residual'],3)) for s in q['data']]}))
