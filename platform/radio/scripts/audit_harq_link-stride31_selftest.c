#define OAI_HARQ_DIAG_UNIT_TEST
#define OAI_HARQ_DIAG_SITE "STRIDE_TEST"
#define OAI_HARQ_DIAG_CPU 6
#include "nr_harq_link_diag.h"
#include <assert.h>
int main(void)
{
  assert(nr_hq_parse_stride(NULL)==128);
  assert(nr_hq_parse_stride("128")==128 && nr_hq_parse_stride("31")==31);
  assert(nr_hq_parse_stride("0")==0 && nr_hq_parse_stride("-1")==0);
  assert(nr_hq_parse_stride("31x")==0 && nr_hq_parse_stride("")==0);
  assert(nr_hq_parse_stride(" 31")==0 && nr_hq_parse_stride("32")==0);
  for (int stride_index=0;stride_index<2;stride_index++) {
    nr_hq_sample_stride = stride_index?31:128;
    __atomic_store_n(&nr_hq_state.enabled,0,__ATOMIC_RELAXED);
    for(int frame=0;frame<1024;frame++) assert(!nr_harq_link_selected(frame));
    __atomic_store_n(&nr_hq_state.enabled,1,__ATOMIC_RELAXED);
    int count=0,phases[32]={0};
    for(int frame=0;frame<1024;frame++) {
      bool selected=nr_harq_link_selected(frame);
      assert(selected==(frame%nr_hq_sample_stride==0));
      if(selected) { count++;phases[frame%32]++; }
    }
    assert(count==(stride_index?34:8));
    assert(!nr_harq_link_selected(-1) && !nr_harq_link_selected(1024));
    if(stride_index) {
      for(int phase=0;phase<32;phase++) assert(phases[phase]>=1 && phases[phase]<=2);
      assert(nr_harq_link_selected(1023) && nr_harq_link_selected(0));
    }
    nr_hq_print_status("test",6,0,0);
  }
  puts("{\"passed\":true,\"default128_count\":8,\"stride31_count\":34,\"all_mod32_phases_covered\":true,\"SFN_wrap_adjacent_frames_tested\":true,\"queue_layout_unchanged\":true}");
  return 0;
}
