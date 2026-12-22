from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
manifest=json.loads((HERE/'file-manifest.json').read_text())
tests=json.loads((HERE/'test-results.json').read_text());assert tests['passed']
for name,item in manifest.items():
 assert sha(ROOT/name)==item['baseline_sha256'],('Root file changed; rebase review before delivery',name)
 assert sha(HERE/name)==item['candidate_sha256']
delivery={
 'schema':1,'status':'local_preview_not_applied','production_changes':False,'host_connections':False,'RF_started':False,
 'patch':str(HERE/'ul-bler-lower-config.patch'),'patch_sha256':sha(HERE/'ul-bler-lower-config.patch'),
 'files':manifest,'tests':tests,
 'purpose':'Separate ordinary native UL adaptation comparison: configured lower0.05 versus0.11; not a synthetic trigger or a CRC/ACK override',
 'default':'None adds no CLI/config/manifest fields and preserves existing baseline dry-run arguments and config bytes',
 'explicit_effective_config':{'ul_bler_target_lower':[0.05,0.11],'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4},
 'max_mcs_scope':'Configured28 retained; native table1 limits the effective maximum to27. No fixed MCS or forced ACK.',
 'preserved':'Existing DL ceiling and all other template content remain byte-identical except the four explicit UL fields; resources, RF, CRC, HARQ and retransmission selection unchanged',
 'native_evidence':[
  {'path':'audit_vendor_rf/link_adaptation_gnb/openair2/GNB_APP/MACRLC_nr_paramdef.h','sha256':'2480d1c4aac0019c9ccb6241155012a9e1b6eefeeb4420a4b106b2c9bbe76754','lines':'107-112','finding':'Native TYPE_DOUBLE upper/lower defaults0.15/0.05; min0,max28,round4','provenance':'Earlier cached source; new live guard must verify exact current source before this option launches'},
  {'path':'audit_vendor_rf/link_adaptation_gnb/openair2/GNB_APP/gnb_config.c','sha256':'8532a4eb8c978be6bb7ed814225d46342ad1db70b785523c3ef337b8f94f5f71','lines':'1724-1732','finding':'Native configuration loads thresholds into nrmac.ul_bler; HARQ disabling would bypass4 and is rejected','provenance':'Earlier cached source; not freshly fetched by this preview'},
  {'path':'private_snapshots/uplink233-policy/gNB_scheduler_ulsch_default_policies.c','sha256':'c95961a0819d006c06d51c907aedad9039d411c874b65017dfe66a3bad995307','lines':'190-220','finding':'Retx preserves current MCS; round1 selects SINR; current round4/new transmission with updated BLER passes lower/upper to native adaptation','provenance':'Root read-only RF-off fetch on2026-11-16'},
  {'path':'audit_validity_20261114/ul-bler011-source-condition-audit.json','finding':'Independent native condition audit; average measured BLER alone does not prove each EWMA/last_num_sched condition, so trial may or may not improve UL'}],
 'launch_guards':['Owned registered c797 gNB and existing strict RLC/UL-diagnostic PID/start/cwd/exe/argv/logFD binding','Exactly one MAC instance/num_cc1, exact5 effective fields, no conflicting config/CLI overrides','Actual process -O points to case/run.conf and full file SHA equals launch manifest','Native loader/header/policy source SHA exact and attached to manifest','Initial PDU gate, each recovery generation and profile final cold export verify requested lower and complete effective config'],
 'recovery':'Existing supervisor argv replay retains the new flag; added proof compares each new case, not initial-case reuse',
 'trial':'Root may use the exact uplink233 command with a new unique case and --ul-bler-target-lower0.11 (separate two tokens), requested60seconds, preserving all other options. Inspect receiver duration/drain and full_window; report UL independently.',
 'baseline':'service23295.3199127186Mbps/3600s remains unchanged. This preview makes no UL performance or new stability claim.',
 'deployment_scope':'Root review/apply only; upload changed radio_session.py and gnb_ul_outcome_diag.py to existing scripts paths using current exact backup protocol; other4 files are local controller/recovery/profile. No executable, DSO or C build.'}
(HERE/'delivery.json').write_text(json.dumps(delivery,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
print(json.dumps({'delivery_sha256':sha(HERE/'delivery.json'),'patch_sha256':delivery['patch_sha256'],'helper_sha256':manifest['gnb_ul_outcome_diag.py']['candidate_sha256'],'groups':tests['groups']}))
