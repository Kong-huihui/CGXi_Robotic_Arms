"""Read-only final RF postflight. Default plan never loads credentials/connects.

--execute requires a completed local case outcome before any SSH connection.
Remote code is sent on stdin to sudo python3 -B -, never uploaded. The existing
UPF helper is hash-verified and invoked with no action flags (its read-only mode).
No signals, apply/restore, sysctl writes, socket writes or process repairs.
"""
from pathlib import Path
import argparse
import concurrent.futures
import hashlib
import json
import re
import shlex
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
HOST_ROOTS={"gnb":"/home/yuzhuo/fix_oran/hardware_migration_20261113",
            "ue":"/home/kong/fix_oran/hardware_migration_20261113"}
GNB_MAIN="8caa7fc67ffd2a29686c7ceced9878a3efc619877ce6a581fa259f87ad9c57a8"
GNB_LOWER="997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8"
UE_MAIN="5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7"


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok,message):
    if not ok:raise ValueError(message)


def validate_outcome(outcome,case):
    require(outcome.get("case")==case,"outcome_case_mismatch")
    require(outcome.get("cleanup")=="owned_supervisors_exited","owned_cleanup_not_complete")
    require(outcome.get("measurement")=="completed","measurement_not_completed")
    require(outcome.get("upf_buffer")=="restored_original_getter","upf_restore_not_recorded")
    require(isinstance(outcome.get("ended_unix"),(int,float)),"outcome_end_missing")
    require(outcome["ended_unix"]>=outcome.get("started_unix",float("inf")),"outcome_times_invalid")


def expectation(role):
    root=HOST_ROOTS[role]
    reference=ROOT/f"private_snapshots/recent/rlcon167/{role}/manifest.json"
    data=json.loads(reference.read_text(encoding="utf-8"))
    require(data.get("role")==role,"reference_role_mismatch")
    names=[root+"/ran/build-dpdkrf/"+("nr-softmodem" if role=="gnb" else "nr-uesoftmodem"),
           root+"/ran/build-dpdkrf/liboai_dpdkrfdevif.so",
           root+("/driver-source/OAI_IF/libdpdkrf.so" if role=="gnb" else "/driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so")]
    files={name:data["files"][name] for name in names}
    require(files[names[0]]==(GNB_MAIN if role=="gnb" else UE_MAIN),"reference_main_unexpected")
    if role=="gnb":require(files[names[2]]==GNB_LOWER,"reference_gnb_lower_unexpected")
    return dict(root=root,files=files,reference_manifest_sha256=digest(reference))


def build_plan(case):
    require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",case) is not None,"invalid_case")
    outcome_path=ROOT/f"evidence/{case}-control/outcome.json"
    ready=False
    reason="outcome_missing"
    outcome_sha=None
    if outcome_path.is_file():
        try:
            validate_outcome(json.loads(outcome_path.read_text(encoding="utf-8")),case)
            ready=True
            reason=None
            outcome_sha=digest(outcome_path)
        except (ValueError,TypeError,KeyError):reason="outcome_not_final_valid_cleanup"
    roles={r:expectation(r) for r in HOST_ROOTS}
    upf_path=ROOT/"private_snapshots/recent/rlcon167/gnb/upf-buffer.json"
    upf=json.loads(upf_path.read_text(encoding="utf-8"))
    require(upf.get("status")=="restored" and upf.get("restore_after")==212992,"reference_upf_not_restored")
    identity=upf["identity"]
    require(identity["pid"]==3162 and identity["inode"]==17127,"reference_upf_identity_unexpected")
    roles["gnb"].update(upf_identity=identity,upf_helper_sha256=digest(ROOT/"upf_socket_rcvbuf.py"))
    return dict(schema=1,status="plan",case=case,execute_ready=ready,not_ready_reason=reason,
                outcome_sha256=outcome_sha,roles=roles,
                checks=["owned_radio_and_supervisor_absent_before_and_after",
                        "session_exit_zero_no_restart_and_external_stop_boolean",
                        "runtime_tuning_rt_budget_and_each_recorded_governor_restored",
                        "main_adapter_lower_hashes_match_reviewed_rlcon167",
                        "UPF_PID_container_namespace_socket_identity_unchanged_getter_212992"],
                operations="read-only; no signals or remote file/socket writes; no repair",
                network_connections=0)


