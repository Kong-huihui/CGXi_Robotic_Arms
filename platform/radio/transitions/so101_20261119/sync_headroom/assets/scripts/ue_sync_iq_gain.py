"""Bind the registered, default-off sync-private-copy gain to an actual UE run."""
import hashlib
import json
import os
from pathlib import Path
import re

ROOT=Path('/home/kong/fix_oran/hardware_migration_20261113')
MODE='sync-private-copy-headroom-x2-business-rx1'
ENV='DPDKRF_UE_SYNC_IQ_GAIN'


def validate_cli(args,platform=False):
    assert platform or args.role=='ue'
    assert args.ue_software_fo and args.ue_control_reliable and args.dpdk_haswell
    assert args.rx_shift==1 and args.rx_after_sync_shift is None and not args.rx_headroom
    assert args.cont_fo_comp==1 and not args.ue_reference and not args.gnb_reference
    assert not args.ue_pipeline_variant and not args.reference_current_io
    assert (getattr(args,'ue_driver',None) or args.driver)=='rebuilt'


def registry(root,gain=2):
    assert type(gain) is int and gain in (2,4)
    mode=f'sync-private-copy-headroom-x{gain}-business-rx1'
    assert root==ROOT and root.resolve()==root
    path=root/f'configs/ue-sync-iq-gain{gain}-registry.json'
    assert path.is_file() and not path.is_symlink()
    data=path.read_bytes();item=json.loads(data)
    assert item['schema']==1 and item['mode']==mode and item['gain']==gain
    assert item['resync_source_sha256']=='90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461'
    required={str(root/'ran/build-dpdkrf/nr-uesoftmodem'),str(root/'ran/executables/nr-ue.c'),
              str(root/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c')}
    assert required<=set(item['files'])
    assert item['files'][str(root/'ran/executables/nr-ue.c')]==item['resync_source_sha256']
    for name,digest in item['files'].items():
        file=Path(name)
        assert file.is_relative_to(root) and file.resolve()==file and not file.is_symlink()
        assert re.fullmatch('[0-9a-f]{64}',digest)
        assert hashlib.sha256(file.read_bytes()).hexdigest()==digest,'Registered sync candidate changed: '+name
    return item,hashlib.sha256(data).hexdigest()


def launch_binding(root,work,manifest):
    gain=int(manifest['env'][ENV]);item,digest=registry(root,gain)
    assert work.parent==root/'private' and work.resolve()==work
    assert manifest['role']=='ue' and manifest['env'].get(ENV)==str(gain)
    assert manifest['env'].get('DPDKRF_RX_SHIFT')=='1'
    assert manifest['experiment_options']['ue_software_fo']
    exe=str(root/'ran/build-dpdkrf/nr-uesoftmodem')
    assert manifest['files'][exe]==item['files'][exe]
    return {'mode':item['mode'],'case':work.name,'gain':gain,'registry_sha256':digest,
            'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'main_sha256':item['files'][exe],
            'scope':'Sync-private-copy integer gain only; unchanged business RX1, detection thresholds and CRC'}


def verify_log(text,gain=2):
    assert type(gain) is int and gain in (2,4)
    marker='DPDKRF_UE_SYNC_IQ_GAIN'
    fields=['requested_gain','gain','samples','clipped_components','components','input_rx_shift','effective_shift',
            'peak_input','peak_output','antenna','gscn']
    pattern=marker+' '+' '.join(key+r'=(\d+)' for key in fields)
    rows=[]
    errors=[]
    clean=re.sub(r'\x1b\[[0-9;]*m','',text)
    for line in clean.splitlines():
        if marker not in line:continue
        match=re.fullmatch(pattern,line[line.index(marker):].strip())
        if not match:
            errors.append('Malformed or incomplete synchronization-gain record')
            continue
        rows.append(dict(zip(fields,map(int,match.groups()))))
    if not rows:errors.append('No actual sync-private-copy gain operation logged')
    def selected(peak):
        actual=gain
        while actual>1 and peak>32767//actual:actual//=2
        return actual
    if any(r['requested_gain']!=gain or r['gain']!=selected(r['peak_input']) or r['samples']!=2457600 for r in rows):errors.append('Unexpected synchronization gain or sample count')
    if any(r['clipped_components'] for r in rows):errors.append('Sync-private-copy saturation observed')
    if any(r['components']!=2*r['samples'] or r['input_rx_shift']!=1 or r['effective_shift']!={1:1,2:2,4:3}.get(r['gain'])
           or r['antenna']!=0 or r['gscn']!=0 for r in rows):errors.append('Synchronization-copy layout or scaling differs from registered profile')
    if any(not 0<r['peak_input']<=32768 or r['peak_output']!=r['gain']*r['peak_input'] or r['peak_output']>32768 for r in rows):errors.append('Synchronization-copy range is invalid or not exactly scaled')
    return {'state_verified':not errors,'errors':errors,'mode':f'sync-private-copy-headroom-x{gain}-business-rx1','operations':rows,
            'scope':'Observed integer scaling and clipping count; not RF SNR, CRC or connection proof'}


def verify_live(root,work,manifest,text):
    binding=manifest['ue_sync_iq_gain'];gain=int(manifest['env'][ENV]);item,digest=registry(root,gain)
    assert binding['mode']==item['mode'] and binding['gain']==gain and binding['case']==work.name and binding['registry_sha256']==digest
    assert binding['helper_sha256']==hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    assert manifest['env'].get(ENV)==str(gain)
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
    start=lambda:int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    assert pid==binding['pid'] and start()==binding['start_ticks']
    exe=root/'ran/build-dpdkrf/nr-uesoftmodem'
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert binding['main_sha256']==item['files'][str(exe)]==manifest['files'][str(exe)]
    actual_env=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
    assert actual_env.get(ENV.encode())==str(gain).encode() and actual_env.get(b'DPDKRF_RX_SHIFT')==b'1'
    assert (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[x.encode() for x in manifest['command'][3:]]
    info=(work/'radio.log').stat();assert [info.st_dev,info.st_ino]==binding['log_identity']
    for number in ('1','2'):
        attached=(proc/'fd'/number).stat();assert (attached.st_dev,attached.st_ino)==(info.st_dev,info.st_ino)
    result=verify_log(text,gain)
    assert start()==binding['start_ticks'] and (proc/'exe').resolve()==exe
    result['identity']={'pid':pid,'start_ticks':binding['start_ticks'],'main_sha256':binding['main_sha256']}
    return result
