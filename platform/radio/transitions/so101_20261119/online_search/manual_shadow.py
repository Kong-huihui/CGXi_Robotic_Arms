"""Exercise the user's normal UE shell entry once in read-only camera mode."""
import argparse,json,re,shlex
from shadow_native import APP,HERE,connect,download_case

root='/home/kong/so101/on_dpdkrf_20261119'
command=['bash',root+'/so101_5g.sh','060000','50','--shadow-seconds','90']
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--repeat', action='store_true', help='Preserve a separate receipt for a second independent invocation.')
args=parser.parse_args()
receipt=HERE/('manual-shadow-repeat.json' if args.repeat else 'manual-shadow-receipt.json')
assert not receipt.exists(),'Preserve the earlier manual trial'
client=connect('ue')
try:
    _,out,err=client.exec_command(shlex.join(command),timeout=420)
    lines=[]
    for line in out:
        lines.append(line);print(line,end='',flush=True)
    code=out.channel.recv_exit_status();error=err.read()
    cases=set(re.findall(r'owned session (demo_\d{4}_\d{6}_[0-9a-f]{4}_s)', ''.join(lines)))
    assert len(cases)==1,(code,error[-400:])
    case=cases.pop();dest=APP/'evidence'/case;dest.mkdir(exist_ok=False)
    (dest/'ue-native-stderr.txt').write_bytes(error)
    download_case(client,root+'/control_ue',case,dest)
    app_file=dest/'application-result.json';app=json.loads(app_file.read_bytes()) if app_file.exists() else {}
    summary=(app.get('controller') or {});assert not summary.get('motor_commands_sent',0)
    data=dict(case=case,command=command,exit=code,mode='shadow',status=app.get('status'),
              motor_commands_sent=summary.get('motor_commands_sent'),visible=app.get('image_visibility_sanity_passed'),
              execution_readiness=app.get('execution_readiness'),requested_seconds=90)
    receipt.write_text(json.dumps(data,indent=2)+'\n',newline='\n');print(data)
    raise SystemExit(code)
finally:client.close()