REMOTE=r'''
from pathlib import Path
import hashlib,json,os,re,subprocess,time

class CheckFailure(Exception):pass
def need(ok,code):
    if not ok:raise CheckFailure(code)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def readjson(path):return json.loads(Path(path).read_text())
def under(path,root):
    try:return Path(path.removesuffix(' (deleted)')).is_relative_to(root)
    except (ValueError,TypeError):return False

def owned_processes(root):
    found=[]
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():continue
        try:
            comm=(proc/'comm').read_text().strip()
            if not (comm.startswith('nr-') or comm.startswith('python')):continue
            args=(proc/'cmdline').read_bytes().split(b'\0')
            args=[a.decode(errors='replace') for a in args if a]
            exe=os.readlink(proc/'exe');cwd=os.readlink(proc/'cwd')
            radio=comm.startswith('nr-') and (under(exe,root) or under(cwd,root))
            supervisor=any(Path(a).name=='radio_session.py' and
                (under(a,root) if Path(a).is_absolute() else under(cwd,root)) for a in args)
            if radio or supervisor:found.append({'pid':int(proc.name),'comm':comm,'kind':'radio' if radio else 'supervisor'})
        except FileNotFoundError:continue
    return found

def run(payload):
    need(os.geteuid()==0,'root_inspection_required')
    root=Path(payload['root']);case=payload['case'];role=payload['role'];work=root/'private'/case
    need(re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,63}',case) is not None,'case_invalid')
    before=owned_processes(root)
    need(not before,'owned_process_still_running')
    # Required files must exist. This intentionally does not infer success from
    # absence of the process or repair a missing restoration record.
    session=readjson(work/'session.json')
    need(type(session.get('exit')) is int and session['exit']==0,'session_exit_not_zero')
    need(session.get('no_restart') is True,'session_restart_guard_missing')
    need(type(session.get('external_stop')) is bool,'session_external_stop_missing')
    tuning=readjson(work/'runtime_tuning.json')
    expected_rt=tuning['rt_budget_before']
    need(isinstance(expected_rt,str) and re.fullmatch('-?[0-9]+',expected_rt) is not None,'saved_rt_budget_invalid')
    actual_rt=Path('/proc/sys/kernel/sched_rt_runtime_us').read_text().strip()
    need(actual_rt==expected_rt,'rt_budget_not_restored')
    saved=tuning['governors_before']
    need(isinstance(saved,dict) and bool(saved),'saved_governors_missing')
    governors={}
    for path,expected in saved.items():
        need(re.fullmatch('/sys/devices/system/cpu/cpu[0-9]+/cpufreq/scaling_governor',path) is not None,'saved_governor_path_invalid')
        actual=Path(path).read_text().strip()
        need(actual==expected,'governor_not_restored')
        governors[Path(path).parts[-3]]={'expected':expected,'actual':actual}
    hashes={p:sha(p) for p in payload['files']}
    need(hashes==payload['files'],'runtime_binary_hash_changed')
    report={'role':role,'case':case,'status':'passed','unix':time.time(),
        'owned_processes_before':before,'session':{k:session[k] for k in ['exit','elapsed','external_stop','no_restart']},
        'session_sha256':sha(work/'session.json'),'runtime_tuning_sha256':sha(work/'runtime_tuning.json'),
        'rt_budget':{'expected':expected_rt,'actual':actual_rt},'governors':governors,'files':hashes}
    if role=='gnb':
        helper=root/'scripts/upf_socket_rcvbuf.py'
        need(sha(helper)==payload['upf_helper_sha256'],'upf_inspection_helper_hash_changed')
        saved_upf=readjson(work/'upf-buffer.json')
        need(saved_upf.get('status')=='restored' and saved_upf.get('restore_after')==212992,'case_upf_restore_record_missing')
        # No --apply, --restore, --state or --self-test: production() returns
        # read_only_plan immediately after verified getsockopt on the existing FD.
        command=['python3','-B',str(helper)]
        result=subprocess.run(command,capture_output=True,text=True,timeout=35)
        need(result.returncode==0,'upf_readonly_helper_failed')
        live=json.loads(result.stdout)
        need(live.get('status')=='read_only_plan','upf_helper_mode_not_readonly')
        need(live.get('original_effective')==212992,'upf_rcvbuf_not_restored')
        keys=['pid','start_ticks','exe','cwd','container_id','container_init_pid','container_init_start_ticks','cgroup','netns','pidns','fd','inode','local']
        baseline=payload['upf_identity'];now=live['identity'];case_before=saved_upf['identity']
        need(all(now[k]==baseline[k]==case_before[k] for k in keys),'upf_identity_changed')
        report['upf']={'status':'verified_read_only','pid':now['pid'],'start_ticks':now['start_ticks'],
             'fd':now['fd'],'inode':now['inode'],'actual_rcvbuf':live['original_effective'],
             'identity_matches_reference_and_case':True,'helper_sha256':payload['upf_helper_sha256']}
    after=owned_processes(root)
    need(not after,'owned_process_started_during_inspection')
    # Recheck the few mutable recovery settings to narrow the observation window.
    need(Path('/proc/sys/kernel/sched_rt_runtime_us').read_text().strip()==expected_rt,'rt_budget_changed_during_inspection')
    need(all(Path(p).read_text().strip()==v for p,v in saved.items()),'governor_changed_during_inspection')
    need(sha(work/'session.json')==report['session_sha256'],'session_changed_during_inspection')
    report['owned_processes_after']=after
    report['read_only']=True
    return report

try:
    result=run(PAYLOAD)
except Exception as exc:
    result={'role':PAYLOAD['role'],'case':PAYLOAD['case'],'status':'failed',
            'error_code':str(exc) if isinstance(exc,CheckFailure) else type(exc).__name__,
            'read_only':True,'no_repair_attempted':True}
print(json.dumps(result),flush=True)
'''


