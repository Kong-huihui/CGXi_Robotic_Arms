"""Apply the isolated PUSCH energy build transaction while radios are idle."""
import argparse
import json
from pathlib import Path
import shlex
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from remote_ops import connect, run

parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['prepare','install','restore'])
args=parser.parse_args()
stage='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/ulcap_pusch_energy_20261123'
if args.action!='prepare':
    tx=json.loads((HERE/'transaction-prepare.json').read_bytes())
    opts=['--plan-sha',tx['plan_sha256']]
else:
    opts=[]
ue=run('ue',"for name in nr-uesoftmodem iperf3; do if pgrep -x \"$name\" >/dev/null; then exit 3; fi; done",15)
assert ue.get('exit')==0,'UE is not idle'
client=connect('gnb')
try:
    with client.open_sftp() as sftp:
        sftp.put(str(HERE/'switch.py'),stage+'/switch.py')
        if args.action=='prepare':
            sftp.put(str(HERE/'build_isolated.py'),stage+'/build_isolated.py')
    argv=['sudo','-n','python3',stage+'/switch.py',args.action,*opts]
    _,out,err=client.exec_command(shlex.join(argv),timeout=50)
    raw=out.read().decode()
    assert out.channel.recv_exit_status()==0, err.read().decode()[-1600:]
finally:
    client.close()
d=json.loads(raw)
(HERE/f'transaction-{args.action}.json').write_text(json.dumps(d,indent=2)+'\n')
print(json.dumps({k:v for k,v in d.items() if k!='files'}))
