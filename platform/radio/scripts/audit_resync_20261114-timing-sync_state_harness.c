/* Exact extracted production function under bounded state fixtures.
 * Build baseline with -DBASELINE; candidate is default. No RF, sockets or OAI
 * processes. Stub calls expose state transitions and flush-before-clear order.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NR_NB_SC_PER_RB 12
#define MU_SCS(mu) (15u << (mu))
#define LOG_I(...) ((void)0)
#define AssertFatal(condition,...) do { if (!(condition)) { assert_failures++; return 9; } } while(0)
typedef struct { uint32_t dl_frequency,uplink_frequency; } fapi_nr_ue_carrier_config_t;
typedef struct {
  fapi_nr_ue_carrier_config_t carrier_config;
  struct { int ssb_offset_point_a,ssb_subcarrier_offset;void *ssb_beam_id_list; } ssb_table;
  struct { unsigned count;void *max_tdd_periodicity_list; } tdd_table;
  struct { unsigned count;void *num_prach_fd_occasions_list; } prach_config;
  struct { bool is_targetcell; } ntn_config;
  unsigned old_dedicated_state[16];
} fapi_nr_config_request_t;
typedef struct {
  int N_RB_DL,N_RB_UL,numerology_index,freq_range,ssb_start_subcarrier;
  uint64_t dl_CarrierFreq,ul_CarrierFreq;
} NR_DL_FRAME_PARMS;
typedef struct { int id; } actor;
typedef struct {
  NR_DL_FRAME_PARMS frame_parms;
  struct { int received_synch_request;struct { int target_Nid_cell;bool ssb_bw_scan; } synch_req; } synch_request;
  bool UE_scan_carrier,received_config_request;
  int Mod_id,target_Nid_cell,is_synchronized,dl_Doppler_shift,initial_fo;
  fapi_nr_config_request_t nrUE_config;
  actor dl_actors[4],ul_actors[2];
} PHY_VARS_NR_UE;
static struct { bool UE_scan_carrier;int num_dl_actors,num_ul_actors; } params={false,4,2};
static PHY_VARS_NR_UE *observed;
static int rf_calls,rotation_calls,doppler_calls,flush_calls,clean_calls,assert_failures;
static fapi_nr_config_request_t config_before_flush;
static uint64_t tuned_dl,tuned_ul;
static void nrue_ru_set_freq(PHY_VARS_NR_UE *ue,uint64_t ul,uint64_t dl,int offset)
{ (void)ue;assert(offset==0);rf_calls++;tuned_dl=dl;tuned_ul=ul; }
static void init_symbol_rotation(NR_DL_FRAME_PARMS *fp){(void)fp;rotation_calls++;}
static int nr_get_ssb_start_sc(int mu,int point,int sub,int range)
{ (void)mu;(void)range;return point*12+sub; }
static void apply_ntn_timing_advance_and_doppler(PHY_VARS_NR_UE *u,NR_DL_FRAME_PARMS *f,int n)
{ (void)u;(void)f;(void)n;doppler_calls++; }
static void flush_actor(actor *a)
{ (void)a;assert(memcmp(&observed->nrUE_config,&config_before_flush,sizeof(config_before_flush))==0);flush_calls++; }
static void clean_UE_harq(PHY_VARS_NR_UE *u)
{ (void)u;assert(flush_calls==6);clean_calls++; }
#define get_nrUE_params() (&params)
#ifdef BASELINE
#include "baseline-sync-functions.inc"
#else
#include "candidate-sync-functions.inc"
#endif

static PHY_VARS_NR_UE state(int phase,int target)
{
  PHY_VARS_NR_UE u={0};
  u.frame_parms=(NR_DL_FRAME_PARMS){.N_RB_DL=273,.N_RB_UL=273,.numerology_index=1,
    .dl_CarrierFreq=3349380000ULL,.ul_CarrierFreq=3349380000ULL,.ssb_start_subcarrier=1488};
  u.is_synchronized=1;
  u.synch_request.received_synch_request=1;
  u.synch_request.synch_req.target_Nid_cell=target;
  u.synch_request.synch_req.ssb_bw_scan=true;
  u.received_config_request=phase>0;
  if(phase>0){
    u.nrUE_config.carrier_config=(fapi_nr_ue_carrier_config_t){3300240,3300240};
    u.nrUE_config.ssb_table.ssb_offset_point_a=124;
  }
  if(phase==2)for(int i=0;i<16;i++)u.nrUE_config.old_dedicated_state[i]=0xaabbcc00u+i;
  return u;
}
static int invoke(PHY_VARS_NR_UE *u)
{
  observed=u;config_before_flush=u->nrUE_config;
  rf_calls=rotation_calls=doppler_calls=flush_calls=clean_calls=assert_failures=0;
  tuned_dl=tuned_ul=0;
  return handle_sync_req_from_mac(u);
}
int main(void)
{
  unsigned cases=0;
  for(int carrier=0;carrier<2;carrier++)for(int phase=0;phase<3;phase++)for(int scan=0;scan<2;scan++){
    PHY_VARS_NR_UE u=state(phase,-1);params.UE_scan_carrier=scan;
    const uint64_t center=3349380000ULL+carrier*1440000ULL;
    u.frame_parms.dl_CarrierFreq=u.frame_parms.ul_CarrierFreq=center;
    if(phase>0){u.nrUE_config.carrier_config.dl_frequency+=carrier*1440u;u.nrUE_config.carrier_config.uplink_frequency+=carrier*1440u;}
    assert(invoke(&u)==0);assert(!u.is_synchronized&&!u.synch_request.received_synch_request);
    assert(clean_calls==1&&flush_calls==6&&u.UE_scan_carrier==(bool)scan);
#ifdef BASELINE
    if(phase==0){assert(rf_calls==1&&tuned_dl==49140000&&u.frame_parms.ssb_start_subcarrier==0);}
    else {assert(rf_calls==0&&u.received_config_request);}
#else
    assert(rf_calls==0&&u.frame_parms.dl_CarrierFreq==center&&u.frame_parms.ul_CarrierFreq==center);
    assert(u.frame_parms.ssb_start_subcarrier==1488&&!u.received_config_request);
    fapi_nr_config_request_t zero={0};assert(memcmp(&zero,&u.nrUE_config,sizeof(zero))==0);
#endif
    cases++;
  }
  { /* Targeted same-cell reestablishment preserves configured radio context. */
    PHY_VARS_NR_UE u=state(2,0);u.synch_request.synch_req.ssb_bw_scan=false;
    fapi_nr_config_request_t old=u.nrUE_config;assert(invoke(&u)==0);
    assert(rf_calls==0&&u.received_config_request&&!u.UE_scan_carrier);
    assert(memcmp(&old,&u.nrUE_config,sizeof(old))==0);cases++;
  }
  { /* Targeted handover still retunes to the actual configured PointA. */
    PHY_VARS_NR_UE u=state(2,100);u.nrUE_config.carrier_config.dl_frequency=3400000;
    u.nrUE_config.carrier_config.uplink_frequency=3380000;u.nrUE_config.ssb_table.ssb_offset_point_a=120;
    assert(invoke(&u)==0);assert(rf_calls==1&&rotation_calls==1);
    assert(tuned_dl==3449140000ULL&&tuned_ul==3429140000ULL&&u.frame_parms.ssb_start_subcarrier==1440);
    assert(u.received_config_request);cases++;
  }
  { PHY_VARS_NR_UE u=state(2,0);u.synch_request.received_synch_request=0;
    assert(invoke(&u)==1);assert(rf_calls==0&&flush_calls==0&&clean_calls==0);cases++;
  }
