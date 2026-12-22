"""Prepare an isolated default-OFF synchronization-private IQ candidate. No SSH."""
from pathlib import Path
import difflib, hashlib, json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT / 'audit_resync_20261114/phy/sync_replay/ue-source/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'
EXPECTED = '38c6021ed0faf4f9b2d30579516e424e98c22302aef129214de9c70fe49a1297'

def prepare():
    raw = BASE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED
    old = raw.decode()
    include = '#include "nr-uesoftmodem.h"\n'
    assert old.count(include) == 1
    new = old.replace(include, include + '#include "oai_sync_private_iq.h"\n')
    anchor = '  // Perform SSB scanning in parallel. One GSCN per thread.\n'
    assert new.count(anchor) == 1
    code = '''  /* Explicit fixed-point scale experiment on the private sync copy only.
   * Both desired signal and noise are scaled; this is not an SNR gain.
   * Every reacquisition repeats the copy, with no persistent gain state. */
  const char *sync_iq_option = getenv("DPDKRF_UE_SYNC_IQ_GAIN");
  const bool sync_private_iq_x2 = sync_iq_option != NULL;
  if (sync_private_iq_x2) {
    AssertFatal(strcmp(sync_iq_option, "2") == 0, "DPDKRF_UE_SYNC_IQ_GAIN must be absent or exactly 2\\n");
    const char *rx_shift = getenv("DPDKRF_RX_SHIFT");
    const char *reliable = getenv("DPDKRF_UE_CTRL_RELIABLE");
    AssertFatal(rx_shift && strcmp(rx_shift, "1") == 0 && reliable && strcmp(reliable, "1") == 0
                    && !getenv("DPDKRF_RX_HEADROOM") && !getenv("DPDKRF_RX_AFTER_TUNE_SHIFT")
                    && get_nrUE_params()->cont_fo_comp == 1 && ue->UE_fo_compensation
                    && ue->sl_mode == 0 && fp->nb_antennas_rx == 1 && n_frames == 2 && numGscn == 1,
                "Sync-private IQ x2 requires registered software FO, fixed RX1, reliable SISO and two-frame single-GSCN search\\n");
  }

'''
    new = new.replace(anchor, code + anchor)
    copy = '      memcpy(ssbInfo->rxdata[ant], ue->common_vars.rxdata[ant], sizeof(c16_t) * fp->samples_per_frame * n_frames);\n'
    assert new.count(copy) == 1
    boost = '''      if (sync_private_iq_x2) {
        const size_t search_samples = (size_t)fp->samples_per_frame * n_frames;
        const oai_sync_private_iq_stats stats = oai_sync_private_iq_x2(ssbInfo->rxdata[ant], search_samples);
        LOG_I(PHY,
              "DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=%zu clipped_components=%zu "
              "components=%zu input_rx_shift=1 effective_shift=2 peak_input=%d peak_output=%d antenna=%d gscn=%d\\n",
              stats.complex_samples, stats.clipped_components, stats.component_samples,
              stats.peak_input, stats.peak_output, ant, s);
      }
'''
    new = new.replace(copy, copy + boost)
    (HERE/'nr_initial_sync.c').write_text(new, encoding='utf-8', newline='\n')
    patch = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                       fromfile='a/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c',
                                       tofile='b/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'))
    (HERE/'sync-private-iq.patch').write_text(patch, encoding='utf-8', newline='\n')
    m = {'source_before_sha256': EXPECTED, 'source_candidate_sha256': hashlib.sha256(new.encode()).hexdigest(),
         'default': 'OFF when env absent', 'production_changes': False,
         'assets': {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in
                    ['nr_initial_sync.c','oai_sync_private_iq.h','scale_fixture.c','sync-private-iq.patch']},
         'scope': 'PSS, SSS and PBCH consume the same boosted private copy; business RX remains fixed1; no SNR or PBCH success claim.'}
    (HERE/'candidate-manifest.json').write_text(json.dumps(m, indent=2)+'\n', encoding='utf-8', newline='\n')
    return m

if __name__ == '__main__':
    print(json.dumps(prepare(), indent=2))
