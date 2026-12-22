#include "gnb_rx_scale.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
int main(void){
  int16_t *p=malloc(65538*sizeof(*p));assert(p);
  for(unsigned shift=0;shift<=4;shift++){
    p[0]=1234;p[65537]=-1234;
    for(int j=0;j<65536;j++)p[j+1]=(int16_t)(j-32768);
    uint64_t clipped=own_gnb_scale_i16(p+1,65536,shift),expected=0;
    for(int j=0;j<65536;j++){
      int64_t v=(int64_t)(j-32768)*(1<<shift);
      if(v>32767){v=32767;expected++;}
      if(v< -32768){v=-32768;expected++;}
      assert(p[j+1]==v);
    }
    assert(clipped==expected && p[0]==1234 && p[65537]==-1234);
  }
  free(p);puts("all int16 inputs, shifts0..4, saturation counts and boundaries passed");return 0;
}
