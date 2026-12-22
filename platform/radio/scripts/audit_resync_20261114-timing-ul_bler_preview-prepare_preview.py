"""Create an isolated review preview; never edits root launchers."""
from pathlib import Path
import hashlib, json, difflib

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
NAMES=('radio_session.py','platform_control.py','run_link_trial.py','run_communication_profile.py','recovery_probe.py','gnb_ul_outcome_diag.py')
baseline={name:(ROOT/name).read_text(encoding='utf-8') for name in NAMES}
text=dict(baseline)
def replace(name,old,new):
    assert text[name].count(old)==1,(name,old[:120],text[name].count(old))
    text[name]=text[name].replace(old,new)

arg="p.add_argument('--ul-bler-target-lower',type=float,choices=[0.05,0.11],help='Explicit native UL BLER lower threshold; upper0.15, configured MCS0..28 and HARQ4 retained')"
for name in NAMES[:4]:
    lines=text[name].splitlines(keepends=True)
    old=next(s for s in lines if "p.add_argument('--gnb-ldpc-iterations'" in s)
    indent=old[:len(old)-len(old.lstrip())]
    replace(name,old,old+indent+arg+'\n')
for name in NAMES[:3]:
    old="if a.gnb_ldpc_iterations is not None:\n assert a.gnb_ul_outcome_diag, 'gNB iteration comparison requires the registered UL diagnostic'\n"
    new="if a.ul_bler_target_lower is not None:\n assert a.gnb_ul_outcome_diag, 'UL BLER comparison requires the registered UL diagnostic'\n"
    if name=='radio_session.py':new+=" assert a.role=='gnb', 'UL BLER option is gNB-only'\n"
    replace(name,old,new+old)

replace('platform_control.py',"   if role=='gnb' and a.gnb_ldpc_iterations is not None: command=command.replace(' > ',f' --gnb-ldpc-iterations {a.gnb_ldpc_iterations} > ',1)\n",
    "   if role=='gnb' and a.gnb_ldpc_iterations is not None: command=command.replace(' > ',f' --gnb-ldpc-iterations {a.gnb_ldpc_iterations} > ',1)\n   if role=='gnb' and a.ul_bler_target_lower is not None: command=command.replace(' > ',f' --ul-bler-target-lower {a.ul_bler_target_lower:.2f} > ',1)\n")
replace('platform_control.py',"     assert observed.get('state_verified') is True,observed\n     print('GNB_UL_OUTCOME_OBSERVATION_INITIALIZED',flush=True)\n",
    "     assert observed.get('state_verified') is True,observed\n     if a.ul_bler_target_lower is not None:\n      adaptation=observed.get('ul_bler_target_verification',{})\n      configured=adaptation.get('observed_config',{})\n      assert adaptation.get('state_verified') is True and adaptation.get('requested')==a.ul_bler_target_lower and configured.get('case')==a.name,observed\n      assert configured.get('effective_config')=={'ul_bler_target_lower':a.ul_bler_target_lower,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4},observed\n     print('GNB_UL_OUTCOME_OBSERVATION_INITIALIZED',flush=True)\n")
for name,indent in [('run_link_trial.py',''),('run_communication_profile.py','    ')]:
    old=indent+"if a.gnb_ldpc_iterations is not None:args+=['--gnb-ldpc-iterations',str(a.gnb_ldpc_iterations)]\n"
    replace(name,old,old+indent+"if a.ul_bler_target_lower is not None:args+=['--ul-bler-target-lower',format(a.ul_bler_target_lower,'.2f')]\n")
replace('radio_session.py',"  config.write_text(configure_gnb_ldpc_iterations(config.read_text(),a.gnb_ldpc_iterations))\n",
    "  config.write_text(configure_gnb_ldpc_iterations(config.read_text(),a.gnb_ldpc_iterations))\n if a.ul_bler_target_lower is not None:\n  from gnb_ul_outcome_diag import configure_ul_bler_target_lower\n  config.write_text(configure_ul_bler_target_lower(config.read_text(),a.ul_bler_target_lower))\n")
replace('radio_session.py'," manifest['gnb_ul_outcome_diag']=ul_outcome_binding(root,work,manifest)\n",
    " manifest['gnb_ul_outcome_diag']=ul_outcome_binding(root,work,manifest)\nif a.ul_bler_target_lower is not None:\n from gnb_ul_outcome_diag import bind_ul_bler_target_lower\n bind_ul_bler_target_lower(manifest,config,a.ul_bler_target_lower)\n")

