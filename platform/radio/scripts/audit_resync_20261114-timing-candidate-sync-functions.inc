static uint64_t get_carrier_frequency(const int N_RB, const int mu, const uint32_t pointA_freq_khz)
{
  const uint64_t bw = (NR_NB_SC_PER_RB * N_RB) * MU_SCS(mu);
  const uint64_t carrier_freq = (pointA_freq_khz + bw / 2) * 1000;
  return carrier_freq;
}

static int handle_sync_req_from_mac(PHY_VARS_NR_UE *UE)
{
  NR_DL_FRAME_PARMS *fp = &UE->frame_parms;
  // Start synchronization with a target gNB
  if (UE->synch_request.received_synch_request == 1) {
    // if upper layers signal BW scan we do as instructed by command line parameter
    // if upper layers disable BW scan we set it to false
    if (UE->synch_request.synch_req.ssb_bw_scan)
      UE->UE_scan_carrier = get_nrUE_params()->UE_scan_carrier;
    else
      UE->UE_scan_carrier = false;
    UE->target_Nid_cell = UE->synch_request.synch_req.target_Nid_cell;

    const bool cell_selection = UE->target_Nid_cell == -1;
    if (cell_selection) {
      /* GO_TO_IDLE requests a fresh cell search, not a target-cell retune.
       * Before SIB1, PointA/SSB fields in nrUE_config are uninitialized, while
       * frame_parms already contains the actual CLI/current search context.
       * Keep the DL/UL center frequencies and SSB search position together. */
      LOG_I(NR_PHY,
            "[UE %d] SYNC REQ: cell selection keeps dl %lu Hz, ul %lu Hz, SSB start %d\n",
            UE->Mod_id, fp->dl_CarrierFreq, fp->ul_CarrierFreq, fp->ssb_start_subcarrier);
    } else {
      const fapi_nr_config_request_t *config = &UE->nrUE_config;
      const fapi_nr_ue_carrier_config_t *cfg = &config->carrier_config;
      AssertFatal(cfg->dl_frequency != 0 && cfg->uplink_frequency != 0,
                  "Targeted synchronization requires configured DL/UL PointA\n");
      uint64_t dl_CarrierFreq = get_carrier_frequency(fp->N_RB_DL, fp->numerology_index, cfg->dl_frequency);
      uint64_t ul_CarrierFreq = get_carrier_frequency(fp->N_RB_UL, fp->numerology_index, cfg->uplink_frequency);
      if (dl_CarrierFreq != fp->dl_CarrierFreq || ul_CarrierFreq != fp->ul_CarrierFreq) {
        LOG_I(NR_PHY,
              "[UE %d] SYNC REQ: RF frequency change: dl %lu->%lu Hz, ul %lu->%lu Hz (from dl_frequency=%u kHz, target_Nid_cell=%d)\n",
              UE->Mod_id,
              fp->dl_CarrierFreq,
              dl_CarrierFreq,
              fp->ul_CarrierFreq,
              ul_CarrierFreq,
              cfg->dl_frequency,
              UE->target_Nid_cell);
        nrue_ru_set_freq(UE, ul_CarrierFreq, dl_CarrierFreq, 0);
        fp->dl_CarrierFreq = dl_CarrierFreq;
        fp->ul_CarrierFreq = ul_CarrierFreq;
        init_symbol_rotation(fp);
      }

      int ssb_start_subcarrier = nr_get_ssb_start_sc(fp->numerology_index,
                                                     config->ssb_table.ssb_offset_point_a,
                                                     config->ssb_table.ssb_subcarrier_offset,
                                                     fp->freq_range);
      // SSB location can change during for ex: handover on the target cell
      if (ssb_start_subcarrier != fp->ssb_start_subcarrier) {
        fp->ssb_start_subcarrier = ssb_start_subcarrier;
        LOG_I(NR_PHY, "SYNC REQ: SSB location changed:%d\n", fp->ssb_start_subcarrier);
      }

      // Apply Doppler based on NTN-Config for target cell
      if (UE->nrUE_config.ntn_config.is_targetcell)
        apply_ntn_timing_advance_and_doppler(UE, fp, -1);
    }
    // Apply NTN DL Doppler as initial FO
    UE->initial_fo = UE->dl_Doppler_shift;

    /* Clearing UE harq while DL actors are active causes race condition.
        So we let the current execution to complete here.*/
    for (int i = 0; i < get_nrUE_params()->num_dl_actors; i++) {
      flush_actor(UE->dl_actors + i);
    }
    for (int i = 0; i < get_nrUE_params()->num_ul_actors; i++) {
      flush_actor(UE->ul_actors + i);
    }

    if (cell_selection) {
      /* MAC already reset its configuration for GO_TO_IDLE. Clear the PHY's
       * borrowed configuration view only after both actor flushes, so old
       * TDD/SSB/neighbor settings cannot govern fresh MIB/SIB1 acquisition.
       * Pointer fields are shallow copies owned by MAC: do not free them here.
       * This terrestrial recovery does not reset derived NTN timing/FO state. */
      UE->received_config_request = false;
      memset(&UE->nrUE_config, 0, sizeof(UE->nrUE_config));
    }
    clean_UE_harq(UE);
    UE->is_synchronized = 0;
    UE->synch_request.received_synch_request = 0;
    return 0;
  }
  return 1;
}
