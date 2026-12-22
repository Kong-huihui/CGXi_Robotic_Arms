"""Offline boundary model; does not compile/validate the C helper itself."""
from pathlib import Path
import json,math

def indices(N,Ncb,Fstart,F,budget=128,rm_done=True):
 if not rm_done:return [],[],False
 if not (N>0 and 0<=Ncb<=N and 0<=Fstart<=N and 0<=F<=N-Fstart and 1<=budget<=128):return [],[],False
 eligible=N-F;count=min(eligible,budget)
 p=[((2*i+1)*eligible)//(2*count)for i in range(count)]if count else []
 p=[x if x<Fstart else x+F for x in p]
 return [x for x in p if x<Ncb],[x for x in p if x>=Ncb],True

def pack(x,shift):return max(-128,min(127,x//(1<<shift)))

checks=0
for bg,kc in [(1,68),(2,52)]:
 for Z in [2,3,4,8,32,64,128,256,384]:
  N=(kc-2)*Z
  for K in [min(N,10*Z),min(N,22*Z)]:
   for F in [0,1,min(Z,K-2*Z),max(0,K-2*Z)]:
    a=K-F-2*Z
    for Ncb in [N,N//2,max(1,a)]:
     good,unknown,valid=indices(N,Ncb,a,F)
     assert valid and len(good)+len(unknown)<=128
     assert len(set(good+unknown))==len(good)+len(unknown)
     assert all(0<=x<N and not a<=x<a+F for x in good+unknown)
     assert all(x<Ncb for x in good) and all(x>=Ncb for x in unknown)
     assert indices(N,Ncb,a,F,rm_done=False)==([],[],False)
     checks+=1
for bad in [(0,0,0,0),(10,11,0,0),(10,10,8,3),(10,10,-1,0)]:
 assert indices(*bad)==([],[],False);checks+=1
for x in range(-32768,32768):
 assert -128<=pack(x,0)<=127 and -128<=pack(x,1)<=127
 if -256<=x<=255:assert pack(x,1)==x//2
 checks+=1
assert pack(0,1)==0 and pack(0x7f7f,1)==127
result={'model_checks':checks,'passed':True,'c_helper_compiled':False,
 'proofs':['No sample reads filler or beyond Ncb; Ncb tail is explicitly unavailable.',
           'rm_done=false performs no d access, including early return/stale task cases.',
           'All65536 signed16 values modeled for optional shift0/1 signed8 packing.',
           'Punctured zero stayszero; existing filler0x7f7f remains+127 aftershift1.'],
 'limits':['Not a PHY/link simulation or test of SIMD equivalence. C helper has not been compiled locally (no C compiler installed).',
           'A completed rate-unmatch denotes a current valid HARQ accumulated buffer, not that every word was observed in the current radio transmission.',
           'Successful CBs and aborted/not-converged CBs must be kept separate; nonzero int8 saturation can be intentional.']}
Path(__file__).with_name('ldpc_quantization_model_result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