#ifndef BASELINE
  { /* PHY owns only a shallow view; clearing it must not free or alter the
       MAC-owned allocation. Sanitizer run checks free/UAF boundaries. */
    PHY_VARS_NR_UE u=state(2,-1);
    unsigned char *owner=malloc(256);assert(owner);memset(owner,0x5a,256);
    u.nrUE_config.ssb_table.ssb_beam_id_list=owner;
    u.nrUE_config.tdd_table.max_tdd_periodicity_list=owner+64;
    u.nrUE_config.prach_config.num_prach_fd_occasions_list=owner+128;
    fapi_nr_config_request_t mac_view=u.nrUE_config;
    assert(invoke(&u)==0);
    assert(!u.nrUE_config.ssb_table.ssb_beam_id_list&&!u.nrUE_config.tdd_table.max_tdd_periodicity_list);
    assert(!u.nrUE_config.prach_config.num_prach_fd_occasions_list);
    assert(mac_view.ssb_table.ssb_beam_id_list==owner);
    for(int i=0;i<256;i++)assert(owner[i]==0x5a);
    free(owner);cases++;
  }
  for(int bad=0;bad<2;bad++){
    PHY_VARS_NR_UE u=state(1,100);
    if(bad)u.nrUE_config.carrier_config.uplink_frequency=0;else u.nrUE_config.carrier_config.dl_frequency=0;
    assert(invoke(&u)==9&&assert_failures==1&&rf_calls==0);cases++;
  }
  { /* Three same-instance reconnect cycles, no synthetic ACK or PHY sync success. */
    PHY_VARS_NR_UE u=state(2,-1);PHY_VARS_NR_UE *identity=&u;
    for(int cycle=0;cycle<3;cycle++){
      assert(invoke(&u)==0&&!u.is_synchronized&&!u.received_config_request&&rf_calls==0);
      assert(&u==identity&&u.frame_parms.dl_CarrierFreq==3349380000ULL&&u.frame_parms.ssb_start_subcarrier==1488);
      /* Fixture supplies a subsequent legitimate SIB configuration. It does
       * not claim actual PBCH/RA/RRC/PDU success; those require live tests. */
      PHY_VARS_NR_UE next=state(2,-1);u=next;
    }cases++;
  }
#endif
  printf("sync_state_cases=%u baseline=%d PASS\n",cases,
#ifdef BASELINE
     1
#else
     0
#endif
  );
  return 0;
}
