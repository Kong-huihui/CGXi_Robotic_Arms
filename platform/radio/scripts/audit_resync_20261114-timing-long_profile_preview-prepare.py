"""Local preview only; root files are read, never written."""
from pathlib import Path
import hashlib,json,difflib,py_compile
ROOT=Path(__file__).resolve().parents[3];A=Path(__file__).resolve().parent
def once(s,a,b):
    assert s.count(a)==1,(a,s.count(a));return s.replace(a,b)
changes={}
name='run_communication_profile.py';old=(ROOT/name).read_text(encoding='utf-8');s=old
s=once(s,'from rf_channel_plan import NAME,NAMES','from rf_channel_plan import NAME,NAMES,values')
s=once(s,"choices=[18,19],default=19","choices=[17,18,19],default=19")
s=once(s,"    p.add_argument('--fo-phase-continuous',action='store_true',help='Registered cumulative-block-phase oscillator trial')", """    p.add_argument('--fo-phase-continuous',action='store_true',help='Registered cumulative-block-phase oscillator trial')
    p.add_argument('--ul-lower-band-only',action='store_true')
    p.add_argument('--gnb-ul-outcome-diag',action='store_true')
    p.add_argument('--gnb-chest-freq',type=int,choices=[0,1])
    p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16])
    p.add_argument('--rlc-poll-stage',help='Explicit registered stage; UL diagnostic selects its sealed stage if omitted')""")
s=once(s,"    if a.recovery_cycles and a.direction!='dl':p.error('Recovery validation uses downlink')", """    if a.recovery_cycles and a.direction!='dl':p.error('Recovery validation uses downlink')
    if (a.gnb_chest_freq is not None or a.gnb_ldpc_iterations is not None) and not a.gnb_ul_outcome_diag:p.error('gNB estimator/decoder requires registered UL diagnostic')
    if (a.ul_lower_band_only or a.gnb_ul_outcome_diag) and values(a.rf_plan)['prbs']!=273:p.error('UL resource/diagnostic profile requires273PRB')
    a.rlc_poll_stage=a.rlc_poll_stage or ('rlc-poll-highest-v2-ul-outcome01' if a.gnb_ul_outcome_diag else 'rlc-poll-highest-v2-initial')
    if not re.fullmatch('rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.rlc_poll_stage):p.error('Invalid registered RLC stage')
    if a.gnb_ul_outcome_diag and a.rlc_poll_stage!='rlc-poll-highest-v2-ul-outcome01':p.error('UL diagnostic requires its sealed RLC stage')""")
s=once(s,"'--rlc-poll-stage','rlc-poll-highest-v2-initial','--rlc-poll-highest'","'--rlc-poll-stage',a.rlc_poll_stage,'--rlc-poll-highest'")
s=once(s,"    if a.fo_phase_continuous:args+=['--fo-phase-continuous']", """    if a.fo_phase_continuous:args+=['--fo-phase-continuous']
    if a.ul_lower_band_only:args+=['--ul-lower-band-only']
    if a.gnb_ul_outcome_diag:args+=['--gnb-ul-outcome-diag']
    if a.gnb_chest_freq is not None:args+=['--gnb-chest-freq',str(a.gnb_chest_freq)]
    if a.gnb_ldpc_iterations is not None:args+=['--gnb-ldpc-iterations',str(a.gnb_ldpc_iterations)]""")
s=once(s,"    passed=passed and burst_verified", """    passed=passed and burst_verified
    ul_requested=getattr(args,'gnb_ul_outcome_diag',False)
    ul=outcome.get('gnb_ul_outcome_final',{})
    chest=getattr(args,'gnb_chest_freq',None)
    ldpc=getattr(args,'gnb_ldpc_iterations',None)
    ul_verified=(not ul_requested or (ul.get('passed') is True and set(ul.get('cases',{}))==set(burst_cases)
       and all(proof.get('verified') is True and proof.get('case')==case and
           proof.get('live',{}).get('state_verified') is True and proof['live'].get('case')==case and
           proof.get('final',{}).get('snapshot_present') is True and proof['final'].get('live_identity_verified') is True and proof['final'].get('case')==case and
           (chest is None or (proof['live'].get('channel_estimator_verification',{}).get('state_verified') is True and
              proof['live']['channel_estimator_verification'].get('observed_native_argument')==chest)) and
           (ldpc is None or (proof['live'].get('ldpc_iteration_verification',{}).get('state_verified') is True and
              proof['live']['ldpc_iteration_verification'].get('requested')==ldpc and
              proof['live']['ldpc_iteration_verification'].get('observed_config',{}).get('max_ldpc_iterations')==ldpc))
           for case,proof in ul.get('cases',{}).items())))
    passed=passed and ul_verified""")
