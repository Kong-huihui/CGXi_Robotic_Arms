"""Build local-only candidate from exact fetched UE source; never SSH/build/RF."""
from pathlib import Path
import difflib,hashlib,json
OUT=Path(__file__).resolve().parent
BASE=OUT/'source/ue'
PATH='executables/nr-ue.c'
raw=(BASE/PATH).read_bytes()
source=raw.decode()
expected='30c6d15d28b1bb1a5264b652573633ef3d0492320e1049c655296253a492e8e7'
assert hashlib.sha256(raw).hexdigest()==expected
start=source.index('    const fapi_nr_config_request_t *config = &UE->nrUE_config;',source.index('static int handle_sync_req_from_mac'))
end=source.index('    // Apply NTN DL Doppler as initial FO',start)
old=source[start:end]
guard='''    const bool cell_selection = UE->target_Nid_cell == -1;
    if (cell_selection) {
      /* GO_TO_IDLE requests a fresh cell search, not a target-cell retune.
       * Before SIB1, PointA/SSB fields in nrUE_config are uninitialized, while
       * frame_parms already contains the actual CLI/current search context.
       * Keep the DL/UL center frequencies and SSB search position together. */
      LOG_I(NR_PHY,
            "[UE %d] SYNC REQ: cell selection keeps dl %lu Hz, ul %lu Hz, SSB start %d\\n",
            UE->Mod_id, fp->dl_CarrierFreq, fp->ul_CarrierFreq, fp->ssb_start_subcarrier);
    } else {
'''
indented='\n'.join('  '+line if line else line for line in old.rstrip('\n').split('\n'))+'\n'
needle='      const fapi_nr_ue_carrier_config_t *cfg = &config->carrier_config;\n'
assert indented.count(needle)==1
indented=indented.replace(needle,needle+'''      AssertFatal(cfg->dl_frequency != 0 && cfg->uplink_frequency != 0,
                  "Targeted synchronization requires configured DL/UL PointA\\n");
''')
candidate=source[:start]+guard+indented+'    }\n'+source[end:]
marker='''    clean_UE_harq(UE);
    UE->is_synchronized = 0;'''
replacement='''    if (cell_selection) {
      /* MAC already reset its configuration for GO_TO_IDLE. Clear the PHY's
       * borrowed configuration view only after both actor flushes, so old
       * TDD/SSB/neighbor settings cannot govern fresh MIB/SIB1 acquisition.
       * Pointer fields are shallow copies owned by MAC: do not free them here.
       * This terrestrial recovery does not reset derived NTN timing/FO state. */
      UE->received_config_request = false;
      memset(&UE->nrUE_config, 0, sizeof(UE->nrUE_config));
    }
    clean_UE_harq(UE);
    UE->is_synchronized = 0;'''
assert candidate.count(marker)==1
candidate=candidate.replace(marker,replacement)
dest=OUT/'candidate'/PATH;dest.parent.mkdir(parents=True,exist_ok=True)
dest.write_text(candidate,encoding='utf-8',newline='\n')
diff=''.join(difflib.unified_diff(source.splitlines(True),candidate.splitlines(True),fromfile='a/'+PATH,tofile='b/'+PATH))
(OUT/'cell-search-context.patch').write_text(diff,encoding='utf-8',newline='\n')
# Exact functions used for isolated C state-transition tests, with no parallel
# reimplementation of the selection/retune branch.
for label,text in [('baseline',source),('candidate',candidate)]:
 a=text.index('static uint64_t get_carrier_frequency(')
 b=text.index('static int UE_dl_preprocessing(',a)
 (OUT/(label+'-sync-functions.inc')).write_text(text[a:b].rstrip()+'\n',encoding='utf-8',newline='\n')
manifest={'status':'local_candidate_not_deployed_or_compiled','source':PATH,
          'baseline_sha256':expected,'candidate_sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),
          'patch_sha256':hashlib.sha256((OUT/'cell-search-context.patch').read_bytes()).hexdigest(),
          'scope':'Terrestrial target -1 fresh cell selection; valid targeted reestablishment/handover retains existing retune path.',
          'allocation_lifecycle':'PHY is a borrowed shallow view. No free or allocation is added. Existing MAC reset/reconfiguration allocation leaks are not repaired by this patch.',
          'baseline_main_sha256':'5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7',
          'remote_changes':False,'RF_started':False,
          'remaining':['Compile exact extracted functions against bounded state fixtures.',
                       'Review targeted invalid-config assertion and connected-mode state cleanup.',
                       'Guarded existing single-TU compile and exact main link in explicit maintenance window; full Ninja rejected due unrelated pending libldpc_orig link.',
                       'Same UE PID/starttime reconnect: real loss, T310/T311 paths, new MIB/SIB1/RA/RRC/PDU and TCP, three independent cycles.',
                       'One-hour continuity validation after recovery; no fake ACK, suppressed assert or throughput concatenation.']}
(OUT/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(manifest,indent=2))
