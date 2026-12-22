/* UE-only paired TX layout experiment, fixed delay1473, default off.
 * Existing writer-admission checks remain before the coordinate transform.
 * Off: writer(T), packet(t+D). On: writer(T-D), packet(t).
 * Both carry OAI generation t+D; only the physical ring/clear layout changes.
 */
#ifndef VENDOR_RF_UE_TX_LAYOUT_H
#define VENDOR_RF_UE_TX_LAYOUT_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define UE_TX_LAYOUT_FRAME 1228800U
#define UE_TX_LAYOUT_PACKET 960U
#define UE_TX_LAYOUT_PACKETS (UE_TX_LAYOUT_FRAME/UE_TX_LAYOUT_PACKET)
#define UE_TX_LAYOUT_DELAY 1473

#ifdef DPDKRF_UE_TX_LAYOUT_DEFINE
int dpdkrf_ue_aligned_tx_enabled;
#else
extern int dpdkrf_ue_aligned_tx_enabled;
#endif

static inline void dpdkrf_ue_tx_layout_fail(const char *message)
{
    fprintf(stderr,"DPDKRF_UE_ALIGNED_TX_LAYOUT incompatible: %s\n",message);
    abort();
}

/* Before worker creation. The supplier assigns actual delay after creation;
 * the first actual OAI write checks it, rather than trusting startup print0.
 */
static inline void dpdkrf_ue_tx_layout_configure(int tx,int rx,int rate,int attl,
                                               unsigned frame,unsigned packet)
{
    const char *v=getenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
    dpdkrf_ue_aligned_tx_enabled=v && !strcmp(v,"1");
    if(!dpdkrf_ue_aligned_tx_enabled) return;
    if(tx!=1 || rx!=1 || rate!=1 || attl!=0 || frame!=UE_TX_LAYOUT_FRAME ||
       packet!=UE_TX_LAYOUT_PACKET)
        dpdkrf_ue_tx_layout_fail("requires SISO1, rate1, attl0, frame1228800, packet960");
    printf("DPDKRF_UE_ALIGNED_TX_LAYOUT enabled=1 expected_delay_samples=1473 "
           "writer_minus_delay=1 packet_plus_delay=0 original_write_admission=1\n");
}

/* This is deliberately AFTER original timestamp/bounds acceptance. Accepting
 * negative/one-frame-overdue timestamps would be a separate experiment.
 * Original offset==F aliases ring0; normalize it before shifting coordinates.
 */
static inline int dpdkrf_ue_tx_layout_writer_offset(int accepted_offset,int count,
                                                  int cc,int delay)
{
    if(!dpdkrf_ue_aligned_tx_enabled) return accepted_offset;
    if(accepted_offset<0 || (unsigned)accepted_offset>UE_TX_LAYOUT_FRAME ||
       count<=0 || (unsigned)count>UE_TX_LAYOUT_FRAME || cc!=1 || delay!=UE_TX_LAYOUT_DELAY)
        dpdkrf_ue_tx_layout_fail("actual write violates accepted layout/delay1473");
    return (int)(((unsigned)accepted_offset+UE_TX_LAYOUT_FRAME-(unsigned)delay)%UE_TX_LAYOUT_FRAME);
}

/* Aligned read never crosses F: F is an exact multiple of960. Payload pack and
 * the existing post-pack memset remain unchanged. No TX generation hook exists
 * yet; future hooks must tag actual writer offset and expect OAI time t+1473.
 */
static inline int dpdkrf_ue_tx_layout_packet_offset(uint64_t q,int packet,int packets,int frame)
{
    if(packet!=(int)UE_TX_LAYOUT_PACKET || packets!=(int)UE_TX_LAYOUT_PACKETS ||
       frame!=(int)UE_TX_LAYOUT_FRAME)
        dpdkrf_ue_tx_layout_fail("packet layout changed");
    return (int)((q%UE_TX_LAYOUT_PACKETS)*UE_TX_LAYOUT_PACKET);
}
#endif
