#define _GNU_SOURCE
#include <assert.h>
#include "gnb_rx_capture.h"

int main(int argc, char **argv)
{
  assert(argc == 3);
  const char *mode = argv[1];
  unsetenv("DPDKRF_GNB_RX_CAPTURE");
  unsetenv("DPDKRF_GNB_RX_CAPTURE_DIR");
  unsetenv("DPDKRF_IQ_DIAGNOSTICS");
  if (!strcmp(mode, "off")) {
    assert(grc_initialize(122880000,1,1,3350820000,3350820000)==0);
    for (int i=0;i<100;++i) grc_record_read(NULL,-1,99,0,UINT64_MAX);
    assert(!grc.enabled && !grc.data && !grc.calls && atomic_load(&grc.state)==0);
    puts("OFF_NO_SIDE_EFFECTS_PASS"); return 0;
  }
  setenv("DPDKRF_GNB_RX_CAPTURE", !strcmp(mode,"bad_mode") ? "2" : "1", 1);
  setenv("DPDKRF_GNB_RX_CAPTURE_DIR",argv[2],1);
  if (!strcmp(mode,"iq_conflict")) setenv("DPDKRF_IQ_DIAGNOSTICS","0",1);
  int init = grc_initialize(!strcmp(mode,"bad_rate") ? 61440000 : 122880000,1,1,3350820000,3350820000);
  if (!strcmp(mode,"bad_mode") || !strcmp(mode,"iq_conflict") || !strcmp(mode,"bad_rate")) {
    assert(init != 0 && !grc.enabled && !grc.data); puts("INIT_REJECT_PASS"); return 0;
  }
  assert(init==0);
  int16_t *allocation=malloc((GRC_BLOCK*2+16)*sizeof(int16_t));assert(allocation);
  for(size_t i=0;i<GRC_BLOCK*2+16;i++) allocation[i]=(int16_t)((i*17+3)%65536-32768);
  int16_t *samples=allocation+8;
  int16_t *original=malloc(GRC_BLOCK*4);assert(original);memcpy(original,samples,GRC_BLOCK*4);
  const uint64_t origin=UINT64_C(11636490240000);
  unsigned limit=!strcmp(mode,"early") ? 100 : 50080;
  for(unsigned i=0;i<limit;++i) {
    uint64_t relative=(uint64_t)i*GRC_BLOCK;
    uint64_t raw=origin+relative;
    int n=GRC_BLOCK,cc=1;
    if(i==50002) {
      if(!strcmp(mode,"gap")) relative+=GRC_BLOCK,raw+=GRC_BLOCK;
      if(!strcmp(mode,"origin")) raw++;
      if(!strcmp(mode,"short")) n--;
      if(!strcmp(mode,"channels")) cc=2;
    }
    grc_record_read(samples,n,cc,raw,relative);
  }
  assert(!memcmp(samples,original,GRC_BLOCK*4));
  for(size_t i=0;i<8;i++) assert(allocation[i]==(int16_t)((i*17+3)%65536-32768));
  for(size_t i=GRC_BLOCK*2+8;i<GRC_BLOCK*2+16;i++) assert(allocation[i]==(int16_t)((i*17+3)%65536-32768));
  if(!strcmp(mode,"full")) {
    assert(atomic_load(&grc.state)==2 && grc.count==GRC_RECORDS && grc.calls==50080);
    for(unsigned i=0;i<GRC_RECORDS;++i) {
      assert(!memcmp(grc.data+(size_t)i*GRC_BLOCK*2,original,GRC_BLOCK*4));
      assert(grc.records[i].call==50001+i && grc.records[i].relative_timestamp==GRC_START+(uint64_t)i*GRC_BLOCK);
      assert(grc.records[i].raw_timestamp==origin+grc.records[i].relative_timestamp);
      assert(grc.records[i].output_sample_offset==i*GRC_BLOCK);
    }
    grc_record_read(NULL,-1,0,0,0); /* terminal capture must remain immutable */
    assert(atomic_load(&grc.state)==2 && grc.count==80 && grc.calls==50080);
  } else if(!strcmp(mode,"early")) assert(atomic_load(&grc.state)==0);
  else assert(atomic_load(&grc.state)==3 && grc.count==2);
  free(original);free(allocation);
  puts("CAPTURE_FIXTURE_PASS");
  return 0; /* actual atexit export is validated by the independent Python runner */
}
