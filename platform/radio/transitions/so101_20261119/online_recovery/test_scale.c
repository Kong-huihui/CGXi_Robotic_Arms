#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { int16_t r,i; } c16_t;
#include "oai_sync_private_iq.h"
int main(void) {
 assert(bs_target_matches(-1, 1007) && bs_target_matches(0, 0) && bs_target_matches(83, 83));
 assert(!bs_target_matches(83, 0) && !bs_target_matches(0, -1) && !bs_target_matches(-1, 1008));
 bs_candidate candidates[BS_CAND];int16_t quiet[2*20000]={0};
 assert(bs_search(quiet,0,3946,3350820000.,candidates)==0);
 assert(bs_search(quiet,20000,3946,3350820000.,candidates)==0);

  for (int requested=2; requested<=4; requested+=2) {
    for (int value=-32768; value<=32767; value++) {
      c16_t original[3]={{7,-9},{value,value},{-2,3}}, copy[3];
      memcpy(copy,original,sizeof(copy));
      int peak=value<0?-value:value;if(peak<9)peak=9;
      int expected_gain=peak<=8191 && requested==4?4:peak<=16383?2:1;
      int gain=oai_sync_private_iq_headroom_gain(copy,3,requested);
      assert(gain==expected_gain);
      assert(memcmp(copy,original,sizeof(copy))==0); /* pre-scan is read-only */
      oai_sync_private_iq_stats s=oai_sync_private_iq_scale(copy,3,gain);
      for(int i=0;i<3;i++) {
        assert(copy[i].r==(int32_t)original[i].r*gain);
        assert(copy[i].i==(int32_t)original[i].i*gain);
      }
      assert(original[1].r==value && original[1].i==value);
      assert(s.clipped_components==0 && s.peak_input==peak && s.peak_output==peak*gain);
      assert(s.complex_samples==3 && s.component_samples==6);
    }
  }
  c16_t observed[]={{13468,-614},{790,-1022}};
  assert(oai_sync_private_iq_headroom_gain(observed,2,4)==2);
  c16_t zero[]={{0,0}};
  assert(oai_sync_private_iq_headroom_gain(zero,1,4)==4);
  puts("131072 exhaustive signed16 buffer checks passed; exact common scaling, zero clipping, original buffer preserved");
}
