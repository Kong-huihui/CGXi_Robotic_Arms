"""Generate local previews/diff only; never modify the supplied launcher root.

The runtime template is sealed separately after a real isolated main build and
existing identity-gate registration. This patch does not weaken those gates.
"""
from pathlib import Path
import argparse, ast, difflib, hashlib, json

def transform(name,text):
    def add(old,new):
        nonlocal text
        if text.count(old)!=1:raise ValueError(f'{name}: anchor not unique: {old[:100]}')
        text=text.replace(old,new)
    if name=='radio_session.py':
        anchor="p.add_argument('--ue-fo-phase-continuous',action='store_true',help='Registered default-off cumulative-block-phase oscillator candidate')\n"
        add(anchor,anchor+"p.add_argument('--ue-private-llr-capture',action='store_true',help='Private bounded RV0 LLR diagnostic; not throughput acceptance')\n")
        anchor="if a.ue_fo_phase_continuous:\n from ue_fo_phase_continuous import validate_cli\n validate_cli(a,platform=False)\n"
        add(anchor,anchor+"if a.ue_private_llr_capture:\n from private_llr_runtime import validate_cli as validate_llr_cli\n validate_llr_cli(a,platform=False)\n")
        anchor="env=os.environ.copy()\n"
        add(anchor,anchor+"for key in ('OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR'): env.pop(key,None)\n")
        anchor="capture_binding=None\n"
        add(anchor,"llr_binding=None\nif a.ue_private_llr_capture:\n from private_llr_runtime import activate as activate_llr\n llr_binding=activate_llr(root,work,a,env)\n"+anchor)
        add("or k in ('LD_LIBRARY_PATH','OAI_FO_PHASE_CONTINUOUS')","or k.startswith('OAI_PRIVATE_LLR_') or k in ('LD_LIBRARY_PATH','OAI_FO_PHASE_CONTINUOUS')")
        anchor="if capture_binding:\n manifest['prach_capture']=capture_binding\n manifest['experiment_options']['prach_capture']=True\n"
        add(anchor,anchor+"if llr_binding:\n from private_llr_runtime import launch_binding as llr_launch_binding\n manifest['experiment_options']['ue_private_llr_capture']=True\n manifest['private_llr_capture']=llr_launch_binding(root,work,manifest,llr_binding)\n")
        anchor="  if a.ue_fo_phase_continuous:\n   manifest['ue_fo_phase_continuous'].update(process_binding(proc.pid,out))\n"
        add(anchor,anchor+"  if a.ue_private_llr_capture:\n   manifest['private_llr_capture'].update(process_binding(proc.pid,out))\n")
    elif name=='platform_control.py':
        anchor="p.add_argument('--ue-fo-phase-continuous',action='store_true')\n"
        add(anchor,anchor+"p.add_argument('--ue-private-llr-capture',action='store_true')\n")
        anchor="if a.ue_fo_phase_continuous:\n from ue_fo_phase_continuous import validate_cli as validate_fo_phase_cli\n validate_fo_phase_cli(a,platform=True)\n"
        add(anchor,anchor+"if a.ue_private_llr_capture:\n from private_llr_runtime import validate_cli as validate_llr_cli\n validate_llr_cli(a,platform=True)\n")
        anchor="   if role=='ue' and a.ue_fo_phase_continuous: command=command.replace(' > ',' --ue-fo-phase-continuous > ',1)\n"
        add(anchor,anchor+"   if role=='ue' and a.ue_private_llr_capture: command=command.replace(' > ',' --ue-private-llr-capture > ',1)\n")
    elif name=='run_link_trial.py':
        anchor="p.add_argument('--fo-phase-continuous',action='store_true',help='Registered cumulative block-phase candidate')\n"
        add(anchor,anchor+"p.add_argument('--private-llr-capture',action='store_true',help='Bounded private diagnostic; requires explicit inputshift0')\n")
        anchor="if a.fo_phase_continuous:assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and not a.prach_capture and not a.iq_diagnostics\n"
        add(anchor,anchor+"if a.private_llr_capture:\n    assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and a.fixed_rx_shift==1\n    assert a.ldpc_input_shift==0 and not a.prach_capture and not a.iq_diagnostics and not a.gnb_reference and not a.reference_reliable_v2\n    assert a.no_harq_trace, 'Disable HARQ trace to identify the bounded LLR collector without changing capture code'\n    assert a.recovery_cycles==0, 'Capture must be a separate bounded diagnostic case'\n    assert not a.pre_recovery_tcp_seconds and not a.followup_congestion, 'Capture excludes additional measurement phases'\n")
        anchor="if a.fo_phase_continuous:args+=['--ue-fo-phase-continuous']\n"
        add(anchor,anchor+"if a.private_llr_capture:args+=['--ue-private-llr-capture']\n")
    elif name=='verify_ue_control.py':
        anchor="    worker_profile=manifest.get('experiment_options',{}).get('ue_worker_profile')\n"
        add(anchor,"    if manifest.get('experiment_options',{}).get('ue_private_llr_capture'):\n        from private_llr_runtime import verify_live as verify_llr_live,save_live_proof\n        llr=verify_llr_live(root,work,manifest,text)\n        result['private_llr_capture_verification']=llr\n        if not llr['state_verified']:\n            result['state_verified']=False\n            result['errors'].extend(llr['errors'])\n        else:\n            result['private_llr_live_proof']=save_live_proof(work,llr)\n    else:\n        assert not any(k in manifest['env'] for k in ('OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR')), 'Unregistered private LLR capture'\n        from private_llr_runtime import matches_registered_main,verify_off as verify_llr_off\n        if matches_registered_main(manifest):\n            result['private_llr_disabled_verification']=verify_llr_off(root,work,manifest,text)\n"+anchor)
    elif name=='run_controlled_case.py':
        anchor="  if continuity_cases:\n   # Five-second samplers finish when the owned radio exits.\n"
        add(anchor,"  if '--ue-private-llr-capture' in a.radio_options:\n   # Runs only after both-radio cleanup and UPF restoration attempts. Any\n   # diagnostic failure is recorded, never allowed to bypass those operations.\n   try:\n    llr_result=persistent_run('ue',shlex.join(['sudo','-n','python3','/home/kong/fix_oran/hardware_migration_20261113/scripts/private_llr_runtime.py','--case',a.name,'--postflight']),20)\n    outcome['private_llr_postflight']=llr_result\n   except Exception as error:\n    outcome['private_llr_postflight']={'error':type(error).__name__+': '+str(error)}\n"+anchor)
    else:raise ValueError('Unknown target '+name)
    ast.parse(text,filename=name)
    return text

