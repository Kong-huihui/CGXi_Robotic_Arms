"""Back up only reviewed source, component identities and aggregate evidence to the radio branch."""
import hashlib,io,json,shlex,sys
from pathlib import Path
A=Path(__file__).resolve().parent
W=A.parents[1];sys.path.insert(0,str(W))
from remote_ops import connect
R='/home/yuzhuo/fix_oran/hardware_migration_20261113'
base='transitions/so101_20261119/online_search/'
names=['blind_ssb.h','replay.c','replay.py','native-replay.json','prepare_build.py','prepare_release.py',
       'nr_initial_sync.c','oai_sync_private_iq.h','source-plan.json','test_scale.c','compilation-summary.json',
       'build_isolated.py','run_build.py','prepare_install.py','install.py','run_install.py','install-plan.json','checkpoint.py']
for n in ['installation.json','live-results.json','README.md','restore.py','result.py','report.py','latency.json','release.json','safe_install.py','pdcch_config.py','pdcch-plan.json','gnb_radio_session.py','shadow_native.py']:
    if (A/n).is_file():names.append(n)
for n in ('camera_light.py','camera-light.json','camera-light-final.json','radio-diagnosis.json','radio_diagnosis.py'):
    if (A/n).exists():names.append(n)
for n in ('fragment_feedback.py','packet_stages.py','check_xml.py','dds_identity.py','dds-reader-test.json','recovery_case.py','recovery_results.py','recovery-proof.json','manual_shadow.py','manual-shadow-receipt.json'):
    if (A/n).exists():names.append(n)
names.extend(sorted(p.name for pattern in ('blind*-feedback.json','blind*-stages.json','blind*-dds.json','blind*-stop.json','bbr-route-test.json','check_bbr_route.py') for p in A.glob(pattern)))
files={base+n:A/n for n in names}
for name in ('iq56-offline.json','iq56-frequency.json','inspect_cold_iq.py','snapshot_targeted.py','manual-shadow-repeat.json'):
    if (A/name).is_file():files[base+name]=A/name
for n in ['test_guard_heartbeat.py','guard-heartbeat-test.json','guard-stop-54.json']:
    if (A/n).is_file():files[base+n]=A/n
target=A.parent/'online_recovery'
for n in ['prepare.py','build_isolated.py','nr_initial_sync.c','oai_sync_private_iq.h','source-plan.json','test_scale.c','prepare_install.py','install.py','install-plan.json','run_install.py','run_build.py','installation.json','compilation-summary.json','idle_grants.py','idle-plan.json','gnb_radio_session.py']:
    if (target/n).exists():files['transitions/so101_20261119/online_recovery/'+n]=target/n
for p in (target/'assets').rglob('*'):
    if p.is_file():files['transitions/so101_20261119/online_recovery/'+p.relative_to(target).as_posix()]=p
for n in ['gnb_two_al8.py','al8-plan.json']:
    if (target/n).exists():files['transitions/so101_20261119/online_recovery/'+n]=target/n
for name in ['so101_radio_profile.py','platform_control.py','run_so101_on_dpdkrf.py']:
    files[base+'controller/'+name]=W/name
for p in (A/'assets').rglob('*'):
    if p.is_file():files[base+p.relative_to(A).as_posix()]=p
for name,p in [('MIGRATION_STATUS.md',W/'MIGRATION_STATUS.md'),('RADIO_RUNBOOK.md',W/'RADIO_RUNBOOK.md')]:
    if (A/'live-results.json').exists():files['docs/'+name]=p
if (A/'live-results.json').exists():files['evidence/audit_resync_20261114-ACTIVE_STATE.json']=W/'audit_resync_20261114/ACTIVE_STATE.json'
c=connect('gnb')
try:
    def run(args):
        _,o,e=c.exec_command(shlex.join(args),timeout=45);r=o.read().decode().strip()
        assert o.channel.recv_exit_status()==0,e.read().decode()[-600:];return r
    git=['git','-C',R]
    assert run(git+['branch','--show-current'])=='experiment/dpdkrf-migration-20261113'
    assert not run(git+['diff','--cached','--name-only'])
    with c.open_sftp() as sf:
        for parent in sorted({str(Path(p).parent.as_posix()) for p in files}):
            run(['mkdir','-p',R+'/'+parent])
        for n,p in files.items():sf.putfo(io.BytesIO(p.read_bytes().replace(b'\r\n',b'\n')),R+'/'+n)
    stage=list(files)
    if (A/'pdcch-plan.json').exists():
        launcher='scripts/radio_session.py'
        actual=run(['sha256sum',R+'/'+launcher]).split()[0]
        known=[json.loads((A/'pdcch-plan.json').read_bytes())['after']]
        if (target/'idle-plan.json').is_file():known.append(json.loads((target/'idle-plan.json').read_bytes())['after'])
        if (target/'al8-plan.json').is_file():known.append(json.loads((target/'al8-plan.json').read_bytes())['after'])
        assert actual in known
        stage.append(launcher)
    run(git+['add','--',*stage]);run(git+['diff','--cached','--check'])
    run(git+['commit','-m',sys.argv[1]])
    print(run(git+['rev-parse','HEAD']))
finally:c.close()
