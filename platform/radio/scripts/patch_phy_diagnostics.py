from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran'
p=r/'openair1/SCHED_NR/phy_procedures_nr_gNB.c'
s=p.read_text()
anchor='  nr_generate_pbch(gNB, ssb_pdu, txdataF[ant_port], ssb_start_symbol, n_hf, frame, cfg, fp);'
assert 'DIAG_SSB' not in s
s=s.replace(anchor,anchor+'''
  if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
    static int diag_count;
    if (diag_count++ < 6) {
      int nz=0, peak=0;
      const int16_t *v=(const int16_t *)txdataF[ant_port];
      for (int i=0; i<2*fp->samples_per_slot_wCP; i++) { nz+=v[i]!=0; if(abs(v[i])>peak) peak=abs(v[i]); }
      LOG_I(PHY,"DIAG_SSB frame=%d slot=%d amp=%d ant=%d nz=%d peak=%d\\n",frame,slot,gNB->TX_AMP,ant_port,nz,peak);
    }
  }
''')
p.write_text(s)
p=r/'executables/nr-ru.c';s=p.read_text()
anchor='  if (ru->fh_north_asynch_in == NULL && ru->fh_south_out)\n    ru->fh_south_out(ru, frame_tx, slot_tx, info->timestamp_tx);'
assert anchor in s and 'DIAG_FEP' not in s
s=s.replace(anchor,'''
  if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
    static int diag_count;
    if (diag_count++ < 100) {
      const NR_DL_FRAME_PARMS *fp=ru->nr_frame_parms;
      const int16_t *f=(const int16_t *)ru->gNB_list[0]->common_vars.txdataF[0];
      const int16_t *bf=(const int16_t *)ru->common.txdataF_BF[0];
      const int16_t *t=(const int16_t *)&ru->common.txdata[0][get_samples_slot_timestamp(fp,slot_tx)];
      int nf=0,nb=0,nt=0;
      for(int i=0;i<2*fp->samples_per_slot_wCP;i++) { nf+=f[i]!=0;nb+=bf[i]!=0; }
      for(int i=0;i<2*get_samples_per_slot(slot_tx,fp);i++) nt+=t[i]!=0;
      LOG_I(PHY,"DIAG_FEP frame=%d slot=%d freq_nz=%d bf_nz=%d time_nz=%d fep=%p async=%p\\n",frame_tx,slot_tx,nf,nb,nt,ru->feptx_ofdm,ru->fh_north_asynch_in);
    }
  }
'''+anchor)
p.write_text(s)
print('Inserted opt-in bounded SSB and FEP diagnostics')