def prepare(root,out):
    out.mkdir(parents=True,exist_ok=False);preview=out/'preview';preview.mkdir();patch=[];proof={}
    for name in ('radio_session.py','platform_control.py','run_link_trial.py','verify_ue_control.py','run_controlled_case.py'):
        raw=(root/name).read_bytes();old=raw.decode();new=transform(name,old.replace('\r\n','\n'))
        (preview/name).write_bytes(new.encode())
        proof[name]={'source_sha256':hashlib.sha256(raw).hexdigest(),'preview_sha256':hashlib.sha256(new.encode()).hexdigest()}
        patch.extend(difflib.unified_diff(old.replace('\r\n','\n').splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
    target=out/'launcher-capture.patch';target.write_bytes(''.join(patch).encode())
    proof={'files':proof,'patch_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'root_modified':False,
       'runtime_template_unsealed':True,'postflight_finalization':'Postflight writes provenance only; run finalize_capture.py and batch_replay.py after private download.',
       'installation_requirement':'First register every existing main/helper gate against the combined executable; seal capture helper to those hashes. Registry/helper-first, executable/source-second rollback.'}
    (out/'patch-manifest.json').write_text(json.dumps(proof,indent=2)+'\n');return proof

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    print(json.dumps(prepare(a.root,a.output),indent=2))
