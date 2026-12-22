"""Local-only report/provenance assembly, without network or production mutation."""
from pathlib import Path
import hashlib,json

OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]
def save(name,obj):
 (OUT/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
candidate=json.loads((OUT/'candidate-manifest.json').read_text())
test=json.loads((OUT/'sync-state-harness-result.json').read_text())
report={
 'status':'reviewed_local_candidate_not_deployed',
 'root_cause':{
  'observed':'pdcp172 lost PBCH before any SIB1/PDU, T310 expired and GO_TO_IDLE requested a fresh search.',
  'bad_conversion':'get_carrier_frequency(273,1,0) = (0 + 12*273*30/2)*1000 = 49140000 Hz.',
  'reason':'The original generic sync handler treats an unconfigured PointA as a valid retune even for target=-1 cell selection.',
  'supplier_comparison':'The supplier cached nr-ue.c contains the same unconditional conversion; this is not a new transport adapter frequency calculation.',
 },
 'candidate':candidate,
 'ownership':{
  'view':'fapi_nr_ue_l1.c:386-393 shallow-copies MAC fapi_nr_config_request_t into PHY nrUE_config.',
  'dynamic_fields':['ssb_table.ssb_beam_id_list (unused by production UE allocation paths)',
                    'tdd_table.max_tdd_periodicity_list and per-slot symbol lists (MAC malloc)',
                    'prach_config.num_prach_fd_occasions_list (MAC malloc); unused_root_sequences_list is uninitialized TODO and must not be recursively freed'],
  'lifecycle_issue':'Existing main_ue_nr.c:43 zeroes MAC phy_config in GO_TO_IDLE, without freeing TDD/PRACH allocations. The next SIB configuration already overwrites the PHY aliases. No production UE deallocator for these lists was found by full executable/openair1/openair2 reference search.',
  'candidate_effect':'Clears the borrowed PHY view after DL/UL actor flush, with no allocation or free. It neither introduces additional allocations nor fixes the pre-existing MAC allocation lifecycle leak.',
  'why_not_flag_only':'Unconditional neighbor-measurement and SSB-period reads would retain prior-cell state even when received_config_request=false.',
  'followup':'Fix allocation ownership separately with a quiescent lifetime contract; do not free shared pointers at PHY. Record RSS across repeated live reconnects.',
 },
 'consumers_before_new_sib':[
  {'path':'executables/nr-ue.c:293','behavior':'received=false makes RF write flags INVALID, suppressing UL RF data.'},
  {'path':'executables/nr-ue.c:925','behavior':'received=false makes RX/TX slot types DOWNLINK, excluding PRACH/PUSCH/PUCCH generation until configuration returns.'},
  {'path':'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c:815','behavior':'SSB index falls back to frame_parms.ssb_index.'},
  {'path':'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c:917','behavior':'SSB monitoring periodicity falls back to default20ms.'},
  {'path':'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c:899','behavior':'Ungated ssb_period reads zero configuration, same behavior as cold acquisition.'},
  {'path':'openair1/SCHED_NR_UE/phy_procedures_nr_ue.c:802','behavior':'Cleared neighbor active flags prevent stale-cell measurement scheduling.'},
  {'path':'openair1/PHY/NR_UE_TRANSPORT/nr_ue_rf_helpers.c','behavior':'Synchronization carrier getters use frame_parms frequencies or explicit IF override, so retained center/SSB remain the search anchor.'},
  {'path':'openair2/LAYER2/NR_MAC_UE/config_ue.c:2123','behavior':'New SIB1 config is delivered by phy_config_request, which sets received_config_request true and publishes new config.'},
 ],
 'targeted_assert_path_proof':{
  'mib_only':'No security/SRB2/DRB means handle_rlf_detection takes GO_TO_IDLE target=-1, which does not evaluate the targeted assertion.',
  'reestablishment':'rrc_UE.c:3501 requires AS security, SRB2 and a DRB before initiating target=physCellId; config_ue.c:2047 preserves common BWP/PHY config rather than nr_ue_init_mac memset.',
  'handover':'config_ue.c:2199 sends phy_config_request before targeted synch_request.',
  'exhaustiveness':'Full source index finds only GO_TO_IDLE and reestablishment through nr_ue_send_synch_request, plus the direct reconfiguration-with-sync callback.',
  'limitation':'This audit is for the current terrestrial SA TDD configuration. It does not claim support for arbitrary redirected-carrier/NTN/SL procedures.',
 },
 'ntn_boundary':'Candidate clears NTN fields in the borrowed config but deliberately does not claim to clear derived dl_Doppler_shift/initial_fo/timing state. Terrestrial runs have these NTN values zero. The original initial_fo assignment is unchanged.',
 'tests':{'result':'PASS','exact_extracted_functions':True,'baseline_cases':15,'candidate_cases':19,
          'carrier_fixtures_hz':[3349380000,3350820000],
          'compiler':'gcc -std=gnu11 -O1 -Wall -Wextra -Werror -fsanitize=address,undefined',
          'ASan_UBSan_leak_checks':'PASS, empty stderr','receipt':'sync-state-harness-result.json',
          'scope_limit':'Stubs verify local state/call/ownership behavior, not actual PHY decoding, RRC recovery, security context or PDU success.'},
 'live_acceptance_required':['same UE PID/start_ticks over three independent real RF-loss/recovery cycles',
  'observe T310/T311 or concrete RRC loss, new synchronization and real RA/RRC result, PDU, actual bidirectional traffic',
  'label RRCReestablishmentComplete separately from fallback RRCSetup/new registration; do not claim context preservation from TCP alone',
  'one-hour continuity and memory observation after recovery'],
 'remote_effects':'Only vendor scratch GCC/sanitizer test outputs. Own UE/gNB were read only; no RF started.'
}
assert test['pass']
save('resync-review.json',report)
ref=json.loads((ROOT/'private_snapshots/recent/pdcp172/ue/manifest.json').read_text())
plan={
 'status':'preview_only_not_executed','role':'ue','root':'/home/kong/fix_oran/hardware_migration_20261113',
 'expected_baseline_main':candidate['baseline_main_sha256'],
 'source':'ran/executables/nr-ue.c','expected_source_before':candidate['baseline_sha256'],
 'candidate_source':candidate['candidate_sha256'],'patch':candidate['patch_sha256'],
 'expected_current_runtime_files':ref['files'],
 'mutations_authorized_now':False,
 'preflight':['No nr-softmodem/nr-uesoftmodem/radio_session process on host regardless of account/path; no concurrent build under owned ran.',
  'Validate current main/source/runtime dependency hashes, exact reviewed patch, source manifest and exact current Ninja compile/link commands. Full Ninja is rejected: baseline additionally wants libldpc_orig.so relink.',
  'Verify CMake D=3 and unchanged public flags, generated LDPC header hashes; no configure or optimizer changes.',
  'Backup exact source/executable and metadata into unique operation. Hash all other source, compiler dependencies, link objects/archives, runtime DSOs and production Ninja/cache files; those are never written.'],
 'apply':['Write exact reviewed candidate to operation stage; production source/executable remain untouched during compilation.',
  'Run only existing nr-ue.c compiler argv and exact nr-uesoftmodem linker argv, taskset0,6 nice10. Redirect source/object/depfile/executable destinations into operation stage; retain all flags and every other link input unchanged. Bound each command to180s. Do not execute Ninja generators, unrelated ldpc relink or configure.',
  'Check only expected source changed, main contains new cell-selection log/guard; all runtime DSOs, adapters, RF driver, CMake flags/cache and generated LDPC inputs unchanged.',
  'ldd -r with actual Haswell/driver runtime library path, verify exact new log/guard strings, then atomic-install only source and main retaining owner/mode. Use new source mtime so original cached object is explicitly stale. Save staged object/source/executable SHA and full commands. No RF startup.'],
 'rollback':['First refuse active RF, concurrent build or foreign source/runtime changes.',
  'The original compilation cache was never changed. Restore exact old source and main bytes plus original owner/mode/mtime to restore the prior baseline without another build.',
  'Verify executable SHA5e62a5a6..., all source guards, cached objects, Ninja logs/deps/cache, linked archives and protected DSOs unchanged.',
  'If any protected input has changed, refuse overwrite and report rollback_blocked_review_required. Never silently overwrite concurrent work.'],
 'build_cache_limit':'The new main is bound to the staged newly compiled object and all exact unchanged link inputs. Production cached nr-ue object remains old; later full target must separately review the original pending libldpc_orig link. No claim of clean full-target Ninja state.',
 'sha_binding_update':{
  'ue_software_fo.py':'No fixed executable SHA whitelist. It binds current main hash to new case manifest and PID/start/logFD; preserve this check unchanged.',
  'launcher':'Generate a new case manifest with new executable SHA; do not relabel old5e62 manifest. Register source build operation and sanitizer receipt.',
  'postflight':'Use new approved stage/case expected main SHA if final postflight is reused; do not silently keep old hardcoded5e62 expectation.',
  'dependency_hashes':'All existing dependency guards remain strict.'},
 'live_scope':'Root exclusively controls RF and recovery acceptance after maintenance release; build helper never starts RF.'
}
save('build-rollback-preview.json',plan)
print(json.dumps({'review':'resync-review.json','build_plan':'build-rollback-preview.json','candidate':candidate['candidate_sha256'],'sanitizers':test['pass']}))
