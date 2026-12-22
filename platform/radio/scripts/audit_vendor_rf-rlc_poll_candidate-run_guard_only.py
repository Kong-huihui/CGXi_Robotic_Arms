"""Recheck only changed guard against the existing isolated supplier test directory."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
B=Path(__file__).parent
directory='/tmp/oran-rlc-poll-ndb0XGqX'
client=connect('vendor_gnb')
try:
    sftp=client.open_sftp()
    sftp.stat(directory)
    for name in ['guard_tests.py','guarded_gnb_rlc_poll.py']:
        with sftp.open(directory+'/'+name,'wb') as f: f.write((B/name).read_bytes())
    sftp.close()
    _,out,err=client.exec_command('cd '+directory+' && nice -n 19 taskset -c 0 python3 guard_tests.py',timeout=60)
    result={'returncode':out.channel.recv_exit_status(),'stdout':out.read().decode(),'stderr':err.read().decode(),'directory':directory}
    (B/'guard-test-results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
finally:
    client.close()
