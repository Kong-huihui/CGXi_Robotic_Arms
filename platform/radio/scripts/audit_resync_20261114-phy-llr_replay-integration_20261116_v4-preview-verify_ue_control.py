# REFERENCE_RELIABLE_V2_REGISTERED
"""Require real UE control-state replies before accepting a radio session."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path

PREFIX='DPDKRF_UE_CONTROL_STATE '
FIELDS={'rx_hz','tx_hz','rate','rx_gain','tx_att','trigger'}

def verify_ldpc_shift(text,expected):
    assert type(expected)==int and expected in (0,1)
    text=re.sub(r'\x1b\[[0-9;]*m','',text)
    lines=[line for line in text.splitlines() if 'LDPC_INPUT_QUANT' in line]
    records=[]
    for line in lines:
        match=re.search(r'LDPC_INPUT_QUANT shift=([01]) rm_scope=successful task_private=1 negative_rounding=floor filler127=preserved puncture0=preserved\s*$',line)
        if match: records.append(int(match[1]))
    return {'expected':expected,'observed':records,
            'verified':bool(records) and len(records)==len(lines) and all(x==expected for x in records)}


def verify(text,rxgain=30,txgain=0,require_frequency=True,nominal_hz=3349380000):
    assert nominal_hz in (3349380000,3350820000),'Unreviewed nominal RF channel'
    records=[]
    errors=[]
    for line in text.splitlines():
        if PREFIX not in line:
            continue
        try:
            item=json.loads(line.split(PREFIX,1)[1])
        except (ValueError,TypeError):
            errors.append('Malformed control-state JSON')
            continue
        records.append(item)
        expected,observed=item.get('expected'),item.get('observed')
        if not isinstance(expected,dict) or not isinstance(observed,dict):
            errors.append('Missing expected or observed hardware state')
            continue
        if set(expected)!=FIELDS or set(observed)!=FIELDS:
            errors.append('Unexpected hardware state schema')
        if item.get('state_verified') is not True or item.get('mismatch_mask')!=0 or expected!=observed:
            errors.append('Hardware state was not verified')
        q,done=item.get('queued_target'),item.get('completed')
        if type(q)!=int or type(done)!=int or q<1 or done<q:
            errors.append('Control queue did not reach its barrier')
        if any(expected.get(k)!=v for k,v in {
            'rate':1,'rx_gain':[rxgain]*4,'tx_att':[txgain]*4,'trigger':31}.items()):
            errors.append('Hardware state differs from launch settings')
        if item.get('phase')=='startup' and any(expected.get(k)!=nominal_hz for k in ('rx_hz','tx_hz')):
            errors.append('Initial nominal carrier was not confirmed')
        if any(type(expected.get(k))!=int or not nominal_hz-380000<=expected[k]<=nominal_hz+420000 for k in ('rx_hz','tx_hz')):
            errors.append('Carrier is outside the bounded test configuration')
    startup=[x for x in records if x.get('phase')=='startup']
    frequency=[x for x in records if x.get('phase')=='frequency']
    if not startup:
        errors.append('No verified startup hardware reply')
    if require_frequency:
        requested=[tuple(map(int,m)) for m in re.findall(r'1freq\s*=\s*(\d+)\s+(\d+)',text)]
        if not frequency or not requested:
            errors.append('No frequency correction request and verified reply')
        elif tuple(frequency[-1].get('expected',{}).get(k) for k in ('rx_hz','tx_hz'))!=requested[-1]:
            errors.append('Last frequency correction lacks a matching hardware reply')
    if 'DPDKRF_UE_CONTROL_FAILURE' in text:
        errors.append('Driver reported a control failure')
    return {'state_verified':not errors,'errors':sorted(set(errors)),
            'records':records,'require_frequency':require_frequency,
            'scope':'Observed hardware target-state verification; protocol has no echoed transaction ID.'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case')
    args=parser.parse_args()
    assert re.fullmatch('[A-Za-z0-9_-]+',args.case)
    root=Path(__file__).resolve().parents[1]
    assert root==Path('/home/kong/fix_oran/hardware_migration_20261113')
    work=root/'private'/args.case
    manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']=='ue'
    from rf_channel_plan import verify_binding
    nominal_hz=verify_binding(manifest['rf_channel_plan'])
    reference_v2_proof=None
    if manifest.get('reference_reliable_v2'):
        from reference_reliable_v2 import verify_live
        reference_v2_proof=verify_live(root,work,manifest)
    elif any('/reference-ue-bin/' in arg for arg in manifest['command']):
        raise AssertionError('Reliable hardware gate refuses an unregistered reference UE')

    assert manifest['env'].get('DPDKRF_UE_CTRL_RELIABLE')=='1'
    command=manifest['command']
    def option(name):
        return int(command[command.index(name)+1])
    text=(work/'radio.log').read_text(errors='replace')
    if manifest.get('experiment_options',{}).get('ue_software_fo'):
        from ue_software_fo import verify_live as verify_software_fo_live
        result=verify_software_fo_live(root,work,manifest,text,verify)
    else:
        assert '--cont-fo-comp' not in command,'Continuous FO needs its own explicit verification mode'
        result=verify(text,option('--ue-rxgain'),option('--ue-txgain'),nominal_hz=nominal_hz)
    if reference_v2_proof:result['reference_reliable_v2']=reference_v2_proof
    if manifest.get('experiment_options',{}).get('ue_sync_iq_gain2'):
        from ue_sync_iq_gain import verify_live as verify_sync_gain_live
        sync_gain=verify_sync_gain_live(root,work,manifest,text)
        result['sync_private_iq_gain_verification']=sync_gain
        if not sync_gain['state_verified']:
            result['state_verified']=False
            result['errors'].extend(sync_gain['errors'])
    else:
        assert 'DPDKRF_UE_SYNC_IQ_GAIN' not in manifest['env'],'Unregistered synchronization gain'
    if manifest.get('experiment_options',{}).get('ue_prach_linear_amp') is not None:
        from ue_prach_linear_amp import verify_live as verify_prach_amp_live
        prach_amp=verify_prach_amp_live(root,work,manifest,text)
        result['prach_digital_reference_verification']=prach_amp
        if not prach_amp['state_verified']:
            result['state_verified']=False
            result['errors'].extend(prach_amp['errors'])
    else:
        assert 'DPDKRF_PRACH_LINEAR_AMP' not in manifest['env'],'Unregistered PRACH amplitude'
    if manifest.get('experiment_options',{}).get('ue_fo_phase_continuous'):
        from ue_fo_phase_continuous import verify_live as verify_fo_phase_live
        fo_phase=verify_fo_phase_live(root,work,manifest,text)
        result['fo_phase_continuous_verification']=fo_phase
        if not fo_phase['state_verified']:
            result['state_verified']=False
            result['errors'].extend(fo_phase['errors'])
    else:
        assert 'OAI_FO_PHASE_CONTINUOUS' not in manifest['env'],'Unregistered phase-continuous oscillator'
    if manifest.get('experiment_options',{}).get('ue_private_llr_capture'):
        from private_llr_runtime import verify_live as verify_llr_live,save_live_proof
        llr=verify_llr_live(root,work,manifest,text)
        result['private_llr_capture_verification']=llr
        if not llr['state_verified']:
            result['state_verified']=False
            result['errors'].extend(llr['errors'])
        else:
            result['private_llr_live_proof']=save_live_proof(work,llr)
    else:
        assert not any(k in manifest['env'] for k in ('OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR')), 'Unregistered private LLR capture'
        from private_llr_runtime import matches_registered_main,verify_off as verify_llr_off
        if matches_registered_main(manifest):
            result['private_llr_disabled_verification']=verify_llr_off(root,work,manifest,text)
    worker_profile=manifest.get('experiment_options',{}).get('ue_worker_profile')
    if worker_profile:
        expected={'e4':[6,8,10,13],'e6':[6,8,10,13,14,15]}[worker_profile]
        actual=[]
        actors=[]
        radio_pid=int((work/'radio.pid').read_text())
        radio_proc=Path('/proc')/str(radio_pid)
        registered_exes=[Path(x) for x in command if Path(x).name=='nr-uesoftmodem']
        assert len(registered_exes)==1
        executable=registered_exes[0]
        assert (radio_proc/'exe').resolve()==executable.resolve()
        assert (radio_proc/'cwd').resolve()==work.resolve()
        assert hashlib.sha256(executable.read_bytes()).hexdigest()==manifest['files'][str(executable)]
        for task in (radio_proc/'task').iterdir():
            try:
                comm=(task/'comm').read_text().strip()
                if comm in ('DL__actor','UL__actor'):
                    tid=int(task.name)
                    actors.append({'comm':comm,'affinity':sorted(os.sched_getaffinity(tid)),
                        'scheduler':os.sched_getscheduler(tid),'priority':os.sched_getparam(tid).sched_priority})
                match=re.fullmatch(r'Tpool(\d+)_(\d+)',comm)
                if not match: continue
                tid=int(task.name)
                actual.append({'index':int(match[1]),'cpu_name':int(match[2]),
                    'affinity':sorted(os.sched_getaffinity(tid)),
                    'scheduler':os.sched_getscheduler(tid),
                    'priority':os.sched_getparam(tid).sched_priority})
            except (FileNotFoundError,ProcessLookupError):
                continue
        actual.sort(key=lambda item:item['index'])
        workers_ok=(len(actual)==len(expected) and all(
            item['index']==i and item['cpu_name']==cpu and item['affinity']==[cpu]
            and item['scheduler']==os.SCHED_RR and item['priority']==97
            for i,(item,cpu) in enumerate(zip(actual,expected))))
        actors_ok=(sum(x['comm']=='DL__actor' for x in actors)==4
            and sum(x['comm']=='UL__actor' for x in actors)==2
            and all(x['affinity']==list(range(6,12)) and x['scheduler']==os.SCHED_RR and x['priority']==97 for x in actors))
        result['worker_verification']={'profile':worker_profile,'expected':expected,'actual':actual,
            'actors':actors,'actors_verified':actors_ok,'verified':workers_ok and actors_ok}
        if not workers_ok or not actors_ok:
            result['state_verified']=False
            result['errors'].append('Requested worker count/affinity/priority was not applied')
    requested_shift=manifest.get('experiment_options',{}).get('ue_ldpc_input_shift')
    if requested_shift is not None:
        assert manifest['env'].get('DPDKRF_LDPC_INPUT_SHIFT')==str(requested_shift)
        proc=Path('/proc')/(work/'radio.pid').read_text().strip()
        executable=root/'ran/build-dpdkrf/nr-uesoftmodem'
        library=root/'ran/build-dpdkrf/libldpc.so'
        assert (proc/'exe').resolve()==executable and (proc/'cwd').resolve()==work
        assert hashlib.sha256(executable.read_bytes()).hexdigest()==manifest['files'][str(executable)]
        maps=(proc/'maps').read_text()
        mapped={line.split()[-1] for line in maps.splitlines() if 'libldpc.so' in line}
        assert mapped=={str(library)}, 'Unexpected or deleted LDPC library mapping'
        library_sha=hashlib.sha256(library.read_bytes()).hexdigest()
        assert library_sha==manifest['files'][str(library)], 'LDPC library changed after launch'
        shifted=verify_ldpc_shift(text,requested_shift)
        shifted.update({'mapped_library':str(library),'library_sha256':library_sha})
        result['ldpc_input_shift_verification']=shifted
        if not shifted['verified']:
            result['state_verified']=False
            result['errors'].append('Requested LDPC input scaling was not confirmed by library initialization')
    if manifest['env'].get('DPDKRF_UE_ALIGNED_TX_LAYOUT')=='1':
        enabled='DPDKRF_UE_ALIGNED_TX_LAYOUT enabled=1 expected_delay_samples=1473' in text
        result['paired_tx_layout_enabled']=enabled
        if not enabled:
            result['state_verified']=False
            result['errors'].append('Requested paired TX layout was not activated')
    result['case']=args.case
    (work/'control-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['state_verified'] else 2)

if __name__=='__main__':
    main()
