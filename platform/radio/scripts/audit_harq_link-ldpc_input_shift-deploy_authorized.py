"""Connect only after parent's RF-off window. Default action is read-only inspect."""
import argparse,json,shlex,sys,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--action',choices=['inspect','deploy','rollback'],default='inspect');p.add_argument('--baseline-case');p.add_argument('--backup');a=p.parse_args()
if a.action=='rollback':assert a.backup and not a.baseline_case
else:assert a.baseline_case and not a.backup
client=connect('ue')
try:
 package='/tmp/ldpc-shift-maint-'+uuid.uuid4().hex;sftp=client.open_sftp();sftp.mkdir(package,0o700)
 for name in ('deploy_remote.py','ldpc-input-shift.patch','validation-vendor_gnb.json','validation-gnb.json','design.json'):sftp.put(str(HERE/name),package+'/'+name)
 argv=['python3',package+'/deploy_remote.py',a.action,'--package',package]
 argv+=['--backup',a.backup]if a.action=='rollback'else['--baseline-case',a.baseline_case]
 cmd='sudo -n '+shlex.join(argv)
 stdin,stdout,stderr=client.exec_command(cmd,timeout=800);stdin.channel.shutdown_write()
 output=stdout.read().decode();error=stderr.read().decode();code=stdout.channel.recv_exit_status()
 record={'action':a.action,'exit':code,'stderr':error}
 try:record['result']=json.loads(output)
 except ValueError:record['stdout']=output
 (HERE/('operation-'+a.action+'.json')).write_text(json.dumps(record,indent=2)+'\n')
 r=record.get('result',{});print(json.dumps({'action':a.action,'exit':code,'phase':r.get('phase'),'backup':r.get('backup'),'lib_after':r.get('lib_after'),'error':error[-1500:]}))
 raise SystemExit(0 if code==0 else 1)
finally:client.close()
