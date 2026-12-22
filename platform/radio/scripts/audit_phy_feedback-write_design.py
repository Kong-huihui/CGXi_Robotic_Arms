"""Build backup-ready evidence indexes without remote access."""
from pathlib import Path
import json,hashlib,datetime
r=Path(__file__).resolve().parent
def write(name,obj):(r/name).write_text(json.dumps(obj,indent=2),encoding='utf-8')
native={
 'binary':'/home/oi/lfq/oi-wireless-ran/cmake_targets/ran_build/build/nr-uesoftmodem',
 'binary_sha256':'97736fc518ddc2c137417c308737abc2dd410c5228e7bd456a8566e47ba94444',
 'method':'read-only objdump of native binary, no RF or binary execution',
 'pucch':{'function':'pucch_procedures_ue_nr','amp_argument':'third SysV x86-64 argument EDX, immediate 0x800 = 2048',
  'call_sites':{'format0':['0x2f553a','0x2f5544'],'format1':['0x2f5338','0x2f5342'],'format2':['0x2f556a','0x2f5574'],'format3_4':['0x2f53e0','0x2f53ea']}},
 'pusch_data':{'function':'nr_ue_layer_mapping','caller':'nr_ue_ulsch_procedures at 0x333f23','evidence':'2ffd31/2ffd3a and remaining scalar loop arithmetic-shift input Q15 symbols right by 4 = AMP2048/32768'},
 'pusch_dmrs':{'function':'dmrs_amp_mult','evidence':'0x32f491 and 0x32f494 shift Wf*Wt left by 11 before beta multiplication = AMP2048'},
 'conclusion':'Native PUCCH all formats, PUSCH data, and PUSCH DMRS use AMP_SHIFT=11; the SSS-only partial rebuild hypothesis does not explain these paths.',
 'artifacts':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in r.glob('vendor-native-*.asm')},
}
write('native-amplitude-evidence.json',native)
timing={
 'own_cases':['mac95','gain96','gain97','rlc98','uerx99'],
 'numerology':{'mu':1,'subcarrier_spacing_hz':30000,'slots_per_frame':20,'samples_per_slot':61440,'sample_rate_hz':122880000},
 'tdd':{'period_ms':5,'dl_slots':[0,1,2,3,4,5,6,10,11,12,13,14,15,16],'mixed_slots':[7,17],'full_ul_slots':[8,9,18,19],'mixed_symbols':{'dl':[0,1,2,3,4,5],'guard':[6,7,8,9],'ul':[10,11,12,13]},'supplier_and_own_actual_configs_match':True},
 'feedback':{'min_rxtxtime':6,'k1_candidates':list(range(6,14)),'k2_base':6,'pucch0_symbols':[13],'pucch0_symbols_count':1,'intra_slot_frequency_hopping':False,'source_equivalence':'supplier set_dl_DataToUL_ACK has unused SCS argument; values are otherwise identical','earliest_eligible_only_not_actual_schedule':{slot:next({'target_slot':(slot+k)%20,'frame_carry':(slot+k)//20,'k1':k}for k in range(6,14)if (slot+k)%10 in [7,8,9])for slot in range(20)if slot%10<=7}},
 'ue_pipeline':{'own_actual_slots':3,'supplier_source_slots':3,'supplier_definition':'openair1/PHY/impl_defs_top.h:214','own_evidence':'All five actual logs print Host RX-to-TX pipeline margin: 3 slots','minimum_decode_to_tx_barrier_budget_ms':1.5,'interpretation':'For K1=6 and RX-to-TX pipeline=3, TX processing for ACK starts after 3 more RX slots. A late decode can hold the per-slot TX barrier; matching configuration does not prove deadlines are met.'},
 'ta':{'own_gnb_offset_samples':1600,'own_ue_offset_samples':1600,'offset_microseconds':1600/122880000*1e6,'observed_relative_mac_ta_command':31,'relative_command_meaning':'zero relative TA adjustment','supplier_offset_source_matches_own':True,'limitation':'No fresh successful supplier runtime TA capture in this audit; equality is source-derived. Initial RAR absolute TA is not established by the relative MAC command.'},
 'actor_code':{'comparison':'nr-ue-own-vendor.diff','result':'ACK slot arithmetic, tx_wait_for_dlsch handling, dynamic barrier setup, and serialized TX chain are equivalent. dlsch_config moved from nested dlsch[0] to the shared PHY-data field; no timing calculation difference found.'},
 'pbch_observation':'Failures mainly at expected even-frame slot0, approximately uniform over frame%8 0/2/4/6. Isolated initial slot10 attempts precede fully known SSB period. Error-only logs lack total decode attempts, so no reliable phase failure rate yet.',
 'snr_caveat':'High SNR on successfully detected PUCCH/PUSCH samples does not exclude missing bursts, TX deadline misses, DCI misses, or errors in other slots.',
 'evidence_files':['gnb-actual-log-timing.json','vendor_gnb-config-timing.json','vendor-ue-build-timing.txt','ue-recent-phase-iq.json','ue-recent-phase-iq-summary.json'],
}
write('feedback-timing-audit.json',timing)
design={
 'status':'Prepared and small standalone self-tests passed; not deployed or enabled',
 'enable':'OAI_PHASE_DIAG=1 (exact string); absent or another value disables recording',
 'default_cost':'One cached atomic enable check per record call, no IQ scans, no clock calls, no log calls; PUSCH extra signal/noise conversions are guarded by enable check.',
 'counting':'Cumulative relaxed-atomic total/failed counters indexed frame%8 and slot; never reset, no lost updates during reporting.',
 'events':{'PUCCH0_HARQ_BUNDLE':'one physically decoded format0 HARQ bundle, failure=no_conf. Different denominator from existing MAC PUCCH0_DTX, which increments per HARQ bit after finding HARQ state.','PUSCH_DTX':'one scheduled PUSCH detection attempt, failure=existing signal-vs-noise threshold comparison before overwriting power on DTX.','PBCH':'one active serving-SSB PBCH decode, failure=pbchSuccess!=0, including successful denominator.'},
 'reporting':{'interval_frames':256,'interval_seconds':2.56,'trigger':'first observed record at SFN 0/256/512/768, once per call-site state','rows':'one row per slot ever observed in that event; each row contains all 8 frame phases as total/failure','expected_rows_per_interval':{'PUCCH0':6,'PUSCH':6,'PBCH':1},'upper_bound_slots_per_event':160,'limitations':'Initial partial snapshot and last <=2.56 s may not be represented; reporting is a cumulative approximate snapshot across threads, not a simultaneous atomic window. Read per-tag/per-slot latest rows. Nonzero observations on other slots increase rows.'},
 'validation':{'standalone':'phase-selftest-result.json; -std=gnu11 -O2 -Wall -Wextra -Werror -pthread -fsanitize=address,undefined; enabled/disabled and SFN wrap/bounds/4-thread200k increments passed','gnb_apply_check':'gnb-phase-apply-check.json passed current remote source, read-only git apply --check','ue_apply_check':'ue-phase-apply-check.json passed current remote source during parent-confirmed stopped RF window; no modifications'},
 'deployment':'Root only; re-run git apply --check, apply/build in isolated trees, explicitly inject environment in supervisor, leave default off. Do not combine with full PHY debug logging.',
 'analysis':'parse_phase_diag.py extracts latest counters and normalized failure fractions; compare mixed slots7/17 against full UL8/9/18/19, and compare frame phases with successful denominators.',
 'generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
}
write('phase-diagnostic-design.json',design)
print('Wrote native amplitude, feedback timing, and phase diagnostic design JSON.')
