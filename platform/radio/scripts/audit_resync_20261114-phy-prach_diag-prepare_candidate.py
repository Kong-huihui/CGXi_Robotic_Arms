"""Generate local-only, default-off PRACH cold evidence patch; no deployment."""
import difflib
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GUARD = ROOT / 'audit_resync_20261114/timing/deployed-manifest.json'
SOURCES = {
    'openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c': ROOT/'audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c',
    'openair1/PHY/NR_UE_TRANSPORT/nr_prach.c': ROOT/'audit_resync_20261114/timing/source/ue/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c',
}

MAC_ANCHOR = '      pdu->prach_config_pdu.prach_tx_power = get_prach_tx_power(mac);\n'
MAC_ADD = r'''      /* Read existing values under the existing MAC scheduler lock. */
      static atomic_uint prach_diag_mac_count;
      unsigned prach_diag_event = oai_prach_diag_take(&prach_diag_mac_count);
      if (prach_diag_event) {
        LOG_I(NR_MAC,
              "PRACH_DIAG_MAC event=%u frame=%u slot=%u ue=%d preamble=%u symbol=%u "
              "selected_ssb=%d mac_rsrp_dbm=%d reference_dbm=%d target_dbm=%d pcmax_dbm=%d "
              "ramp_count=%u ramp_step_db=%u pdu_power=%d\n",
              prach_diag_event, (unsigned)frameP, (unsigned)slotP, mac->ue_id,
              (unsigned)pdu->prach_config_pdu.ra_PreambleIndex,
              (unsigned)pdu->prach_config_pdu.prach_start_symbol,
              (int)mac->mib_ssb, mac->ssb_measurements[mac->mib_ssb].ssb_rsrp_dBm,
              (int)mac->phy_config.config_req.ssb_config.ss_pbch_power,
              ra->prach_resources.ra_preamble_rx_target_power, ra->prach_resources.Pc_max,
              (unsigned)ra->prach_resources.preamble_power_ramping_cnt,
              (unsigned)ra->prach_resources.preamble_power_ramping_step,
              (int)pdu->prach_config_pdu.prach_tx_power);
      }
'''
PHY_ANCHOR = '  return signal_energy((int *)prach, 256);\n'
PHY_REPLACE = r'''  const int32_t prach_energy_first256 = signal_energy((int *)prach, 256);
  static atomic_uint prach_diag_phy_count;
  const unsigned prach_diag_event = oai_prach_diag_take(&prach_diag_phy_count);
  if (prach_diag_event) {
    const oai_prach_diag_window window = oai_prach_diag_first256((const int16_t *)prach, (unsigned)dftlen);
    LOG_I(PHY,
          "PRACH_DIAG_PHY event=%u frame=%d slot=%u ue=%d preamble=%d symbol=%d "
          "pdu_power=%d actual_amp=%d nzc=%d dftlen=%d ncp=%d prach_start=%d waveform_samples=%td "
          "window_components=%u window_nonzero=%u window_peak=%u window_sumsq=%llu existing_energy256=%d\n",
          prach_diag_event, frame, (unsigned)slot, ue->Mod_id, preamble_index, prachStartSymbol,
          (int)prach_pdu->prach_tx_power, (int)amp, N_ZC, dftlen, Ncp, prach_start,
          out - (txData[0] + prach_start), window.components, window.nonzero_components,
          window.peak_component, (unsigned long long)window.sum_squared_components, prach_energy_first256);
  }
  return prach_energy_first256;
'''

def sha(data): return hashlib.sha256(data).hexdigest()

def main():
    guard = json.loads(GUARD.read_text())['source_hashes']
    diffs=[]; proof={}
    for relative, baseline in SOURCES.items():
        raw=baseline.read_bytes()
        assert sha(raw)==guard[relative], (relative,sha(raw),guard[relative])
        original=raw.decode().replace('\r\n','\n')
        changed=original.replace('#include ', '#include "common/utils/oai_prach_diag.h"\n#include ',1)
        anchor=MAC_ANCHOR if relative.endswith('nr_ue_scheduler.c') else PHY_ANCHOR
        assert changed.count(anchor)==1,relative
        changed=changed.replace(anchor,anchor+MAC_ADD if relative.endswith('nr_ue_scheduler.c') else PHY_REPLACE)
        target=HERE/'private/preview'/relative; target.parent.mkdir(parents=True,exist_ok=True);target.write_text(changed,encoding='utf-8',newline='\n')
        diffs.extend(difflib.unified_diff(original.splitlines(True),changed.splitlines(True),fromfile='a/'+relative,tofile='b/'+relative))
        proof[relative]={'baseline_sha256':sha(raw),'baseline_matches_actual_ue_sourceguard':True,'candidate_lf_sha256':sha(changed.encode())}
    header=(HERE/'oai_prach_diag.h').read_text().replace('\r\n','\n')
    diffs.extend(difflib.unified_diff([],header.splitlines(True),fromfile='/dev/null',tofile='b/common/utils/oai_prach_diag.h'))
    patch=''.join(diffs);(HERE/'prach-cold-diag.patch').write_text(patch,encoding='utf-8',newline='\n')
    design={
      'status':'local source candidate only; not compiled into production, not installed, no RF',
      'default':'OFF; only exact DPDKRF_PRACH_DIAGNOSTICS=1 enables logs',
      'sources':proof,'header_sha256':sha(header.encode()),'patch_sha256':sha(patch.encode()),
      'bounds':{'max_mac_logs':16,'max_phy_logs':16,'extra_waveform_scan_complex_samples_per_phy_event':256,'max_extra_components_read_per_process':8192,'data_changes':False,'new_shared_ABI':False,'extra_threads':0},
      'matching':'Join MAC/PHY by frame+slot+UE+preamble+symbol, event counters are independently bounded and must not be assumed a shared sequence.',
      'units':'MAC fields ending dbm follow existing metadata semantics; pdu_power and actual_amp are the actual same signed integer crossing the current API. No conversion applied by diagnostic.',
      'scope':'window_peak/sumsq/nonzero describe only first <=256 useful pre-CP PRACH samples. Existing signal_energy is returned unchanged, may be DC-corrected/integer-scaled; do not call it whole-waveform calibrated power. Vendor captures lower writer/NIC separately.',
      'untested':'Full real-header TU compilation and production git-apply check remain required before deployment.'}
    (HERE/'candidate-manifest.json').write_text(json.dumps(design,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(design,indent=2))

if __name__=='__main__':main()
