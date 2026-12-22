"""Verify heartbeat permissions and latching on the UE without RF or serial access."""
import json,shlex,sys
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]))
from remote_ops import connect
client=connect('ue')
def run(args):
    _,out,err=client.exec_command(shlex.join(args),timeout=20)
    value=out.read().decode()+err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(value)
    return value.strip()
try:
    scratch=run(['mktemp','-d','/tmp/so101-heartbeat.XXXXXXXX'])
    run(['mkdir',scratch+'/scripts',scratch+'/tests',scratch+'/case'])
    with client.open_sftp() as sf:
        for rel in ['scripts/radio_guard.py','tests/test_radio_guard.py']:
            sf.put(str(here.parent/'overrides'/rel),scratch+'/'+rel)
    tests=run(['python3','-m','unittest','discover','-s',scratch+'/tests','-v'])
    check="""import json,os,sys,pathlib,subprocess
from pathlib import Path
root=Path(sys.argv[1]);sys.path.insert(0,str(root/'scripts'));from radio_guard import EpochGuard
d=root/'case';log=root/'radio.log';log.touch();identity={'pid':os.getpid(),'boot_id':'test','start_ticks':1}
def read_as_user():
 code="import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from radio_guard import require_healthy;require_healthy(Path(sys.argv[2]),json.loads(sys.argv[3]))"
 return subprocess.run(['sudo','-n','-u','kong','python3','-c',code,str(root/'scripts'),str(d),json.dumps(identity)],capture_output=True).returncode
g=EpochGuard(d,identity,log,'ue')
try:
 assert read_as_user()==0
 with log.open('ab') as f:f.write(b'Timer T310 expired')
 assert not g.tick(True) and read_as_user()!=0
finally:g.close()
assert (d/'STOP').exists() and not (d/'radio-guard.json').is_symlink()
print('root owner and unprivileged reader verified')
"""
    cross=run(['sudo','-n','python3','-c',check,scratch])
    receipt={'linux_unit_tests':tests,'cross_user':cross,'deadline_ns':500000000,'RF_started':False,'motor_commands_sent':0}
    (here/'guard-heartbeat-test.json').write_text(json.dumps(receipt,indent=2)+'\n',newline='\n')
    print(tests,cross)
finally:client.close()