s=once(s,"            'fo_phase_continuous':getattr(args,'fo_phase_continuous',False),", """            'fo_phase_continuous':getattr(args,'fo_phase_continuous',False),
            'ul_lower_band_only':getattr(args,'ul_lower_band_only',False),
            'gnb_chest_freq':chest,'gnb_ldpc_iterations':ldpc,'gnb_ul_outcome_final_verified':ul_verified if ul_requested else None,
            'ul_diagnostic_scope':'Requested observation must have live identity and cold export for every gNB generation; CRC rate is diagnostic, not fabricated throughput',""")
changes[name]=(old,s)
name='recovery_probe.py';old=(ROOT/name).read_text(encoding='utf-8');s=old
needle="            # Each post-outage measurement is kept separately, including failures."
s=once(s,needle,"""            # Replayed supervisor argv retains each explicit resource/estimator option.
            # Validate each new generation before its recovery TCP measurement.
            original_args=row['stop']['supervisor_argv']
            if '--gnb-ul-outcome-diag' in original_args:
                checked=run('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/gnb_ul_outcome_diag.py {current}',25)
                assert checked.get('exit')==0,checked
                row['ul_outcome_after_recovery']=json.loads(checked['stdout'])
                diag=row['ul_outcome_after_recovery']
                assert diag.get('state_verified') is True and diag.get('case')==current,diag
                if '--gnb-chest-freq' in original_args:
                    expected=int(original_args[original_args.index('--gnb-chest-freq')+1])
                    estimator=diag.get('channel_estimator_verification',{})
                    assert estimator.get('state_verified') is True and estimator.get('observed_native_argument')==expected,diag
                if '--gnb-ldpc-iterations' in original_args:
                    expected=int(original_args[original_args.index('--gnb-ldpc-iterations')+1])
                    decoder=diag.get('ldpc_iteration_verification',{})
                    assert decoder.get('state_verified') is True and decoder.get('requested')==expected and decoder.get('observed_config',{}).get('max_ldpc_iterations')==expected,diag
"""+needle)
changes[name]=(old,s)
name='run_controlled_case.py';old=(ROOT/name).read_text(encoding='utf-8');s=old
needle="  if '--ue-private-llr-capture' in a.radio_options:"
s=once(s,needle,"""  if '--gnb-ul-outcome-diag' in a.radio_options:
   # Observation postflight follows all stop/restore attempts and never bypasses cleanup.
   final_ul={'passed':False,'cases':{}}
   outcome['gnb_ul_outcome_final']=final_ul
   for radio_case in [a.name,*extra_gnb_cases]:
    try:
     root='/home/yuzhuo/fix_oran/hardware_migration_20261113'
     observed=persistent_run('gnb',f'sudo -n python3 {root}/scripts/gnb_ul_outcome_diag.py {radio_case} --final-only',25)
     final=json.loads(observed['stdout'])
     assert observed.get('exit')==0 and final.get('snapshot_present') is True and final.get('live_identity_verified') is True and final.get('case')==radio_case,final
     previous=persistent_run('gnb',f'sudo -n cat {root}/private/{radio_case}/ul-outcome-verification.json',15)
     live=json.loads(previous['stdout'])
     assert previous.get('exit')==0 and live.get('state_verified') is True and live.get('case')==radio_case,live
     final_ul['cases'][radio_case]={'verified':True,'case':radio_case,'live':live,'final':final}
    except Exception as error:
     final_ul['cases'][radio_case]={'verified':False,'case':radio_case,'error':type(error).__name__+': '+str(error)}
   final_ul['passed']=all(x.get('verified') is True for x in final_ul['cases'].values())
"""+needle)
changes[name]=(old,s)
patch=[];manifest={}
for name,(old,new) in changes.items():
    (A/name).write_text(new,encoding='utf-8',newline='\n');py_compile.compile(str(A/name),doraise=True)
    patch.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
    manifest[name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'after_sha256':hashlib.sha256((A/name).read_bytes()).hexdigest()}
(A/'long-profile-integration.patch').write_text(''.join(patch),encoding='utf-8',newline='\n')
(A/'manifest.json').write_text(json.dumps({'root_edited':False,'files':manifest},indent=2)+'\n',encoding='utf-8')
print(json.dumps(manifest,indent=2))
