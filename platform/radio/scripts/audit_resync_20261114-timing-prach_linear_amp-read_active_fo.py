"""Explicit --execute idle-UE read-only ELF evidence; no RF or modifications."""
from pathlib import Path
import argparse,json,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]));import remote_ops
SCRIPT=r'''
from pathlib import Path
import hashlib,json,subprocess
r=Path('/home/kong/fix_oran/hardware_migration_20261113');e=r/'ran/build-dpdkrf/nr-uesoftmodem'
for p in Path('/proc').glob('[0-9]*'):
 try:
  comm=(p/'comm').read_text().strip()
  assert comm not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem')
  if comm.startswith('python'):
   assert not any(Path(a.decode(errors='replace')).name=='radio_session.py' for a in (p/'cmdline').read_bytes().split(b'\0') if a)
 except (FileNotFoundError,ProcessLookupError):pass
h=hashlib.sha256(e.read_bytes()).hexdigest()
assert h=='3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031'
out={n:subprocess.check_output(['objdump','-d','--disassemble='+n,str(e)],text=True,timeout=20) for n in ('nr_fo_compensation','get_sin_cos','InitSinLUT')}
print(json.dumps({'status':'read_only','exe_sha256':h,'disassembly':out}))
'''
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:print('local_plan_no_network')
 else:
  c=remote_ops.connect('ue')
  try:
   i,o,e=c.exec_command('sudo -n python3 -B -',timeout=90);i.write(SCRIPT);i.flush();i.channel.shutdown_write()
   raw=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status()
   assert rc==0,err
   result=json.loads(raw);(HERE/'active3e-fo-disassembly.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
   print(json.dumps({'status':result['status'],'exe_sha256':result['exe_sha256'],'lengths':{k:len(v) for k,v in result['disassembly'].items()}}))
  finally:c.close()