def inspect_host(role,plan):
    # Import and credentials are deliberately below the completed-outcome gate.
    sys.path.insert(0,str(ROOT))
    import remote_ops
    payload={**plan['roles'][role],"role":role,"case":plan['case']}
    source="PAYLOAD="+repr(payload)+"\n"+REMOTE
    client=None
    try:
        client=remote_ops.connect(role)
        stdin,stdout,stderr=client.exec_command("sudo -n python3 -B -",timeout=60)
        stdin.write(source);stdin.flush();stdin.channel.shutdown_write()
        output=stdout.read(262145)
        code=stdout.channel.recv_exit_status()
        require(len(output)<=262144,"bounded_remote_output_exceeded")
        require(code==0,"remote_readonly_process_failed")
        result=json.loads(output.decode('utf-8'))
        require(result.get('role')==role and result.get('case')==plan['case'],"remote_report_identity_mismatch")
        return result
    except Exception as exc:
        # Do not copy SSH stderr, commands, authentication details, or raw logs.
        return dict(role=role,case=plan['case'],status='failed',error_code=type(exc).__name__,read_only=True,no_repair_attempted=True)
    finally:
        if client is not None:client.close()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case',default='long170')
    p.add_argument('--execute',action='store_true')
    args=p.parse_args(argv)
    plan=build_plan(args.case)
    if not args.execute:
        (HERE/'plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
        print(json.dumps({k:v for k,v in plan.items() if k!='roles'},indent=2))
        return 0
    require(plan['execute_ready'],'local_case_cleanup_gate_not_passed_no_connection')
    # Re-read immediately before starting connections (not a plan captured while RF ran).
    outcome=ROOT/f"evidence/{args.case}-control/outcome.json"
    require(digest(outcome)==plan['outcome_sha256'],'local_outcome_changed_no_connection')
    validate_outcome(json.loads(outcome.read_text(encoding='utf-8')),args.case)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(lambda r:inspect_host(r,plan),['gnb','ue']))
    report=dict(schema=1,case=args.case,status='passed' if all(r['status']=='passed' for r in rows) else 'failed',
                checked_unix=time.time(),outcome_sha256=plan['outcome_sha256'],read_only=True,
                script_sha256=digest(Path(__file__)),roles={r['role']:r for r in rows},
                limitations=['Point-in-time read-only verification; does not reserve hosts or prevent later unrelated changes.',
                             'UPF getter restoration verified; Linux internal SOCK_RCVBUF_LOCK remains outside restoration scope.'])
    (HERE/(args.case+'-result.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,indent=2))
    return 0 if report['status']=='passed' else 2


if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,KeyError,FileNotFoundError) as exc:
        print(json.dumps({'status':'failed_before_connect','error_code':str(exc) if isinstance(exc,ValueError) else type(exc).__name__,'network_connections':0}))
        raise SystemExit(2)
