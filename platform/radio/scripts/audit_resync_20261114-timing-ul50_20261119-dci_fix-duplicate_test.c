#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
typedef struct { uint8_t frequency_domain_resource[6]; uint32_t rb_offset;
 uint8_t duration,CceRegMappingType,RegBundleSize,InterleaverSize,ShiftIndex;
 uint16_t pdcch_dmrs_scrambling_id,scrambling_rnti; } fapi_nr_coreset_t;
typedef struct { uint16_t BWPStart; fapi_nr_coreset_t coreset; } fapi_nr_dl_config_dci_dl_pdu_rel15_t;
/* A decoded PDCCH occupies physical resources, not every candidate with the
 * same RNTI and payload length. In particular TDD may schedule distinct future
 * UL slots from distinct candidates in the same DL slot. Keep all configured
 * candidates and the original polar CRC test; suppress overlapping resources
 * only within the same CORESET mapping and actual monitoring occasion. */
static bool nr_dci_candidate_overlaps(const fapi_nr_dl_config_dci_dl_pdu_rel15_t *a,
                                      uint8_t a_symbol, int a_cce, int a_l,
                                      const fapi_nr_dl_config_dci_dl_pdu_rel15_t *b,
                                      uint8_t b_symbol, int b_cce, int b_l)
{
  if (a_symbol != b_symbol || a_cce >= b_cce + b_l || b_cce >= a_cce + a_l)
    return false;
  const fapi_nr_coreset_t *x = &a->coreset, *y = &b->coreset;
  return a->BWPStart + x->rb_offset == b->BWPStart + y->rb_offset
      && memcmp(x->frequency_domain_resource, y->frequency_domain_resource,
                sizeof(x->frequency_domain_resource)) == 0
      && x->duration == y->duration && x->CceRegMappingType == y->CceRegMappingType
      && x->RegBundleSize == y->RegBundleSize && x->InterleaverSize == y->InterleaverSize
      && x->ShiftIndex == y->ShiftIndex
      && x->pdcch_dmrs_scrambling_id == y->pdcch_dmrs_scrambling_id
      && x->scrambling_rnti == y->scrambling_rnti;
}

int main(void) {
 fapi_nr_dl_config_dci_dl_pdu_rel15_t a={.BWPStart=0,.coreset={.duration=2,.RegBundleSize=6}}, b=a;
 assert(nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 assert(nr_dci_candidate_overlaps(&a,0,0,4,&b,0,2,2));
 assert(nr_dci_candidate_overlaps(&a,0,2,2,&b,0,0,4));
 assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,2,2));
 assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,4,0,2));
 b.BWPStart=6; assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 b=a;b.coreset.frequency_domain_resource[0]=1;assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 b=a;b.coreset.duration=1;assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 b=a;b.coreset.ShiftIndex=1;assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 b=a;b.coreset.scrambling_rnti=42;assert(!nr_dci_candidate_overlaps(&a,0,0,2,&b,0,0,2));
 puts("10 physical-resource duplicate checks passed");return 0;
}
