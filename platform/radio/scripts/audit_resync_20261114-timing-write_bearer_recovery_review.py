"""Cache-only RRC/PDCP/SDAP recovery review, bound to current UE source hashes."""
from pathlib import Path
import hashlib,json
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1]
state=json.loads((BASE/'deployed-manifest.json').read_text())
names={
 'openair2/SDAP/nr_sdap/nr_sdap.c':'audit_timing/supply_source/openair2/SDAP/nr_sdap/nr_sdap.c',
 'openair2/SDAP/nr_sdap/nr_sdap_entity.c':'audit_timing/supply_source/openair2/SDAP/nr_sdap/nr_sdap_entity.c',
 'openair2/LAYER2/nr_pdcp/nr_pdcp_oai_api.c':'audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/nr_pdcp/nr_pdcp_oai_api.c'}
proof={}
for name,path in names.items():
 sha=hashlib.sha256((ROOT/path).read_bytes()).hexdigest();assert sha==state['source_hashes'][name]
 proof[name]={'local_cache':path,'sha256':sha,'matches_current_UE_source':True}
needed=['openair3/NAS/NR_UE/nr_nas_msg.c','openair3/NAS/NR_UE/nr_nas_msg.h','openair3/UICC/pdu_session.c','openair3/UICC/usim_interface.c']
report={'scope':'Pure local review; no SSH/RF/production changes. RRC exact current UE cache, SDAP/PDCP older gNB cache proven byte-identical to current UE by deployment source manifest.',
 'source_proof':proof,
 'branches':[
  {'name':'Reestablishment accepted','conditions':'AS security+SRB2+DRB -> T311 -> target sync -> MIB -> MSG3 starts T301 and null-security SRB1 reestablishment -> received protected RRCReestablishment verified -> Complete -> first subsequent Reconfiguration resumes SRB2/DRBs.',
   'proof_needed':'Fresh reestablishmentComplete and DRB resume events after loss, not an initial-attach config reused from whole log.'},
  {'name':'gNB lost context and replies RRCSetup','conditions':'rrc_UE.c2147 fallback releases radio-bearer PDCP/RLC/SDAP entities, resets AS-security flag, sends MAC RRC_SETUP_REESTAB_RESUME; then normal Setup builds SRB1, notifies NAS established, sends SetupComplete.',
   'nas_boundary':'No pending initial NAS -> direct generateRegistrationRequest; pending initial NAS -> consumes it and may copy NAS KgNB. The NAS fallback notification remains TODO, so actual NAS state/session behavior must be checked in missing NAS implementation or real logs.'},
  {'name':'T301/T311 expires','conditions':'RRC GO_TO_IDLE tears down bearers and sends NAS_CONN_RELEASE_IND plus fresh cell selection; new PHY patch preserves valid search anchor.',
   'state_consistency_candidate':'going_IDLE zeros KgNB/cipher/integrity algorithms but does not reset as_security_activated=false. Source inconsistency is real; an observed failure due to it is not yet established.'}],
 'sdap_result':{
  'teardown':'nr_sdap_delete_ue_entities -> remove_ip_if -> nr_sdap_tun_detach. UE returns before nr_sdap_tun_destroy; original TUN registry/socket and cached QFI survive, while reader duplicateFD/thread are closed/cancelled/joined.',
  'recreation':'nr_sdap_add_entity sets pdusession_sock=-1 and invokes nr_sdap_tun_attach for UE. If preserved registry exists, it brings IFF_UP up, duplicates original socket, restores cached QFI and starts reader.',
  'implication':'Deleting UE SDAP entities alone does not permanently destroy TUN. A legitimate fresh DRB can reattach the preserved data plane even before a repeated NAS PDU-session address assignment.',
  'ordering_risk':'add_drb currently invokes SDAP add/attach before PDCP add_drb. A reader can briefly run before PDCP DRB exists; check logs/return path if this appears after recovery, but this does not by itself establish a persistent outage.',
  'observables':['Creating SDAP entity','cached QFI','bringing TUN up/down','release DRB','Entity not found','no QoS rule QFI available','PDU session TUN not attached']},
 'minimal_followups_not_implemented':[
  'Do not insert fabricated NAS/PDU accept, skip AS integrity checks, or simply set the TUN interface UP.',
  'If logs reach RRCSetupComplete/security but no new PDU/DRB, inspect NAS established/fallback/registration/session-state handling before changing SDAP.',
  'If logs show newDRB but noTUN reader, verify preserved iface registry/PDU id/QFI and attach lifecycle; retain one owner of original FD and recreate only the per-entity reader.',
  'If evidence shows GO_IDLE uses stale AS-security boolean, clear it in the same genuine context-release transition as key/algorithm disposal, with state tests for every release path; this is separate from PointA fix.',
  'If successful protected reestablishment lacks DRB resume, trace first post-reestablishment Reconfiguration/reconfig_after_reestab and suspended-bearer handling rather than forcing a new registration.'],
 'missing_NAS_sources_after_RFoff_if_needed':{n:state['source_hashes'].get(n) for n in needed},
 'recovery175_outcome':'Initial acquisition failed (0CellDetected/0GotSynch). None of these connected recovery branches ran, so175 cannot validate or falsify NAS/PDCP/SDAP recovery.'}
(BASE/'connected-bearer-recovery-review.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({'report':'connected-bearer-recovery-review.json','exact_UE_cache_matches':len(proof),'NAS_source_missing':needed}))