replace('gnb_ul_outcome_diag.py','def verify_live(root,work,manifest):\n',(HERE/'ul_bler_functions.inc').read_text().rstrip()+'\n\n\ndef verify_live(root,work,manifest):\n')
replace('gnb_ul_outcome_diag.py','    iterations=verify_ldpc_config(root,work,manifest,argv,prior)\n','    iterations=verify_ldpc_config(root,work,manifest,argv,prior)\n    bler=verify_ul_bler_config(root,work,manifest,argv,prior)\n')
replace('gnb_ul_outcome_diag.py',"    if iterations is not None:result['ldpc_iteration_verification']=iterations\n","    if iterations is not None:result['ldpc_iteration_verification']=iterations\n    if bler is not None:result['ul_bler_target_verification']=bler\n")

replace('run_communication_profile.py',"    if (a.gnb_chest_freq is not None or a.gnb_ldpc_iterations is not None) and not a.gnb_ul_outcome_diag:p.error('gNB estimator/decoder requires registered UL diagnostic')\n",
    "    if (a.gnb_chest_freq is not None or a.gnb_ldpc_iterations is not None or a.ul_bler_target_lower is not None) and not a.gnb_ul_outcome_diag:p.error('gNB estimator/decoder/UL BLER option requires registered UL diagnostic')\n")
replace('run_communication_profile.py',"    ldpc=getattr(args,'gnb_ldpc_iterations',None)\n","    ldpc=getattr(args,'gnb_ldpc_iterations',None)\n    lower=getattr(args,'ul_bler_target_lower',None)\n")
replace('run_communication_profile.py',"              proof['live']['ldpc_iteration_verification'].get('observed_config',{}).get('max_ldpc_iterations')==ldpc))\n",
    "              proof['live']['ldpc_iteration_verification'].get('observed_config',{}).get('max_ldpc_iterations')==ldpc)) and\n           (lower is None or (proof['live'].get('ul_bler_target_verification',{}).get('state_verified') is True and\n              proof['live']['ul_bler_target_verification'].get('requested')==lower and\n              proof['live']['ul_bler_target_verification'].get('observed_config',{}).get('case')==case and\n              proof['live']['ul_bler_target_verification'].get('observed_config',{}).get('effective_config')==\n                {'ul_bler_target_lower':lower,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4}))\n")
replace('run_communication_profile.py',"            'gnb_chest_freq':chest,'gnb_ldpc_iterations':ldpc,'gnb_ul_outcome_final_verified':ul_verified if ul_requested else None,\n",
    "            'gnb_chest_freq':chest,'gnb_ldpc_iterations':ldpc,'gnb_ul_outcome_final_verified':ul_verified if ul_requested else None,\n            **({'ul_bler_target_lower':lower,'ul_bler_target_upper':0.15,'ul_configured_mcs_range':[0,28],'ul_harq_round_max':4} if lower is not None else {}),\n")
replace('recovery_probe.py',"                    assert decoder.get('state_verified') is True and decoder.get('requested')==expected and decoder.get('observed_config',{}).get('max_ldpc_iterations')==expected,diag\n",
    "                    assert decoder.get('state_verified') is True and decoder.get('requested')==expected and decoder.get('observed_config',{}).get('max_ldpc_iterations')==expected,diag\n                if '--ul-bler-target-lower' in original_args:\n                    expected=float(original_args[original_args.index('--ul-bler-target-lower')+1])\n                    adaptation=diag.get('ul_bler_target_verification',{})\n                    observed=adaptation.get('observed_config',{})\n                    assert adaptation.get('state_verified') is True and adaptation.get('requested')==expected and observed.get('case')==current,diag\n                    assert observed.get('effective_config')=={'ul_bler_target_lower':expected,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4},diag\n")
patch=''
for name in NAMES:
    compile(text[name],name,'exec')
    (HERE/name).write_text(text[name],encoding='utf-8',newline='\n')
    patch+=''.join(difflib.unified_diff(baseline[name].splitlines(True),text[name].splitlines(True),fromfile='a/'+name,tofile='b/'+name))
(HERE/'ul-bler-lower-config.patch').write_text(patch,encoding='utf-8',newline='\n')
manifest={name:{'baseline_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'candidate_sha256':hashlib.sha256((HERE/name).read_bytes()).hexdigest()} for name in NAMES}
(HERE/'file-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps({'status':'local_preview_only','files':len(NAMES),'patch_sha256':hashlib.sha256(patch.encode()).hexdigest()}))
