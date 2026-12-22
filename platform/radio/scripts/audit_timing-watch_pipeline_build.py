"""Read-only persistent SSH watcher for this one authorized build operation."""
from pathlib import Path
import json,shlex,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect

root='/home/kong/fix_oran/hardware_migration_20261113'
local=Path(__file__).with_name('pipeline_build_execution')
launch=json.loads((local/'launch.json').read_text())
c=connect('ue')
find_code="""from pathlib import Path
import json
r=Path('/home/kong/fix_oran/hardware_migration_20261113/ran/openair1/PHY')
found=[]
for p in r.rglob('*'):
 if p.suffix in ('.cpp','.cc','.c','.h','.hpp') and p.is_file():
  if 'nr_channel_compensation' in p.read_text(errors='ignore'):
   found.append(str(p))
print(json.dumps(found))
"""
_,so,se=c.exec_command('sudo -n python3 -c '+shlex.quote(find_code),timeout=45)
found_text=so.read().decode();found_error=se.read().decode();found_exit=so.channel.recv_exit_status()
paths=json.loads(found_text) if found_exit==0 else []
if found_exit:print(json.dumps({'source_search_error':found_error}),flush=True)
s=c.open_sftp();fetched=[]
for filename in paths:
 if filename.endswith(('.cpp','.cc')):
  target=Path(__file__).resolve().parents[1]/'audit_vendor_rf/quantization_own_ue_source'/filename.split('/ran/',1)[1]
  target.parent.mkdir(parents=True,exist_ok=True);s.get(filename,str(target));fetched.append(str(target))
s.close();(local/'channel-compensation-locate.json').write_text(json.dumps({'matches':paths,'fetched_cpp':fetched},indent=2))
print(json.dumps({'fetched_cpp':fetched}),flush=True)
code="""from pathlib import Path
import json,os,time,re
os.nice(19)
os.sched_setaffinity(0,{0,1})
root=Path('/home/kong/fix_oran/hardware_migration_20261113')
op=root/'variants/pipeline5-verified01'
pid=PID_VALUE
deadline=time.monotonic()+4200
old=None;last=0
while time.monotonic()<deadline:
 state=json.loads((op/'state.json').read_text()) if (op/'state.json').exists() else {'phase':'awaiting_snapshot'}
 phase=state['phase']
 log=None
 if phase.endswith('_running'):log=op/(phase[:-8]+'.log')
 progress=None
 if log and log.exists():
  with log.open('rb') as f:
   f.seek(max(0,log.stat().st_size-12000));tail=f.read().decode(errors='replace')
  rows=tail.splitlines();hits=[x for x in rows if re.match(r'^\\[\\d+/\\d+\\]',x)]
  progress=hits[-1] if hits else (rows[-1] if rows else '')
 active=Path('/proc')/str(pid)
 exists=active.exists()
 if exists:
  cmd=(active/'cmdline').read_bytes()
  assert b'build_ue_pipeline_variant.py' in cmd, 'Build PID reused'
 snapshot={'unix':time.time(),'phase':phase,'progress':progress,'process_exists':exists,
           'main_build_restored':state.get('main_build_restored'),'variant_ready':state.get('variant_ready')}
 if snapshot['phase']!=old or time.monotonic()-last>25:
  print(json.dumps(snapshot),flush=True);last=time.monotonic();old=phase
 if phase in ('complete','RESTORE_FAILED_DO_NOT_LAUNCH_RF','build_failed_main3_restored') or not exists:
  print(json.dumps({'final_state':state,'process_exists':exists}),flush=True);break
 time.sleep(10)
else:print(json.dumps({'watcher_timeout':True}),flush=True)
""".replace('PID_VALUE',str(launch['pid']))
_,so,se=c.exec_command('sudo -n python3 -u -c '+shlex.quote(code),timeout=4300)
with (local/'watch.jsonl').open('a',encoding='utf-8') as output:
 for line in so:
  output.write(line);output.flush();print(line.rstrip(),flush=True)
 err=se.read().decode();code=so.channel.recv_exit_status()
 if err:print(err,flush=True)
c.close();print(json.dumps({'watch_exit':code}),flush=True)
