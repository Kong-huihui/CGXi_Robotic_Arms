"""Execute only the isolated synthetic-process gate tests on idle supplier."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
B=Path(__file__).parent
directory='/tmp/oran-rlc-poll-ndb0XGqX'
client=connect('vendor_gnb')
try:
    sftp=client.open_sftp();sftp.stat(directory)
    for name in ['gate_tests.py','verify_gnb_rlc_poll.py']:
        with sftp.open(directory+'/'+name,'wb') as f:f.write((B/name).read_bytes())
    sftp.close()
    _,out,err=client.exec_command('cd '+directory+' && nice -n 19 taskset -c 0 python3 gate_tests.py',timeout=60)
    raw,errors=out.read().decode(),err.read().decode()
    result={'returncode':out.channel.recv_exit_status(),'stdout':raw,'stderr':errors,'directory':directory}
    (B/'gate-test-results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
finally:client.close()
