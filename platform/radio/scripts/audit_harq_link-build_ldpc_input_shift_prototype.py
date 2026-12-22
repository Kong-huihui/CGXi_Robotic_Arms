"""Prepare a reversible default-zero numeric experiment, never deploy or run RF."""
import difflib,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).resolve().parent/'ldpc_input_shift';OUT.mkdir(exist_ok=True)
NAME='openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_decoder.c'
before=(ROOT/'audit_timing/ue/ran'/NAME).read_text()
def once(text,old,new):
 assert text.count(old)==1,(old[:80],text.count(old));return text.replace(old,new,1)
after=once(before,'#include <stdint.h>\n','#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\n')
after=once(after,'typedef struct nrLDPC_decoding_parameters_s {','''/* Set only by library init before decoding work; copied into private CB tasks.
 * This changes numeric confidence, not the HARQ soft-combine cache or protocol.
 */
static uint8_t oai_ldpc_input_shift;

typedef struct nrLDPC_decoding_parameters_s {''')
after=once(after,'  int r;\n  uint8_t Qm;','  int r;\n  uint8_t Qm;\n  uint8_t input_shift; /* Private task configuration, not a public interface field. */')
old_loop='''  for (int i = 0, j = 0; j < ((Kc * rdata->Z) >> 4) + 1; i += 2, j++) {
    pl[j] = simde_mm_packs_epi16(pv[i], pv[i + 1]);
  }'''
shift_loop='''  if (rdata->input_shift == 1) {
    /* Arithmetic right shift rounds negative odd values toward minus infinity.
     * Only the task-private z copy is read. The successful rate-unmatch path
     * above is required to reach this point; d and HARQ history are unchanged.
     * Puncture zero remains0; filler memset(127) is int16 0x7f7f, and both
     * shifted and unshifted filler saturate to the same int8 +127.
     */
    for (int i = 0, j = 0; j < ((Kc * rdata->Z) >> 4) + 1; i += 2, j++) {
      pl[j] = simde_mm_packs_epi16(simde_mm_srai_epi16(pv[i], 1), simde_mm_srai_epi16(pv[i + 1], 1));
    }
  } else {
'''+''.join('  '+line+'\n' for line in old_loop.splitlines())+'''  }'''
after=once(after,old_loop,shift_loop)
after=once(after,'    rdata->Qm = nrLDPC_TB_decoding_parameters->Qm;','    rdata->Qm = nrLDPC_TB_decoding_parameters->Qm;\n    rdata->input_shift = oai_ldpc_input_shift;')
after=once(after,'''int32_t nrLDPC_coding_init(void)
{
  return 0;
}''','''int32_t nrLDPC_coding_init(void)
{
  const char *shift = getenv("DPDKRF_LDPC_INPUT_SHIFT");
  oai_ldpc_input_shift = 0;
  if (shift && strcmp(shift, "0") && strcmp(shift, "1")) {
    LOG_E(PHY, "LDPC_INPUT_QUANT invalid_shift: expected exact0or1\\n");
    return -1;
  }
  if (shift && !strcmp(shift, "1"))
    oai_ldpc_input_shift = 1;
  LOG_I(PHY, "LDPC_INPUT_QUANT shift=%u rm_scope=successful task_private=1 negative_rounding=floor filler127=preserved puncture0=preserved\\n",
        (unsigned)oai_ldpc_input_shift);
  return 0;
}''')
for kind,text in (('baseline',before),('preview',after)):
 dest=OUT/kind/NAME;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(text,newline='\n')
patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+NAME,'b/'+NAME,n=4))
(OUT/'ldpc-input-shift.patch').write_text(patch,newline='\n')
(OUT/'original-pack-loop.c.txt').write_text(old_loop+'\n')
(OUT/'candidate-pack-branch.c.txt').write_text(shift_loop+'\n')
report={'status':'Local prototype only. No modem library built, installed, or RF executed.',
 'file':NAME,'before_sha256':hashlib.sha256(before.encode()).hexdigest(),'after_sha256':hashlib.sha256(after.encode()).hexdigest(),'patch_sha256':hashlib.sha256(patch.encode()).hexdigest(),
 'switch':'DPDKRF_LDPC_INPUT_SHIFT exact0or1, cached in nrLDPC_coding_init; absent=0. Invalid value logs once and returns-1. A future launcher must explicitly verify startup shift and mapped library SHA before measuring.',
 'scope':'One private uint8 task field. Final z→int8 loop only; no public TB ABI, codeblock dimensions, HARQ d cache, rate-match/deinterleave, CRC, iteration limit, or abort logic changed.',
 'semantics':'shift1 applies signed arithmetic right shift before signed8 saturation. Negative odd inputs floor (−1→−1,−3→−2), positive odd truncate (+1→0). It is a new numeric experiment, not supplier restoration.',
 'filler_puncture':'Existing int16 filler is0x7f7f via byte memset127. After shift1 it still saturates+127. Leading2Z punctures remain0. No extra filler masking pass is required.',
 'freshness':'Only reached after this task returns successfully from rate-unmatch. No statistics are emitted and no claim that every d word was freshly observed is made. Existing HARQ accumulated history and Ncb tail semantics are not modified; input reads/padding are exactly those of original pack loop.',
 'diagnostics':'Deferred: no per-CB log, buffer scan, new collector, or sampling selection. Hence compatible with existing HARQ stride31 without extra event overhead. A future probe must explicitly carry per-task rm_done/Ncb and use async bounded reporting.',
 'default_zero':'Original pack loop retained verbatim inside else. One per-CB branch/private-field assignment and init-only status remain; exact timing equivalence is not claimed.',
 'build_if_authorized':'Apply only to owned UE isolated source after SHA guard; full nr-uesoftmodem target may not force runtime plugin target. Build recorded actual ldpc runtime target explicitly and complete UE target, preserving all other library/AMP/pipeline/config hashes and original libldpc.so backup. No current authorization to deploy.',
 'provenance':'Cached current UE decoder source; actual source SHA must be checked before deployment. Small syntax/ASAN tests run from temporary independent files only.'}
(OUT/'design.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:report[k]for k in ('before_sha256','after_sha256','patch_sha256')},indent=2))
