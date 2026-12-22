"""Opt-in bounded LLR and decoder timing evidence; no decoder decisions change."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'
s=p.read_text()
assert 'DPDKRF_LLR_DIAG' not in s
anchor='static extended_kpi_ue kpiStructure = {0};'
helper=r'''
#include <time.h>
static void dpdkrf_llr_diagnostic(const char *kind, const int16_t *llr, int count,
                                int frame, int slot, int mcs, int qm, int rv, double us)
{
  int nz=0, peak=0, rail=0;
  int64_t absolute_sum=0;
  for (int i=0; i<count; ++i) {
    int v=llr[i];
    int a=v<0 ? -v : v;
    nz += v!=0;
    peak = a>peak ? a : peak;
    rail += a>=32760;
    absolute_sum += a;
  }
  LOG_I(PHY, "DPDKRF_LLR_DIAG kind=%s frame=%d slot=%d mcs=%d qm=%d rv=%d count=%d nz=%d peak=%d rail=%d mean_abs=%.3f decode_us=%.3f\n",
        kind,frame,slot,mcs,qm,rv,count,nz,peak,rail,count?(double)absolute_sum/count:0,us);
}
'''
s=s.replace(anchor,helper+'\n'+anchor,1)
anchor='  int ret_decoder = phy_vars_ue->nrLDPC_coding_interface.nrLDPC_coding_decoder(&slot_parameters);'
assert anchor in s
s=s.replace(anchor,r'''
  const bool diag_enabled = getenv("DPDKRF_IQ_DIAGNOSTICS") != NULL;
  static _Thread_local unsigned long diag_calls;
  static _Thread_local unsigned diag_zero_reports;
  const bool diag_sample = diag_enabled && (++diag_calls <= 8 || diag_calls % 2003 == 0);
  struct timespec diag_start = {0}, diag_end = {0};
  if (diag_enabled) clock_gettime(CLOCK_MONOTONIC, &diag_start);
'''+anchor+r'''
  double diag_us=0;
  if (diag_enabled) {
    clock_gettime(CLOCK_MONOTONIC, &diag_end);
    diag_us=(diag_end.tv_sec-diag_start.tv_sec)*1e6+(diag_end.tv_nsec-diag_start.tv_nsec)/1e3;
  }
  if (diag_sample)
    dpdkrf_llr_diagnostic("sample",dlsch_llr,G,proc->frame_rx,proc->nr_slot_rx,
                         cw_info->mcs,cw_info->qamModOrder,cw_info->rv,diag_us);
''',1)
anchor='      if (i == sz) {'
assert anchor in s
s=s.replace(anchor,anchor+r'''
        if (diag_enabled && diag_zero_reports++ < 12)
          dpdkrf_llr_diagnostic("zero_pdu",dlsch_llr,G,proc->frame_rx,proc->nr_slot_rx,
                               cw_info->mcs,cw_info->qamModOrder,cw_info->rv,diag_us);
''',1)
p.write_text(s)
print('Inserted default-off bounded decoder diagnostics')
