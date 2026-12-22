#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#define sizeofArray(a) (sizeof(a)/sizeof((a)[0]))
typedef uint16_t rnti_t;
typedef struct {uint16_t RNTI;} dci_t;
typedef struct {uint16_t numDlDci; dci_t dci_pdu[10];} nfapi_nr_dl_tti_pdcch_pdu_rel15_t;
typedef struct {nfapi_nr_dl_tti_pdcch_pdu_rel15_t *pdcch_pdu_coreset[3];} post_process_pusch_t;
/* Count already committed UL grants for this UE in the current DL slot.
 * Candidate capacity must not implicitly determine UE processing capability.
 * Use the basic single-cell budget: two UL DCIs for TDD, one for FDD.
 * This is deliberately conservative for UEs with optional higher capability. */
static unsigned nr_ul_slot_dci_count(const post_process_pusch_t *pp, rnti_t rnti)
{
  unsigned count = 0;
  for (unsigned c = 0; c < sizeofArray(pp->pdcch_pdu_coreset); c++) {
    const nfapi_nr_dl_tti_pdcch_pdu_rel15_t *pdcch = pp->pdcch_pdu_coreset[c];
    if (pdcch)
      for (unsigned d = 0; d < pdcch->numDlDci; d++)
        count += pdcch->dci_pdu[d].RNTI == rnti;
  }
  return count;
}

int main(void) {
 post_process_pusch_t pp={0};assert(nr_ul_slot_dci_count(&pp,1)==0);
 nfapi_nr_dl_tti_pdcch_pdu_rel15_t a={.numDlDci=2,.dci_pdu={{1},{2}}};
 pp.pdcch_pdu_coreset[0]=&a;assert(nr_ul_slot_dci_count(&pp,1)==1);assert(nr_ul_slot_dci_count(&pp,3)==0);
 nfapi_nr_dl_tti_pdcch_pdu_rel15_t b={.numDlDci=1,.dci_pdu={{1}}};pp.pdcch_pdu_coreset[2]=&b;
 assert(nr_ul_slot_dci_count(&pp,1)==2);assert(nr_ul_slot_dci_count(&pp,2)==1);
 assert(!(nr_ul_slot_dci_count(&pp,1)<2));assert(nr_ul_slot_dci_count(&pp,2)<2);
 assert(!(nr_ul_slot_dci_count(&pp,2)<1));puts("8 per-UE across-CORESET budget checks passed");return 0;
}
