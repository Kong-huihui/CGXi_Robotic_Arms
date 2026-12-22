"""Extract exact production functions into a standalone non-RF test TU."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent
ENC=ROOT/'gnb/openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_encoder.c'
RATE=ENC.with_name('nr_rate_matching.c')

def function(path, marker):
    s=path.read_text()
    start=s.index(marker)
    body=s.index('{',start)
    depth=1
    end=body+1
    while depth:
        depth += (s[end]=='{')-(s[end]=='}')
        end+=1
    return s[start:end]

functions={
    'write_task_output':function(ENC,'static void write_task_output('),
    'nr_interleaving_ldpc':function(RATE,'void nr_interleaving_ldpc('),
    'nr_deinterleaving_ldpc':function(RATE,'void nr_deinterleaving_ldpc('),
    'nr_rate_matching_ldpc':function(RATE,'int nr_rate_matching_ldpc('),
    'nr_rate_matching_ldpc_rx':function(RATE,'int nr_rate_matching_ldpc_rx('),
}
prefix=r'''
#include <immintrin.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#define min(a,b) ((a)<(b)?(a):(b))
#define LOG_E(...) ((void)0)
#define AssertFatal(c,...) do { if(!(c)) { fprintf(stderr,"assert %s:%d\n",__FILE__,__LINE__);abort(); } } while(0)
static const uint8_t index_k0[2][4]={{0,17,33,56},{0,13,25,43}};
'''
tests=r'''
static unsigned rng=0x51a41e37U;
static uint8_t rnd(void) { rng^=rng<<13; rng^=rng>>17; rng^=rng<<5; return rng&255; }
static void *a64(size_t n) { void *p=0;assert(posix_memalign(&p,64,(n+63)&~63UL)==0);memset(p,0,(n+63)&~63UL);return p; }
static uint32_t getE(uint32_t G,int C,int Q,int r) {
  return Q*(G/(Q*C)+(r>=C-(int)((G/Q)%C)));
}
static uint32_t srcindex(uint32_t k,int BG,int Z,int rv,int C,int tbs,int F,int off) {
  unsigned N=(BG==1?66:50)*Z;
  unsigned Ncb=tbs?min(N,3U*tbs/(2U*C)):N;
  unsigned ind=(index_k0[BG-1][rv]*Ncb/N)*Z;
  if(ind>=off&&ind<off+F)ind=off+F;
  unsigned remaining=Ncb-ind;
  if(ind<off)remaining-=F;
  if(k>=remaining) { k-=remaining;ind=0;k%=Ncb-F; }
  if(ind<off && k>=(unsigned)(off-ind))k+=F;
  return ind+k;
}
static unsigned cases=0, cb_checks=0;
static void run_case(int C,int Q,unsigned G,int BG,int Z,int K,int F,int rv,int tbs) {
  assert(G%Q==0&&C>0&&C<=32);
  unsigned E[32],offset=0;
  for(int r=0;r<C;r++)E[r]=getE(G,C,Q,r);
  unsigned maxE=E[C-1],N=(BG==1?66:50)*Z,foff=K-F-2*Z;
  assert(foff<=E[0]);
  uint8_t *packed=a64((G+7)/8+256),*reference=a64((G+7)/8+256);
  for(int first=0;first<C;first+=8) {
    int count=min(8,C-first),shift=count;
    unsigned e1=E[first],e2=E[first+count-1];
    for(int r=0;r<count;r++)if(E[first+r]!=e1){shift=r;break;}
    uint8_t *d=a64(N+256),*e=a64(maxE+256),*f=a64(maxE+256),*f2=a64(maxE+256);
    for(unsigned i=0;i<N;i++)d[i]=rnd();
    assert(nr_rate_matching_ldpc(tbs,BG,Z,d,e,C,F,foff,rv,e2)==0);
    for(unsigned i=0;i<e2;i++) {
      unsigned ix=srcindex(i,BG,Z,rv,C,tbs,F,foff);
      if(e[i]!=d[ix]) { fprintf(stderr,"RM C%d Q%d G%u rv%d i%u expected_ix%u\n",C,Q,G,rv,i,ix);abort(); }
    }
    nr_interleaving_ldpc(e1,Q,e,f);
    if(e2!=e1)nr_interleaving_ldpc(e2,Q,e,f2);
    for(int j=0;j<count;j++) {
      unsigned er=E[first+j];
      uint8_t *v=j<shift?f:f2;
      for(unsigned i=0;i<er;i++) {
        unsigned ei=(i%Q)*(er/Q)+i/Q;
        assert(v[i]==e[ei]);
        reference[(offset+i)>>3]|=((v[i]>>j)&1U)<<((offset+i)&7);
      }
      offset+=er;
    }
    unsigned groupoff=0;for(int r=0;r<first;r++)groupoff+=E[r];
    write_task_output(f,e1,f2,e2,shift,count,packed,groupoff);
    for(int j=0;j<count;j++) {
      unsigned er=E[first+j],boff=groupoff;
      for(int r=0;r<j;r++)boff+=E[first+r];
      int16_t *llr=a64((er+64)*2),*unint=a64((er+64)*2),*unrm=a64((N+64)*2),*expect=a64((N+64)*2);
      for(unsigned i=0;i<er;i++)llr[i]=(packed[(boff+i)>>3]&(1U<<((boff+i)&7)))?-7:7;
      nr_deinterleaving_ldpc(er,Q,unint,llr);
      for(unsigned i=0;i<er;i++) {
        unsigned ix=srcindex(i,BG,Z,rv,C,tbs,F,foff);
        int16_t value=((d[ix]>>j)&1U)?-7:7;
        assert(unint[i]==value);
        expect[ix]+=value;
      }
      assert(nr_rate_matching_ldpc_rx(tbs,BG,Z,unrm,unint,C,rv,1,er,F,foff)==0);
      assert(memcmp(unrm,expect,N*2)==0);
      free(llr);free(unint);free(unrm);free(expect);cb_checks++;
    }
    free(d);free(e);free(f);free(f2);
  }
  assert(offset==G);
  for(unsigned i=0;i<G;i++) {
    if(((packed[i>>3]^reference[i>>3])>>(i&7))&1) {
      fprintf(stderr,"PACK C%d Q%d G%u bit%u E0%u Elast%u\n",C,Q,G,i,E[0],E[C-1]);abort();
    }
  }
  for(unsigned i=(G+31)/32*4+8;i<(G+7)/8+200;i++)assert(packed[i]==0);
  free(packed);free(reference);cases++;
}
int main(void) {
#if defined(__AVX512VBMI__)
  const char *path="AVX512_VBMI_BITALG";
#else
  const char *path="AVX2_pack_scalar_interleave";
#endif
  // Exact candidate fullband-resource parameters; live G pending verification.
  for(int rv=0;rv<4;rv++) {
    run_case(6,2,78624,2,352,3520,248,rv,0);
    run_case(4,2,78624,2,320,3200,160,rv,0);
    run_case(4,2,78624,2,384,3840,96,rv,0);
    run_case(13,6,235872,1,384,8448,224,rv,0);
    run_case(12,6,235872,1,384,8448,56,rv,0);
    run_case(15,6,235872,1,384,8448,496,rv,0);
  }
  // Cross-eight-CB groups and every possible E/E2 transition; QPSK/16/64/256QAM.
  for(int C=1;C<=24;C++)for(int Q=2;Q<=8;Q+=2)for(int rem=0;rem<C;rem++) {
    for(int tail=0;tail<4;tail++) {
      unsigned G=Q*(C*(6000+tail)+rem);
      run_case(C,Q,G,1,384,8448,224,(rem+tail)&3,0);
    }
  }
  printf("{\"status\":\"pass\",\"path\":\"%s\",\"cases\":%u,\"codeblocks\":%u,\"full_LDPC_decode\":false,\"RF\":false}\n",path,cases,cb_checks);
  return 0;
}
'''
code=prefix+'\n\n'.join(functions.values())+'\n'+tests
(ROOT/'tail_transport_harness.c').write_text(code)
manifest={'source_files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [ENC,RATE]},
          'extracted_function_sha256':{k:hashlib.sha256(v.encode()).hexdigest() for k,v in functions.items()},
          'harness_sha256':hashlib.sha256(code.encode()).hexdigest(),
          'scope':'Exact-source rate match/interleave/AVX pack/deinterleave/rate unmatch vs independent index/bit reference. Does not exercise LDPC parity/decoder kernels.',
          'build_commands':[
              ['gcc','-std=gnu11','-O2','-march=haswell','-mno-avx512f','tail_transport_harness.c','-o','tail_avx2'],
              ['gcc','-std=gnu11','-O1','-g','-march=haswell','-mno-avx512f','-fsanitize=address,undefined','-fno-omit-frame-pointer','tail_transport_harness.c','-o','tail_avx2_san'],
              ['gcc','-std=gnu11','-O2','-mavx512f','-mavx512bw','-mavx512vbmi','-mavx512bitalg','tail_transport_harness.c','-o','tail_avx512']
          ],
          'execute_constraints':'Isolated supplier scratch, one CPU/nice19, timeout120s each; AVX512 execute only after CPU flags verified; no source mutation, no RF.'}
(ROOT/'tail-harness-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps({'harness_sha256':manifest['harness_sha256'],'bytes':len(code),'scope':manifest['scope']}))
