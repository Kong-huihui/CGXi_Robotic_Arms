"""Root-authorized UE maintenance uploader. Default checks local package only.

--execute uploads exact reviewed assets, runs inspect then execute, and retains
the authoritative manifest. Never starts RF or changes gNB. --inspect streams
the read-only helper without uploads; it cannot apply through inline assets.
"""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys,time
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parents[1]));import remote_ops
ROOT='/home/kong/fix_oran/hardware_migration_20261113'
NAMES=['stage_resync_candidate.py','candidate/executables/nr-ue.c','build-rollback-preview.json','ninja-readonly-plan.json']
def assets():
 expected=json.loads((BASE/'deployment-assets.json').read_text(encoding='utf-8'))
 data={name:(BASE/name).read_bytes() for name in NAMES}
 for name,raw in data.items():
  assert b'\r' not in raw and not raw.startswith(b'\xef\xbb\xbf')
  assert hashlib.sha256(raw).hexdigest()==expected['assets'][name],('Unreviewed asset',name)
 return data
def save(record):
 p=BASE/'deployment-result.json';t=p.with_suffix('.json.tmp');t.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n');t.replace(p)
def remote_json(c,command,script=None):
 stdin,stdout,stderr=c.exec_command(command,timeout=480)
 if script is not None:stdin.write(script);stdin.flush();stdin.channel.shutdown_write()
 raw=stdout.read();err=stderr.read().decode(errors='replace');rc=stdout.channel.recv_exit_status()
 result={'exit':rc,'stderr':err}
 try:result['result']=json.loads(raw)
 except json.JSONDecodeError:result['output']=raw.decode(errors='replace')
 return result
def inspect(c,data):
 inline={n:base64.b64encode(raw).decode() for n,raw in data.items() if n!='stage_resync_candidate.py'}
 script='__file__='+repr(ROOT+'/control/resync-readonly/stage_resync_candidate.py')+'\nINLINE_ASSETS='+repr(inline)+'\n'+data['stage_resync_candidate.py'].decode()
 return remote_json(c,'sudo -n python3 -B -',script)
def deploy(execute):
 data=assets();record={'role':'ue','RF_started':False,'mode':'execute' if execute else 'inspect','assets':{n:hashlib.sha256(v).hexdigest() for n,v in data.items()}}
 c=remote_ops.connect('ue')
 try:
  record['pre_upload_inspect']=inspect(c,data);save(record)
  assert record['pre_upload_inspect']['exit']==0,'Read-only pre-upload inspect failed'
  if not execute:return record
  remote=ROOT+'/control/resync_assets_'+str(time.time_ns());record['asset_directory']=remote
  # The existing control directory is root-owned. Create only this unique
  # reviewed delivery under sudo; never loosen parent directory permissions.
  payload={name:base64.b64encode(raw).decode() for name,raw in data.items()}
  upload='''from pathlib import Path
import base64,hashlib,json,os
root=Path(ROOT);dest=Path(DEST)
assert dest.parent==root/'control' and dest.name.startswith('resync_assets_')
assert dest.parent.is_dir() and not dest.exists()
assert not dest.parent.is_symlink()
dest.mkdir(mode=0o700);(dest/'candidate').mkdir();(dest/'candidate/executables').mkdir()
actual={}
for name,b64 in PAYLOAD.items():
 assert name in NAMES
 raw=base64.b64decode(b64);path=dest/name
 assert path.resolve().is_relative_to(dest.resolve())
 with path.open('xb') as stream:stream.write(raw)
 os.chmod(path,0o644)
 assert path.read_bytes()==raw
 actual[name]=hashlib.sha256(raw).hexdigest()
print(json.dumps({'asset_directory':str(dest),'sha256':actual}))
'''
  upload='ROOT='+repr(ROOT)+'\nDEST='+repr(remote)+'\nPAYLOAD='+repr(payload)+'\nNAMES='+repr(NAMES)+'\n'+upload
  record['upload']=remote_json(c,'sudo -n python3 -B -',upload);save(record)
  assert record['upload']['exit']==0 and record['upload']['result']['sha256']==record['assets'],'Exact root-owned upload failed'
  record['assets_exact_verified']=True;save(record)
  helper=remote+'/stage_resync_candidate.py'
  record['execute']=remote_json(c,'sudo -n python3 -B '+shlex.quote(helper)+' --execute');save(record)
  assert record['execute']['exit']==0,'Execute failed; see operation manifest before any further changes'
  state=record['execute']['result'];assert state['status']=='applied_rf_off' and state['RF_started'] is False
  operation=state['operation'];assert operation.startswith(ROOT+'/backups/ue-cell-search-')
  for name in ['manifest.json','compile.log','link.log']:
   _,out,err=c.exec_command('sudo -n cat '+shlex.quote(operation+'/'+name),timeout=30)
   raw=out.read();assert out.channel.recv_exit_status()==0
   (BASE/('deployed-'+name)).write_bytes(raw)
  assert json.loads((BASE/'deployed-manifest.json').read_text(encoding='utf-8'))==state
  record['rollback_command']='sudo -n python3 -B '+shlex.quote(helper)+' --rollback '+shlex.quote(operation)+' --execute'
  record['authoritative_manifest_retrieved']=True;save(record)
  return record
 except BaseException as e:record['error']=repr(e);save(record);raise
 finally:c.close()
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group();g.add_argument('--execute',action='store_true');g.add_argument('--inspect',action='store_true');args=p.parse_args()
 if args.execute or args.inspect:
  d=deploy(args.execute);s=d.get('execute',d['pre_upload_inspect']).get('result',{})
  print(json.dumps({'status':s.get('status'),'operation':s.get('operation'),'new_main':s.get('candidate_main_sha256'),'RF_started':False,'rollback_command':d.get('rollback_command')},indent=2))
 else:print(json.dumps({'status':'local_assets_verified_no_network','assets':{n:hashlib.sha256(v).hexdigest() for n,v in assets().items()}},indent=2))
