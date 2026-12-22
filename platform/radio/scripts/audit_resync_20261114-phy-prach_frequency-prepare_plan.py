"""Build/review a single-field config change using locally cached inputs only."""
import difflib,hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
import rf_channel_plan as rf
import prach_frequency_plan as pf
old=(ROOT/'private_snapshots/bearer_audit/link-gnb.conf').read_text(encoding='utf-8')
before=rf.configure_gnb(old,rf.NAME);after=pf.configure(before,100)
assert pf.configure(before,0)==before
private=HERE/'private';private.mkdir(exist_ok=True)
(private/'legal100-before.conf').write_text(before,encoding='utf-8',newline='\n')
(private/'legal100-prach100.conf').write_text(after,encoding='utf-8',newline='\n')
patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/run.conf',tofile='b/run.conf'))
(HERE/'prach-frequency100.patch').write_text(patch,encoding='utf-8',newline='\n')
cases=[]
def case(name,fn,want_error=False):
 try:fn();ok=not want_error;error=None
 except (ValueError,AssertionError) as exc:ok=want_error;error=str(exc)
 cases.append({'name':name,'passed':ok,'expected_reject':want_error,'error':error});assert ok,name
case('baseline0_exact_noop',lambda: pf.configure(before,0)==before)
case('candidate100_valid',lambda:pf.validate_config(after,100))
case('candidate_only_one_scalar_changed',lambda: (_ for _ in ()).throw(AssertionError()) if after.replace('prach_msg1_FrequencyStart                     = 100;','prach_msg1_FrequencyStart                     = 0;')!=before else None)
for key,val in pf.EXPECTED.items():
 import re
 bad=re.sub(r'(?m)^(\s*'+re.escape(key)+r'\s*=\s*)-?\d+',lambda m:m[1]+str(val+1),before)
 case('reject_changed_'+key,lambda bad=bad:pf.configure(bad),True)
