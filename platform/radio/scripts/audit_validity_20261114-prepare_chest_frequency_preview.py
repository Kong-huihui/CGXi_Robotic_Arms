"""Build a local-only launcher preview; never modifies the root launchers."""
from pathlib import Path
import difflib, hashlib, json

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).with_name('chest_frequency_preview')
OUT.mkdir(exist_ok=True)

def replace(text,old,new):
    assert text.count(old)==1,old
    return text.replace(old,new,1)

def transform(name,t):
    if name in ('radio_session.py','platform_control.py'):
        anchor="p.add_argument('--ue-ldpc-input-shift',"
        line=next(x for x in t.splitlines(True) if x.startswith(anchor))
        t=replace(t,line,line+"p.add_argument('--ue-chest-freq',type=int,choices=[0,1],help='Optional owned UE channel estimation: 0 interpolation (native default), 1 per-PRB average')\n")
        anchor="if a.ue_ldpc_input_shift is not None: assert "
        line=next(x for x in t.splitlines(True) if x.startswith(anchor))
        guard=("if a.ue_chest_freq is not None:\n"
               " assert a.ue_control_reliable and a.ue_sync_iq_gain2 and a.ue_prach_linear_amp is not None\n"
               " assert not a.ue_reference and not a.gnb_reference and not a.ue_pipeline_variant and not a.reference_current_io\n"
               " assert a.dpdk_haswell and (getattr(a,'ue_driver',None) or a.driver)=='rebuilt'\n")
        if name=='radio_session.py':guard+=" assert a.role=='ue'\n"
        t=replace(t,line,line+guard)
        if name=='radio_session.py':
            anchor="if a.role=='ue' and a.ue_ldpc_iterations is not None: args+=['--max-ldpc-iterations',str(a.ue_ldpc_iterations)]\n"
            t=replace(t,anchor,anchor+"if a.role=='ue' and a.ue_chest_freq is not None: args+=['--chest-freq',str(a.ue_chest_freq)]\n")
            anchor="if a.ue_ldpc_input_shift is not None:\n manifest['experiment_options']['ue_ldpc_input_shift']=a.ue_ldpc_input_shift\n manifest['files'][str(build/'libldpc.so')]=hashlib.sha256((build/'libldpc.so').read_bytes()).hexdigest()\n"
            t=replace(t,anchor,anchor+"if a.ue_chest_freq is not None:\n manifest['experiment_options']['ue_chest_freq']=a.ue_chest_freq\n")
        else:
            anchor="   if role=='ue' and a.ue_ldpc_iterations is not None: command=command.replace(' > ',f' --ue-ldpc-iterations {a.ue_ldpc_iterations} > ',1)\n"
            t=replace(t,anchor,anchor+"   if role=='ue' and a.ue_chest_freq is not None: command=command.replace(' > ',f' --ue-chest-freq {a.ue_chest_freq} > ',1)\n")
    elif name=='run_link_trial.py':
        anchor="p.add_argument('--ldpc-input-shift',type=int,choices=[0,1])\n"
        t=replace(t,anchor,anchor+"p.add_argument('--ue-chest-freq',type=int,choices=[0,1],help='Optional owned UE frequency-domain channel estimator; omitted preserves native default0')\n")
        anchor="if a.fo_phase_continuous:assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and not a.prach_capture and not a.iq_diagnostics\n"
        t=replace(t,anchor,anchor+"if a.ue_chest_freq is not None:\n    assert a.prach_linear_amp is not None and a.ue_sync_iq_gain2 and a.software_fo and a.fixed_rx_shift==1\n    assert not a.gnb_reference and not a.reference_reliable_v2\n")
        anchor="if a.fo_phase_continuous:args+=['--ue-fo-phase-continuous']\n"
        t=replace(t,anchor,anchor+"if a.ue_chest_freq is not None:args+=['--ue-chest-freq',str(a.ue_chest_freq)]\n")
    elif name=='verify_ue_control.py':
        anchor="def verify_fo_off_live(root,work,manifest,text):\n"
        pure='''def verify_chest_frequency(manifest,actual_argv,registered_proof):
    """Only verify a requested native argument; this is not an RF-quality proof."""
    requested=manifest.get('experiment_options',{}).get('ue_chest_freq')
    if requested is None:return None
    assert type(requested) is int and requested in (0,1)
    assert manifest['role']=='ue' and manifest['env'].get('DPDKRF_UE_CTRL_RELIABLE')=='1'
    assert manifest['experiment_options'].get('ue_sync_iq_gain2') is True
    assert manifest['experiment_options'].get('ue_prach_linear_amp') in (32,64,128)
    assert registered_proof['state_verified'] is True
    assert registered_proof['identity']['main_sha256']==manifest['ue_prach_linear_amp']['main_sha256']
    command=manifest['command']
    assert len(command)>4 and command[:2]==['taskset','-c']
    assert command[3]=='/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem'
    assert actual_argv==command[3:], 'Actual channel-estimator argv mismatch'
    tokens=[i for i,x in enumerate(actual_argv) if x=='--chest-freq' or x.startswith('--chest-freq=')]
    assert len(tokens)==1 and actual_argv[tokens[0]]=='--chest-freq'
    assert tokens[0]+1<len(actual_argv) and actual_argv[tokens[0]+1]==str(requested)
    return {'state_verified':True,'requested':requested,'observed_native_argument':requested,
            'implementation':'type1-linear-interpolation' if requested==0 else 'type1-per-PRB-average',
            'proof':'Registered main and actual argv; no invented INIT marker or radio-quality claim',
            'identity':registered_proof['identity']}


'''
        t=replace(t,anchor,pure+anchor)
        anchor="    if manifest.get('experiment_options',{}).get('ue_fo_phase_continuous'):\n"
        gate='''    if manifest.get('experiment_options',{}).get('ue_chest_freq') is not None:
        prior=result['prach_digital_reference_verification']
        pid=int((work/'radio.pid').read_text())
        proc=Path('/proc')/str(pid)
        start=lambda:int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
        identity=prior['identity']
        assert pid==identity['pid'] and start()==identity['start_ticks']
        assert (proc/'exe').resolve()==root/'ran/build-dpdkrf/nr-uesoftmodem' and (proc/'cwd').resolve()==work
        logstat=(work/'radio.log').stat()
        for fd in ('1','2'):
            attached=(proc/'fd'/fd).stat()
            assert (attached.st_dev,attached.st_ino)==(logstat.st_dev,logstat.st_ino)
        actual=[x.decode() for x in (proc/'cmdline').read_bytes().rstrip(b'\\0').split(b'\\0')]
        result['channel_estimator_verification']=verify_chest_frequency(manifest,actual,prior)
        assert start()==identity['start_ticks'] and int((work/'radio.pid').read_text())==pid
'''
        t=replace(t,anchor,gate+anchor)
    return t

def main():
    receipt={'scope':'Local preview only; no root-file changes, RF, SSH, binary, calibration, ARQ or security changes','files':{}}
    patch=[]
    for name in ('radio_session.py','platform_control.py','run_link_trial.py','verify_ue_control.py'):
        old=(ROOT/name).read_text(encoding='utf-8');new=transform(name,old)
        compile(new,name,'exec')
        (OUT/name).write_text(new,encoding='utf-8',newline='\n')
        patch.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
        receipt['files'][name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/name).read_bytes()).hexdigest()}
    pp=OUT/'chest-frequency.patch';pp.write_text(''.join(patch),encoding='utf-8',newline='\n')
    receipt['patch_sha256']=hashlib.sha256(pp.read_bytes()).hexdigest()
    receipt['source_default']={'path':'audit_resync_20261114/phy/sync_replay/private/headers/executables/nr-uesoftmodem.h','lines':'65-66: chest-freq/chest-time defaults0','source_sha256':hashlib.sha256((ROOT/'audit_resync_20261114/phy/sync_replay/private/headers/executables/nr-uesoftmodem.h').read_bytes()).hexdigest()}
    (OUT/'delivery.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt))

if __name__=='__main__':main()
