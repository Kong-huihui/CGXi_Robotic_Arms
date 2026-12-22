"""Generate the single-TU physical-resource duplicate fix; never installs or starts RF."""
from pathlib import Path
import difflib,hashlib,json
A=Path(__file__).resolve().parent
R=A.parents[2]
D=A/'dci_fix';D.mkdir(exist_ok=True)
src=R/'private_snapshots/ul50_20261119/dci/dci_nr.c'
old=src.read_text();new=old
helper='''/* A decoded PDCCH occupies physical resources, not every candidate with the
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

'''
anchor='static void nr_dci_decoding_procedure('
assert new.count(anchor)==1
new=new.replace(anchor,helper+anchor,1)
new=new.replace('fapi_nr_dci_indication_t *dci_ind)\n{','''fapi_nr_dci_indication_t *dci_ind,
                                      const fapi_nr_dl_config_dci_dl_pdu_rel15_t **decoded_config,
                                      uint8_t *decoded_symbol,
                                      uint8_t start_symbol)
{''',1)
start=new.index('  // if DCI for SIB we');end=new.index('  for (int j =',start)
new=new[:start]+new[end:]
start=new.index('      // skip this candidate');end=new.index('      uint64_t dci_estimation',start)
new=new[:start]+'''      int dci_length = rel15->dci_length_options[k];
      bool occupied = false;
      for (int ind = 0; ind < dci_ind->number_of_dcis; ind++) {
        const fapi_nr_dci_indication_pdu_t *previous = &dci_ind->dci_list[ind];
        if (nr_dci_candidate_overlaps(rel15, start_symbol, CCEind, L,
                                      decoded_config[ind], decoded_symbol[ind],
                                      previous->n_CCE, previous->N_CCE)) {
          occupied = true;
          break;
        }
      }
      if (occupied)
        continue;

'''+new[end:]
anchor='        dci_ind->number_of_dcis++;'
assert new.count(anchor)==1
new=new.replace(anchor,'''        decoded_config[dci_ind->number_of_dcis] = rel15;
        decoded_symbol[dci_ind->number_of_dcis] = start_symbol;
'''+anchor,1)
anchor='  fapi_nr_dci_indication_t dci_ind = {.SFN = proc->frame_rx, .slot = proc->nr_slot_rx};'
assert new.count(anchor)==1
new=new.replace(anchor,anchor+'''
  const fapi_nr_dl_config_dci_dl_pdu_rel15_t *decoded_config[sizeofArray(dci_ind.dci_list)] = {0};
  uint8_t decoded_symbol[sizeofArray(dci_ind.dci_list)] = {0};''',1)
new=new.replace('unused_start_symb','start_symb')
new=new.replace('nr_dci_decoding_procedure(proc, pdcch_e_rx, rel15, &dci_ind);','nr_dci_decoding_procedure(proc, pdcch_e_rx, rel15, &dci_ind, decoded_config, decoded_symbol, start_symb[m]);',1)
assert old.count('if (crc == n_rnti)')==new.count('if (crc == n_rnti)')==1
assert old.count('polar_decoder_int16(')==new.count('polar_decoder_int16(')==1
assert 'rel15->number_of_candidates' in new
(D/'dci_nr.c').write_text(new,encoding='utf-8',newline='\n')
(D/'physical-resource-dedup.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/openair1/PHY/NR_UE_TRANSPORT/dci_nr.c',tofile='b/openair1/PHY/NR_UE_TRANSPORT/dci_nr.c')),encoding='utf-8',newline='\n')
test='''#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
typedef struct { uint8_t frequency_domain_resource[6]; uint32_t rb_offset;
 uint8_t duration,CceRegMappingType,RegBundleSize,InterleaverSize,ShiftIndex;
 uint16_t pdcch_dmrs_scrambling_id,scrambling_rnti; } fapi_nr_coreset_t;
typedef struct { uint16_t BWPStart; fapi_nr_coreset_t coreset; } fapi_nr_dl_config_dci_dl_pdu_rel15_t;
'''+helper+'''int main(void) {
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
'''
(D/'test_duplicate.c').write_text(test,newline='\n')
meta={'source_before_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'source_candidate_sha256':hashlib.sha256((D/'dci_nr.c').read_bytes()).hexdigest(),'CRC_unchanged':True,'configured_candidates_unchanged':True,'RF_started':False}
(D/'source-plan.json').write_text(json.dumps(meta,indent=2)+'\n');print(json.dumps(meta))
