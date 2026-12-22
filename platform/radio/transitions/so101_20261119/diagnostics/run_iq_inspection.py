"""Bounded gNB broadcast plus generation-checked raw UE capture. No throughput claim."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import time
from remote_ops import connect
from rf_channel_plan import NAME,values

# Registered scratch probe binaries support only these two plans.
# A new radio plan must not silently expand their CLI or binary proof.
IQ_PROBE_PLANS=(NAME,'n78-80mhz-334938-20261114')

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('case');p.add_argument('--rf-plan',choices=IQ_PROBE_PLANS,default=NAME)
p.add_argument('--raw-mbuf-evidence',action='store_true')
p.add_argument('--gnb-idle',action='store_true',help='Sample background with the owned gNB process absent')
a=p.parse_args();assert re.fullmatch('[A-Za-z0-9_-]+',a.case)
G='/home/yuzhuo/fix_oran/hardware_migration_20261113'
U='/home/kong/fix_oran/hardware_migration_20261113'
registration_path=('audit_resync_20261114/phy/iq_mbuf/scratch-build.json' if a.raw_mbuf_evidence
                   else 'audit_validity_20261114/iq-capture-scratch-build.json')
registration=json.loads(Path(registration_path).read_text())
probe=registration['executable'];expected=registration['executable_sha256']
assert probe==U+('/private/iq-capture-mbuf-v1/ue_iq_capture_mbuf' if a.raw_mbuf_evidence
                 else '/private/iq-capture-current-v1/ue_iq_capture_current')
out=Path('evidence')/(a.case+'-iq-control');out.mkdir(parents=True,exist_ok=False)
raw=Path('private_snapshots/iq_current')/a.case;raw.mkdir(parents=True,exist_ok=False)
result={'case':a.case,'plan':values(a.rf_plan),'started_unix':time.time(),'scope':'Raw receive diagnostic, no throughput or recovery acceptance',
        'raw_mbuf_evidence_requested':a.raw_mbuf_evidence,'probe_sha256':expected}
clients={};pipes={}
bridge='''import sys,json,subprocess
for line in sys.stdin:
 try:
  request=json.loads(line);r=subprocess.run(request['command'],shell=True,capture_output=True,text=True,timeout=request['timeout'])
  value={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
 except Exception as e:value={'error':type(e).__name__+': '+str(e)}
 print(json.dumps(value),flush=True)
'''

def command(role,cmd,timeout=25):
    incoming,outgoing,errors=pipes[role];outgoing.channel.settimeout(timeout+10)
    incoming.write(json.dumps({'command':cmd,'timeout':timeout})+'\n');incoming.flush()
    line=outgoing.readline();assert line,'Bridge closed on '+role
    return json.loads(line)


def checked(role,cmd,timeout=25):
    value=command(role,cmd,timeout)
    assert value.get('exit')==0,{'role':role,'exit':value.get('exit'),'error':value.get('error'),'stderr':value.get('stderr')}
    return value['stdout']


try:
    for role in ('gnb','ue'):
        clients[role]=connect(role);clients[role].get_transport().set_keepalive(10)
        pipes[role]=clients[role].exec_command('python3 -u -c '+shlex.quote(bridge),timeout=20)
        assert checked(role,'true')==''
    result['pre_rf_clock_calibration']={}
    for role in clients:
        before=time.time();remote=float(checked(role,"python3 -c 'import time;print(time.time())'"));after=time.time()
        result['pre_rf_clock_calibration'][role]={'host_ahead_seconds':remote-(before+after)/2,'round_trip_seconds':after-before}
        assert not checked(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true').strip(),'Active radio'
    assert checked('ue','sudo -n sha256sum '+shlex.quote(probe)).split()[0]==expected
    for role,root in [('gnb',G),('ue',U)]:
        assert checked(role,f'sudo -n test ! -e {root}/private/{a.case} && echo NEW').strip()=='NEW'
    # Only obsolete, unmapped own-UE/probe hugepage files are released.
    release=r'''from pathlib import Path
prefixes=('own-uemap_','iqcheckmap_','ueobservemap_','uenormalmap_')
for p in Path('/proc').glob('[0-9]*'):
 try:
  maps=(p/'maps').read_text()
  assert not any('/dev/hugepages/'+x in maps for x in prefixes),'Mapped radio/probe hugepage file'
 except (FileNotFoundError,ProcessLookupError):pass
for prefix in prefixes:
 for f in Path('/dev/hugepages').glob(prefix+'*'):
  if f.name[len(prefix):].isdigit():
   assert f.is_file() and not f.is_symlink();f.unlink()
print('UNMAPPED_OWN_FILES_ONLY')
'''
    checked('ue','sudo -n python3 -c '+shlex.quote(release))
    depcheck='''from pathlib import Path
import hashlib,json
expected=EXPECTED
result={}
for name,digest in expected.items():
 p=Path(name);assert hashlib.sha256(p.read_bytes()).hexdigest()==digest,name
 result[name]={'resolved':str(p.resolve()),'sha256':digest}
print(json.dumps(result))
'''.replace('EXPECTED',repr(registration['deps']))
    result['dependencies']=json.loads(checked('ue','sudo -n python3 -c '+shlex.quote(depcheck)))
    checked('ue',f'mkdir -m 700 {U}/private/{a.case}')
    result['gnb_mode']='idle' if a.gnb_idle else 'broadcast'
    if not a.gnb_idle:
        launch=(f'nohup sudo -n python3 {G}/scripts/radio_session.py gnb {a.case} --seconds 100 '
                f'--security nea2 --driver rebuilt --dpdk-haswell --siso-copy-mode both --burst-tx '
                f'--tx-backoff 26 --force-dl-64qam --dl-max-mcs 19 --rf-plan {a.rf_plan} '
                f'> {G}/private/{a.case}-launch.log 2>&1 < /dev/null & echo $!')
        result['gnb_launch_pid']=int(checked('gnb',launch));print('Started bounded gNB broadcast',flush=True)
        time.sleep(15)
        assert not checked('gnb',f'sudo -n test -f {G}/private/{a.case}/session.json && echo EXITED || true').strip()
        from recovery_probe import STATE,remote
        result['gnb_live_identity']=remote(command,'gnb',STATE,{'root':G,'case':a.case})
        manifest=json.loads(checked('gnb',f'sudo -n cat {G}/private/{a.case}/manifest.json'))
        from rf_channel_plan import verify_binding
        assert verify_binding(manifest['rf_channel_plan'])==values(a.rf_plan)['nominal_hz']
        assert manifest['rf_channel_plan']['name']==a.rf_plan
        result['gnb_channel_plan']=manifest['rf_channel_plan']
    libs=f'{U}/deps-haswell/lib:{U}/driver-source/dpdkrf_v4/linux_drv/OAI_IF:{U}/deps/lib'
    args=[probe,'--rf-plan',a.rf_plan]+(['--raw-mbuf-evidence'] if a.raw_mbuf_evidence else [])+['--','-l','2,4,12','--main-lcore','2','-a','0000:06:00.0','-a','0000:06:00.1',
          '--file-prefix','iqcheck','--socket-mem','3072','--force-max-simd-bitwidth=256']
    cmd=f'cd {U}/private/{a.case} && sudo -n timeout -s INT -k 3 30 env LD_LIBRARY_PATH={libs} '+shlex.join(args)+' > capture.log 2>&1'
    value=command('ue',cmd,38);result['probe_exit']=value.get('exit');result['probe_error']=value.get('error')
    assert value.get('exit') in (0,2),{'probe_exit':value.get('exit'),'probe_error':value.get('error')}
    result['capture']=json.loads(checked('ue',f'sudo -n cat {U}/private/{a.case}/capture.json'))
    result['completed']=True
    print(json.dumps({'probe_exit':value['exit'],'capture':result['capture']}),flush=True)
except BaseException as error:
    result['failure']={'type':type(error).__name__,'message':str(error)}
    raise
finally:
    if a.gnb_idle and 'gnb' in pipes:
        result['gnb_absent_after_capture']=not checked('gnb','pgrep -x nr-softmodem || true').strip()
    if 'gnb_launch_pid' in result and 'gnb' in pipes:
        try:
            from recovery_probe import stop_gnb
            # recovery helper expects the established-run(role,cmd,timeout) interface.
            result['gnb_stop']=stop_gnb(command,a.case)
            result['cleanup']='gnb_supervisor_exited'
        except Exception as error:result['cleanup_error']=str(error)
    # Probe has a bounded alarm/timeout. Check it is gone before retrieving raw data.
    if 'ue' in pipes:
        try:
            inspect='''from pathlib import Path
target=TARGET
for p in Path('/proc').glob('[0-9]*'):
 try:assert str((p/'exe').resolve())!=target,'Probe remains active'
 except (FileNotFoundError,ProcessLookupError):pass
print('PROBE_EXITED')
'''.replace('TARGET',repr(probe))
            assert checked('ue','sudo -n python3 -c '+shlex.quote(inspect)).strip()=='PROBE_EXITED'
            result['probe_exited']=True
        except Exception as error:result['probe_exit_check_error']=str(error)
    if result.get('probe_exited'):
        extra=(['mbuf-evidence.json']+[f'mbuf-{i:02d}.bin' for i in range(8)]+
               [f'ring-packet-{i:02d}-ch{c}.iq16' for i in range(8) for c in range(2)]) if a.raw_mbuf_evidence else []
        for role,root,names in [('ue',U,['capture.json','capture.log','mapped-libraries.txt','packet-validity.u8','rx-channel-0.iq16','rx-channel-1.iq16']+extra),
                                ('gnb',G,['radio.log','manifest.json','session.json'])]:
            if role=='gnb' and a.gnb_idle:continue
            dest=raw/role;dest.mkdir(exist_ok=True)
            for name in names:
                try:
                    _,stream,errors=clients[role].exec_command(f'sudo -n cat {root}/private/{a.case}/{name}',timeout=25)
                    data=stream.read();errors.read()
                    if stream.channel.recv_exit_status()==0:
                        (dest/name).write_bytes(data)
                        result.setdefault('artifacts',{})[role+'/'+name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
                    else:result.setdefault('download_errors',[]).append(role+'/'+name+': unavailable')
                except Exception as error:result.setdefault('download_errors',[]).append(role+'/'+name+': '+type(error).__name__)
    if result.get('completed'):
        try:
            capture=result['capture'];mask=(raw/'ue/packet-validity.u8').read_bytes()
            assert len(mask)==5120 and set(mask)<={0,1}
            assert sum(mask)==capture['categories']['fresh']
            assert capture['plan']==a.rf_plan and capture['nominal_hz']==values(a.rf_plan)['nominal_hz']
            assert capture['samples_per_channel']==4915200 and capture['sample_rate']==122880000
            assert all((raw/'ue'/f'rx-channel-{c}.iq16').stat().st_size==19660800 for c in (0,1))
            log=(raw/'ue/capture.log').read_text(errors='replace')
            assert 'IQ_CAPTURE_COMPLETE ' in log and 'DPDKRF_UE_CONTROL_STATE ' in log
            maps=(raw/'ue/mapped-libraries.txt').read_text()
            mapped={line.split()[-1] for line in maps.splitlines() if line.split()[-1].startswith('/')}
            assert all(item['resolved'] in mapped for item in result['dependencies'].values()),'Recorded dependency absent from maps'
            result['artifacts_verified']=True
            result['all_packets_fresh']=sum(mask)==5120 and result['probe_exit']==0
            if a.raw_mbuf_evidence:
                metadata=json.loads((raw/'ue/mbuf-evidence.json').read_text())
                assert metadata['requested_records']==8 and len(metadata['records'])==8
                assert metadata['first_q']*960==capture['first_sample']
                checks=[]
                offsets=[0,1,31,32,1279,1280,2559,5119]
                full_iq=[(raw/'ue'/f'rx-channel-{c}.iq16').read_bytes() for c in range(2)]
                for i,item in enumerate(metadata['records']):
                    assert item['index']==i and item['capture_state']==2 and item['q']==item['expected_q']
                    assert item['q']==metadata['first_q']+offsets[i]
                    assert item['physical_port']==0 and item['queue']==0
                    packet=(raw/'ue'/f'mbuf-{i:02d}.bin').read_bytes()
                    assert len(packet)==item['pkt_len']==item['copied_bytes']
                    assert (int.from_bytes(packet[42:50],'little')&0xffffffffffff)==item['q']
                    assert len(packet)>=7730 and item['nb_segs']==1 and item['data_len']>=7730
                    assert item['same_q_ring_fresh'] and item['duplicates']==0
                    for c in range(2):
                        part=(raw/'ue'/f'ring-packet-{i:02d}-ch{c}.iq16').read_bytes()
                        assert len(part)==3840
                        assert part==full_iq[c][offsets[i]*3840:(offsets[i]+1)*3840]
                        payload=packet[50+c*3840:50+(c+1)*3840]
                        same=payload==part
                        assert same==item['channels'][c]['payload_matches_ring']
                        checks.append({'index':i,'channel':c,'q':item['q'],'equal':same,
                                       'raw_payload_unique_iq':len(set(payload[j:j+4] for j in range(0,len(payload),4)))})
                result['mbuf_records_verified']=True;result['mbuf_ring_comparisons']=checks
        except BaseException as error:
            result['artifact_validation_error']=str(error)
    result['ended_unix']=time.time()
    try:(out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    finally:
        for client in clients.values():client.close()
