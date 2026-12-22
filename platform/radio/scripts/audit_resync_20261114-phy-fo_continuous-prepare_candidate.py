"""Default-OFF, private preview only. No production edits or remote access."""
from pathlib import Path
import difflib, hashlib, json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / 'audit_timing/cfo_runtime_review/source/openair1/PHY/nr_phy_common/src/nr_phy_common.c'
GET = ROOT / 'audit_resync_20261114/phy/prach_replay/private/source/openair1/PHY/TOOLS/get_sin_cos.c'
HEADER = '''#ifndef OAI_FO_PHASE_CONTINUOUS_H
#define OAI_FO_PHASE_CONTINUOUS_H
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

/* Explicit experiment. This changes the digital oscillator only, never its
 * estimated frequency, timestamps, gains, CRC or scheduling decisions. */
static inline int oai_fo_phase_continuous_enabled(void)
{
  static atomic_int cached_mode = ATOMIC_VAR_INIT(-1);
  int mode = atomic_load_explicit(&cached_mode, memory_order_acquire);
  if (mode >= 0)
    return mode;
  const char *s = getenv("OAI_FO_PHASE_CONTINUOUS");
  const int value = !s || !*s || !strcmp(s, "0") ? 0 : !strcmp(s, "1") ? 1 : -1;
  AssertFatal(value >= 0, "OAI_FO_PHASE_CONTINUOUS must be unset, 0 or 1\\n");
  int expected = -1;
  if (atomic_compare_exchange_strong_explicit(&cached_mode, &expected, value,
                                               memory_order_acq_rel, memory_order_acquire)) {
    if (value)
      fprintf(stderr, "FO_PHASE_CONTINUOUS_INIT mode=1 chunk=128 lut_phases=512 immutable_base=1 timestamp_api_unchanged=1\\n");
    return value;
  }
  return expected;
}
#endif
'''
ON = '''  if (oai_fo_phase_continuous_enabled()) {
    /* Keep the original first-chunk phase reference and Q14 lookup table.
     * Reconstruct each later chunk from an immutable base and cumulative
     * unquantized phase. Quantizing the increment once per chunk (legacy)
     * instead creates 1875 Hz frequency steps at 122.88 Msps.
     * This bounds LUT error instead of accumulating its frequency error. */
    const double block_phase_inc = CHUNK * phase_inc;
    double block_phase = 0.0;
    c16_t base_rot[CHUNK] __attribute__((aligned(32)));
    memcpy(base_rot, rot, sizeof(base_rot));
    while (size > CHUNK) {
      mult_complex_vectors(rxdata_in, rot, rxdata_out, CHUNK, 14);
      rxdata_in += CHUNK;
      rxdata_out += CHUNK;
      size -= CHUNK;
      block_phase += block_phase_inc;
      block_phase -= (int)block_phase;
      const c16_t block_rot = get_sin_cos(block_phase);
      rotate_cpx_vector(base_rot, block_rot, rot, CHUNK, 14);
    }
    mult_complex_vectors(rxdata_in, rot, rxdata_out, size, 14);
    return;
  }
'''

def extract(text, name):
    start = text.index('void ' + name + '(')
    brace = text.index('{', start)
    depth = 1; end = brace + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}'); end += 1
    return text[start:end]

def main():
    HERE.mkdir(exist_ok=True)
    source = SRC.read_text(encoding='utf-8')
    anchor = '  const c16_t rot_vec = get_sin_cos(CHUNK * phase_inc);'
    assert source.count(anchor) == 1
    after = source.replace(anchor, ON + anchor)
    after = '#include "common/utils/oai_fo_phase_continuous.h"\n' + after if False else after
    # Keep AssertFatal and stdio declarations visible before our helper.
    function_start = after.index('void nr_fo_compensation(')
    after = after[:function_start] + '#include "common/utils/oai_fo_phase_continuous.h"\n\n' + after[function_start:]
    preview = HERE / 'private/preview/openair1/PHY/nr_phy_common/src/nr_phy_common.c'
    preview.parent.mkdir(parents=True, exist_ok=True)
    preview.write_text(after, encoding='utf-8', newline='\n')
    (HERE/'oai_fo_phase_continuous.h').write_text(HEADER, encoding='utf-8', newline='\n')
    target='openair1/PHY/nr_phy_common/src/nr_phy_common.c'
    patch=''.join(difflib.unified_diff(source.splitlines(True),after.splitlines(True),fromfile='a/'+target,tofile='b/'+target))
    patch+=''.join(difflib.unified_diff([],HEADER.splitlines(True),fromfile='/dev/null',tofile='b/common/utils/oai_fo_phase_continuous.h'))
    (HERE/'fo-phase-continuous.patch').write_text(patch, encoding='utf-8', newline='\n')
    private = HERE / 'private'; private.mkdir(exist_ok=True)
    old = extract(source, 'nr_fo_compensation').replace('void nr_fo_compensation(', 'void legacy_fo(')
    new = extract(after, 'nr_fo_compensation').replace('void nr_fo_compensation(', 'void candidate_fo(')
    (private/'functions.inc').write_text(old+'\n'+new+'\n', encoding='utf-8', newline='\n')
    (private/'get_sin_cos.c').write_text(GET.read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
    manifest={'baseline_source':str(SRC.relative_to(ROOT)), 'baseline_source_sha256':sha(SRC),'candidate_source_sha256':sha(preview),
      'header_sha256':sha(HERE/'oai_fo_phase_continuous.h'),'patch_sha256':sha(HERE/'fo-phase-continuous.patch'),
      'get_sin_cos_sha256':sha(GET),'default':'OFF (unset/empty/0), original algorithm unchanged',
      'ON':'1 only; immutable first-chunk Q14 reference, cumulative double block phase, no inter-call/shared oscillator state',
      'not_changed':['function ABI','int sample_offset narrowing','input CFO/PI estimator','initial-sync separate sin/cos function','timestamps','gains','CRC/HARQ'],
      'production_modified':False,'RF_started':False,'validation':'pending standalone actual-header SIMD fixtures'}
    (HERE/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(manifest,indent=2))
if __name__ == '__main__':main()
