"""Default-off bounded sync diagnostics; raw IQ stays in the private run directory."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran'
p=r/'openair1/PHY/NR_UE_TRANSPORT/pss_nr.c'
s=p.read_text();assert 'MIGRATION_PSS' not in s
anchor='  if (peak_value == 0 || peak_value < 5 * avg[pss_source])'
assert anchor in s
s=s.replace(anchor,'''  if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
    static unsigned diag_count;
    if (diag_count++ < 20)
      LOG_I(PHY, "MIGRATION_PSS nid2=%d pos=%u peak=%ld avg=%ld ratio=%.3f ffo=%f\\n",
            pss_source, peak_position, peak_value, avg[pss_source],
            avg[pss_source] ? (double)peak_value/avg[pss_source] : 0.0, ffo_est);
  }
'''+anchor)
p.write_text(s)
p=r/'openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c';s=p.read_text()
anchor='  if (!params->sss_res.success || params->sss_res.nid_cell < 0) {'
assert anchor in s
s=s.replace(anchor,'''  if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
    static unsigned diag_count;
    if (diag_count++ < 20)
      LOG_I(PHY, "MIGRATION_SSS success=%d pci=%d metric=%d\\n",
            params->sss_res.success, params->sss_res.nid_cell, params->sss_res.metric);
  }
'''+anchor)
anchor='  // Perform SSB scanning in parallel. One GSCN per thread.'
assert anchor in s
s=s.replace(anchor,'''  if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
    static unsigned diag_call;
    if (++diag_call == 3 && n_frames <= 4) {
      FILE *dump = fopen("rx_sync_iq.c16", "wb");
      if (dump) {
        size_t count = (size_t)fp->samples_per_frame * n_frames;
        size_t written = fwrite(ue->common_vars.rxdata[0], sizeof(c16_t), count, dump);
        fclose(dump);
        LOG_I(PHY, "MIGRATION_IQ_DUMP samples=%zu written=%zu rate=%.0f fft=%d first_carrier=%d\\n",
              count, written, fp->samples_per_frame*100.0, fp->ofdm_symbol_size, fp->first_carrier_offset);
      }
    }
  }
'''+anchor)
p.write_text(s)