case('reject_duplicate_active_start',lambda:pf.configure(before+'\nprach_msg1_FrequencyStart=0;\n'),True)
case('ignore_commented_duplicate',lambda:pf.configure(before+'\n# prach_msg1_FrequencyStart=999;\n'))
case('reject_unreviewed_start',lambda:pf.configure(before,200),True)
case('reject_repeat_mutation',lambda:pf.configure(after,100),True)
case('reject_other_common_pucch',lambda:pf.configure(before+'\npucch_ResourceCommon=7;\n'),True)
rawlog=(ROOT/'private_snapshots/recent/nic195/ue/radio.log').read_text(encoding='utf-8',errors='replace')
baseline=pf.verify_sib_log(rawlog,0);case('actual195_SIB_and_generator_control',lambda:pf.verify_sib_log(rawlog,0))
case('actual195_reject_as100',lambda:pf.verify_sib_log(rawlog,100),True)
candidate_log=rawlog.replace('<msg1-FrequencyStart>0</msg1-FrequencyStart>','<msg1-FrequencyStart>100</msg1-FrequencyStart>').replace('placing PRACH in position 4920, Msg1/MsgA-Preamble frequency start 0 (k1 0)','placing PRACH in position 7320, Msg1/MsgA-Preamble frequency start 100 (k1 100)')
synthetic=pf.verify_sib_log(candidate_log,100);case('synthetic100_SIB_and_generator',lambda:pf.verify_sib_log(candidate_log,100))
case('reject_SIBonly_change',lambda:pf.verify_sib_log(rawlog.replace('<msg1-FrequencyStart>0</msg1-FrequencyStart>','<msg1-FrequencyStart>100</msg1-FrequencyStart>'),100),True)
case('reject_missing_SIB',lambda:pf.verify_sib_log('',100),True)
sha=lambda data:hashlib.sha256(data).hexdigest()
report={'schema':1,'status':'local proposal only; no production script/config edit, no SSH/RF','single_change':{'field':'servingCellConfigCommon.prach_msg1_FrequencyStart','before':0,'after':100},'baseline':pf.geometry(0),'candidate':pf.geometry(100),'tests':{'all_passed':all(x['passed'] for x in cases),'count':len(cases),'cases':cases,'real195_received_SIB_count':baseline['received_complete_SIB_blocks'],'real195_generator_log_count':baseline['actual_PRACH_generation_logs'],'synthetic100_not_real_RF':True},'hashes':{'helper':sha((HERE/'prach_frequency_plan.py').read_bytes()),'patch':sha(patch.encode()),'before_preview':sha(before.encode()),'after_preview':sha(after.encode())},'integration':'Root may call configure(text,100) after the current legal100 rf_channel_plan translation and before saving config; default0 returns identical text. Record helperSHA/geometry and reject reference/80MHz/otherBWP modes. Wait for received SIB AND actual generator position7320/k1=100; hardware ACK remains nominal3350820000 and does not establish PRACH frequency placement.','trial':'Use the same known digital coefficient (e.g128) as preceding failed case; do not change power and frequency together. Keep both host/main/lower hashes, SCS, BWP, timing, numerology, antenna, gain/att, root/NCS/FDM and TDD unchanged.','PUCCH_scope':'Before dedicated PUCCH configuration, actual SIB index0 yields symbols12/13 and edgePRBs0..3 or269..272; PRACH occupies symbols0..3 or4..7 and PRBs100..111. No time/frequency overlap for this initial-access case. Do not extrapolate to arbitrary dedicated PUCCH/SRS or loaded multiUE allocations; verify reservations if later traffic is tested.','source_chain':[{'path':'audit_vendor_rf/bearer_config_source_gnb/openair2/GNB_APP/RRC_nr_paramsvalues.h','line':147,'fact':'active config string writes RACH-ConfigGeneric.msg1_FrequencyStart; default0'},{'path':'audit_harq_link/srs_phase_source/openair2/LAYER2/NR_MAC_gNB/config.c','line':603,'fact':'gNB fd k1=BWPstart+msg1Start+N_RA_RB*i'},{'path':'audit_resync_20261114/timing/source/ue/openair2/LAYER2/NR_MAC_UE/config_ue.c','line':608,'fact':'UE serving-cell branch k1=msg1Start+N_RA_RB*i; BWPstart here0'},{'path':'audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c','line':592,'fact':'30/30kHz short139 consumes12RB'},{'path':'audit_resync_20261114/timing/source/ue/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c','line':169,'fact':'FFT k=12*k1−6*N_RB_UL, modulo4096, plus kbar2'},{'path':'audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c','line':4879,'fact':'RA-RNTI depends on symbol,slot,fdindex,ULcarrier, notPRBstart'},{'path':'audit_phy_feedback/gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c','line':1668,'fact':'commonPUCCH edgePRBs derived from resourceindex0'}],'standards':[{'url':'https://www.etsi.org/deliver/etsi_ts/138300_138399/138331/15.03.00_60/ts_138331v150300p.pdf','clause':'6.3.2 RACH-ConfigGeneric p277','finding':'msg1-FrequencyStart is BWP PRB0-relative; complete RACH resource must fit UL BWP.'},{'url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/18.03.00_60/ts_138211v180300p.pdf','clause':'6.3.3.2 and Table6.3.3.2-1 p77','finding':'L_RA139 with30kHz PRACH/PUSCH uses12RB andkbar2; f-index remains0 with oneoccasion.'},{'url':'https://www.etsi.org/deliver/etsi_ts/138300_138399/138321/15.13.00_60/ts_138321v151300p.pdf','clause':'5.1.3 p18','finding':'Unchangedsymbol0/4,slot19,fdindex0,ULcarrier0 preserve RA-RNTI267/271.'},{'url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138213/18.03.00_60/ts_138213v180300p.pdf','clause':'9.2.1,Table9.2.1-1','finding':'CommonPUCCHresource0 hasformat0,firstsymbol12,length2,edgePRBmapping.'}],'interpretation':'Successful inner-band PRACH at the same coefficient would support frequency-dependent filtering/RF response or frequency-mapping errors. It would not alone identify an analog filter. Failure would not distinguish FPGA TX acceptance, RF gating/channelmap, receiver freshness, or insufficient signal.'}
for item in report['source_chain']:item['sha256']=sha((ROOT/item['path']).read_bytes())
(HERE/'frequency100-plan.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'test_count':len(cases),'all_passed':True,'baseline_SIB_blocks':baseline['received_complete_SIB_blocks'],'baseline_generator_logs':baseline['actual_PRACH_generation_logs'],'candidate':pf.geometry(100),'hashes':report['hashes']},indent=2))
