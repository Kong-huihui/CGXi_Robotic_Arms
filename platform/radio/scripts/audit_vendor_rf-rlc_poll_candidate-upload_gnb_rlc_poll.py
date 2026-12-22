"""Default is a local plan only; --upload-plan stages read-only helpers.

--execute is the separately authorized maintenance-window action: preflight,
three-command build and verification. Any failed apply is followed immediately
by strict rollback, provided the stage has a complete backup/current record.
Never starts, stops or signals a radio. Never installs/changes launcher scripts.
"""
import argparse
import hashlib
import json
from pathlib import Path,PurePosixPath
import re
import shlex
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
from guarded_gnb_rlc_poll import AFTER_SOURCE,COMMAND_SHAS

B=Path(__file__).parent
ROOT=PurePosixPath('/home/yuzhuo/fix_oran/hardware_migration_20261113')
DELIVERY=ROOT/'rlc-poll-highest-v2-delivery'
FILES={
 'nr_rlc_entity_am.c':B/'candidate_v2/nr_rlc_entity_am.c',
 'guarded_gnb_rlc_poll.py':B/'guarded_gnb_rlc_poll.py',
 'actual-ninja-three-command-plan.json':B/'actual-ninja-three-command-plan.json',
 'verify_gnb_rlc_poll.py':B/'verify_gnb_rlc_poll.py',
}

def sha(data):return hashlib.sha256(data).hexdigest()

def run(client,argv,timeout=90):
    command=' '.join(shlex.quote(str(x)) for x in argv)
    _,out,err=client.exec_command(command,timeout=timeout)
    stdout,stderr=out.read().decode(),err.read().decode()
    return {'returncode':out.channel.recv_exit_status(),'stdout':stdout,'stderr':stderr}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--upload-plan',action='store_true')
    mode.add_argument('--execute',action='store_true')
    p.add_argument('--stage',default='rlc-poll-highest-v2-initial')
    p.add_argument('--cpu',type=int,default=2)
    a=p.parse_args()
    if not re.fullmatch(r'rlc-poll-highest-v2-[A-Za-z0-9_-]+',a.stage):raise SystemExit('Invalid stage basename')
    payload={name:path.read_bytes() for name,path in FILES.items()}
    hashes={name:sha(data) for name,data in payload.items()}
    if hashes['nr_rlc_entity_am.c']!=AFTER_SOURCE:raise SystemExit('Candidate SHA mismatch')
    fixed=json.loads(payload['actual-ninja-three-command-plan.json'])
    if [x['command_sha256'] for x in fixed['commands']]!=COMMAND_SHAS:raise SystemExit('Reviewed command list mismatch')
    stage=ROOT/'candidates'/a.stage
    report={'delivery':str(DELIVERY),'stage':str(stage),'payload_sha256':hashes,
            'execute_requested':a.execute,'upload_plan_requested':a.upload_plan,
            'no_rf_actions':True,'runtime_gate_destination_for_parent':str(ROOT/'scripts/verify_gnb_rlc_poll.py')}
    if not (a.upload_plan or a.execute):print(json.dumps(report,indent=2));return
    client=connect('gnb')
    apply_started=False
    try:
        sftp=client.open_sftp()
        try:sftp.mkdir(str(DELIVERY),mode=0o700)
        except OSError:sftp.stat(str(DELIVERY))
        for name,data in payload.items():
            target=str(DELIVERY/name)
            try:
                with sftp.open(target,'rb') as f:existing=f.read()
            except FileNotFoundError:existing=None
            if existing is not None and sha(existing)!=hashes[name]:
                raise RuntimeError('Existing reviewed delivery differs; refuse overwrite: '+name)
            if existing is None:
                with sftp.open(target,'wx') as f:f.write(data)
            with sftp.open(target,'rb') as f:
                if sha(f.read())!=hashes[name]:raise RuntimeError('Upload verification failed')
        sftp.close()
        base=['sudo','-n','python3',DELIVERY/'guarded_gnb_rlc_poll.py']
        common=['--candidate',DELIVERY/'nr_rlc_entity_am.c','--stage',stage,'--cpu',str(a.cpu)]
        plan=run(client,base+['plan']+common)
        report['preflight']=plan
        if plan['returncode']:raise RuntimeError('Read-only remote preflight failed')
        parsed=json.loads(plan['stdout'])
        if [x['command_sha256'] for x in parsed['commands']]!=COMMAND_SHAS:
            raise RuntimeError('Remote actual commands differ from reviewed commands')
        report['commands_sha256']=COMMAND_SHAS
        report['running_radios_at_plan']=parsed['running_radios']
        if not a.execute:
            report['phase']='uploaded_and_read_only_plan_passed'
        else:
            if parsed['running_radios']:
                raise RuntimeError('RF is active; no apply or rollback was attempted')
            # The guarded helper repeats RF/build-process checks and owns backups.
            apply_started=True
            result=run(client,base+['apply']+common+['--execute'],timeout=900)
            report['apply']=result
            if result['returncode']:
                raise RuntimeError('Apply failed; strict rollback is required')
            summary=json.loads(result['stdout'].splitlines()[-1])
            if summary.get('phase')!='complete' or summary.get('source_sha256')!=AFTER_SOURCE:
                raise RuntimeError('Unexpected apply receipt; strict rollback is required')
            report['phase']='applied_no_rf_started'
            report['main_sha256']=summary['main_sha256']
            # Gate is staged, not installed over parent-owned scripts. Parent
            # deploys its reviewed launcher + exact gate file together.
            report['runtime_gate_staged_only']=True
    except BaseException as exc:
        report['error']=type(exc).__name__+': '+str(exc)
        if apply_started and report.get('phase')!='applied_no_rf_started':
            report['phase']='apply_failed_rollback_attempted'
            try:
                # Also runs after a transport/read timeout. If a compiler is
                # still active, strict no-build guard refuses rollback; do not
                # kill it or assume the disconnected apply has terminated.
                rollback=run(client,base+['rollback','--stage',stage,'--execute'],timeout=180)
                report['rollback']=rollback
                report['rf_restart_forbidden']=rollback['returncode']!=0
            except BaseException as rollback_exc:
                report['rollback_error']=type(rollback_exc).__name__+': '+str(rollback_exc)
                report['rf_restart_forbidden']=True
        raise
    finally:
        client.close()
        path=B/('upload-execution-'+str(time.time_ns())+'.json')
        path.write_text(json.dumps(report,indent=2),encoding='utf-8')
        public={k:v for k,v in report.items() if k not in ('preflight','apply','rollback')}
        public['full_receipt']=str(path)
        print(json.dumps(public),flush=True)

if __name__=='__main__':main()
