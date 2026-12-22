"""Run an identified replay or read-only camera workload entirely from the UE."""
import argparse
import json
import re
import shlex
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
APP=HERE.parent
sys.path.insert(0,str(APP.parent))
from remote_ops import connect
from so101_radio_profile import CURRENT_PROFILE

def download_case(client,base,case,dest):
    with client.open_sftp() as sf:
        sf.get(base+'/evidence/'+case+'-control/outcome.json',str(dest/'radio-control-outcome.json'))
        remote=base+'/so101_migration_20261119/evidence/'+case
        try:names=sf.listdir(remote)
        except FileNotFoundError:names=[]
        for name in names:
            if name.endswith(('.json','.jsonl')):sf.get(remote+'/'+name,str(dest/name))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case');parser.add_argument('mode',choices=['shadow','replay'])
    parser.add_argument('seconds',type=int);parser.add_argument('--profile',default=CURRENT_PROFILE)
    parser.add_argument('--recorded-lit-scene',action='store_true')
    parser.add_argument('--image-feedback-ms',type=int,choices=[80])
    parser.add_argument('--image-tcp',choices=['bbr'])
    args=parser.parse_args()
    if args.recorded_lit_scene and args.mode!='replay':parser.error('Recorded scene requires replay mode')
    assert re.fullmatch(r'blind\d\d_[a-z0-9_]+',args.case) and 10<=args.seconds<=1200
    app='/home/kong/so101/on_dpdkrf_20261119'
    base=app+'/control_ue'
    dest=APP/'evidence'/args.case
    dest.mkdir(exist_ok=False)
    c=connect('ue')
    try:
        for key,cmd in [('check',['--check']),('dry-run',['060000','50','--dry-run','--shadow-seconds',str(args.seconds)])]:
            _,out,err=c.exec_command(shlex.join(['bash',app+'/so101_5g.sh',*cmd]),timeout=35)
            raw=out.read()
            if out.channel.recv_exit_status()!=0: raise RuntimeError(err.read().decode()[-1400:])
            (dest/(key+'.txt')).write_bytes(raw)
        command=['taskset','-c','0,1','/usr/bin/python3','-u',base+'/run_so101_on_dpdkrf.py',args.case,'--mode',args.mode,
                 '--seconds',str(args.seconds),'--checkpoint','060000','--action-steps','50','--radio-profile',args.profile]
        if args.recorded_lit_scene:command.append('--recorded-lit-scene')
        if args.image_feedback_ms:command.extend(['--image-feedback-ms',str(args.image_feedback_ms)])
        if args.image_tcp:command.extend(['--image-tcp',args.image_tcp])
        _,out,err=c.exec_command(shlex.join(command),timeout=args.seconds+420)
        for line in out:print(line,end='',flush=True)
        stderr=err.read();rc=out.channel.recv_exit_status()
        (dest/'ue-native-stderr.txt').write_bytes(stderr)
        download_case(c,base,args.case,dest)
        result=dest/'application-result.json'
        if result.exists():
            obs=json.loads(result.read_bytes());controller=obs.get('controller') or {}
            if controller:assert controller['motor_commands_sent']==0
            print('UE_NATIVE',args.case,obs.get('status'),obs.get('response_statistics'),obs.get('max_output_gap_ms'),flush=True)
        if rc:print(stderr.decode(errors='replace')[-1400:],flush=True)
        return rc
    finally:c.close()

if __name__=='__main__':raise SystemExit(main())
