"""Conservative basic per-UE DCIs per slot, independent of available candidates."""
from pathlib import Path
import json,hashlib,difflib
A=Path(__file__).resolve().parent;ROOT=A.parents[2];D=A/'gnb_dci_budget';D.mkdir(exist_ok=True)
source=ROOT/'private_snapshots/ul50_20261119/gnb_dci/gNB_scheduler_ulsch.c';old=source.read_text();new=old
helper='''/* Count already committed UL grants for this UE in the current DL slot.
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

'''
anchor='void nr_ulsch_preprocessor(gNB_MAC_INST *nr_mac, post_process_pusch_t *pp_pusch)'
assert new.count(anchor)==1;new=new.replace(anchor,helper+anchor,1)
anchor='    if (n_cand == 0 && !last_dl)'
assert new.count(anchor)==1
new=new.replace(anchor,'''    const unsigned ul_dci_budget = fs->frame_type == TDD ? 2 : 1;
    int budget_eligible = 0;
    for (int i = 0; i < n_cand; i++) {
      if (nr_ul_slot_dci_count(pp_pusch, candidates[i].UE->rnti) < ul_dci_budget)
        candidates[budget_eligible++] = candidates[i];
    }
    /* No further grant is legal for the current candidates in this slot.
     * Leave ul_next for the next DL slot instead of consuming future slots. */
    if (n_cand > 0 && budget_eligible == 0)
      break;
    n_cand = budget_eligible;
'''+anchor,1)
(D/'gNB_scheduler_ulsch.c').write_text(new,newline='\n')
(D/'per-ue-dci-budget.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c',tofile='b/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c')),newline='\n')
test='''#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#define sizeofArray(a) (sizeof(a)/sizeof((a)[0]))
typedef uint16_t rnti_t;
typedef struct {uint16_t RNTI;} dci_t;
typedef struct {uint16_t numDlDci; dci_t dci_pdu[10];} nfapi_nr_dl_tti_pdcch_pdu_rel15_t;
typedef struct {nfapi_nr_dl_tti_pdcch_pdu_rel15_t *pdcch_pdu_coreset[3];} post_process_pusch_t;
'''+helper+'''int main(void) {
 post_process_pusch_t pp={0};assert(nr_ul_slot_dci_count(&pp,1)==0);
 nfapi_nr_dl_tti_pdcch_pdu_rel15_t a={.numDlDci=2,.dci_pdu={{1},{2}}};
 pp.pdcch_pdu_coreset[0]=&a;assert(nr_ul_slot_dci_count(&pp,1)==1);assert(nr_ul_slot_dci_count(&pp,3)==0);
 nfapi_nr_dl_tti_pdcch_pdu_rel15_t b={.numDlDci=1,.dci_pdu={{1}}};pp.pdcch_pdu_coreset[2]=&b;
 assert(nr_ul_slot_dci_count(&pp,1)==2);assert(nr_ul_slot_dci_count(&pp,2)==1);
 assert(!(nr_ul_slot_dci_count(&pp,1)<2));assert(nr_ul_slot_dci_count(&pp,2)<2);
 assert(!(nr_ul_slot_dci_count(&pp,2)<1));puts("8 per-UE across-CORESET budget checks passed");return 0;
}
'''
(D/'budget_test.c').write_text(test,newline='\n')
plan={'source_before_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'source_candidate_sha256':hashlib.sha256((D/'gNB_scheduler_ulsch.c').read_bytes()).hexdigest(),'CRC_unchanged':True,'per_UE_UL_DCI_budget':{'TDD':2,'FDD':1},'RF_started':False}
(D/'source-plan.json').write_text(json.dumps(plan,indent=2)+'\n',newline='\n')
# Reuse the audited one-object exact-baseline builder with only target substitutions.
s=(A/'dci_fix/build_isolated.py').read_text().replace('/home/kong/','/home/yuzhuo/').replace('46099b95669dcd506dd0e7b7ef919057428b673394512afe8fc4fc8c00151234','c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43').replace('openair1/PHY/NR_UE_TRANSPORT/dci_nr.c','openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c')
lo=s.index("F=R/");hi=s.index('def sha',lo)
s=s[:lo]+"OVERRIDES={'libL2_NR.a':(R/'private/gnb-ul-outcome-20261116T082042/stage/libL2_NR.a','9f94abc4cbd4a28fb4f9f7e490b5a128c55061240f1a36e436a29e6aa4a02afe')}\n"+s[hi:]
s=s.replace('nr-uesoftmodem','nr-softmodem').replace("('nr-softmodem','nr-softmodem')","('nr-uesoftmodem','nr-softmodem')")
s=s.replace('dci_nr.c','gNB_scheduler_ulsch.c').replace('libPHY_NR_UE.a','libL2_NR.a').replace('test_duplicate.c','budget_test.c')
s=s.replace("ca=shlex.split(compile_lines[0]);assert ca[0]=='/usr/bin/cc'","ca=shlex.split(compile_lines[0]);assert ca[:2]==['/usr/bin/ccache','/usr/bin/cc'];ca=ca[1:]")
(D/'build_isolated.py').write_text(s,newline='\n')
s=(A/'dci_fix/run_build.py').read_text().replace("'ue'","'gnb'").replace('/home/kong/','/home/yuzhuo/').replace('dci-resource-dedup-20261119','gnb-dci-budget-20261119').replace('dci_nr.c','gNB_scheduler_ulsch.c').replace('test_duplicate.c','budget_test.c')
(D/'run_build.py').write_text(s,newline='\n');print(json.dumps(plan))
