"""Upload the actual sealed RRC XER delivery; default local plan, --execute only.

No RF/build. On failure use the sealed transaction's guards and restore bindings
before main. Preserve every command result and authoritative remote receipt.
"""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys,time
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[3]))
import remote_ops
BUNDLE=HERE/'sealed'
PLAN_SHA='c56a90ed8f575105ccc5d00c160f19c7c01a8f28a2701aad8be0de04aedf4ade'
TRANSACTION_SHA='2e4fe3881dcafde784eedf73b8a06bd120a40b9753e9e4adfab6c56210b59e77'
OP='/home/kong/fix_oran/hardware_migration_20261113/private/reestab-xer-20261116T095107'

def sha(raw):return hashlib.sha256(raw).hexdigest()
def local_plan():
 d=json.loads((BUNDLE/'delivery.json').read_bytes())
 assert d['operation']==OP and d['plan_sha256']==PLAN_SHA and d['transaction_sha256']==TRANSACTION_SHA
 rows={n:(BUNDLE/n).read_bytes() for n in d['files']}
 assert all(sha(raw)==d['files'][n] for n,raw in rows.items())
 assert sha(rows['transaction-plan.json'])==PLAN_SHA and sha(rows['transaction.py'])==TRANSACTION_SHA
 p=json.loads(rows['transaction-plan.json'])
 assert p['operation']==OP and p['main_before']=='8d35db24f609b70c4424bb61bd3bed5ad6e592e8a096785da6ccc4413da99c97'
 return d,p,rows

def execute():
 d,p,rows=local_plan();receipt_path=HERE/'transaction-execution-20261116.json'
 assert not receipt_path.exists(),'Preserve prior attempt; do not overwrite an execution receipt'
 record={'operation':OP,'plan_sha256':PLAN_SHA,'transaction_sha256':TRANSACTION_SHA,'started_unix':time.time(),
         'RF_started':False,'build_executed':False,'remote_role':'ue','commands':[]}
 def save():receipt_path.write_text(json.dumps(record,indent=2)+'\n',encoding='utf8',newline='\n')
 c=remote_ops.connect('ue');c.get_transport().set_keepalive(10)
 command='sudo -n python3 -B '+shlex.quote(OP+'/xer-delivery/transaction.py')+' --plan '+shlex.quote(OP+'/xer-delivery/transaction-plan.json')+' --plan-sha256 '+PLAN_SHA
 def call(label,cmd,script=None):
  i,o,e=c.exec_command(cmd,timeout=90)
  if script:i.write(script);i.flush();i.channel.shutdown_write()
  data=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status()
  result={'label':label,'exit':rc,'stderr':err}
  try:result['result']=json.loads(data)
  except json.JSONDecodeError:result['stdout']=data.decode(errors='replace')
  record['commands'].append(result);save();return result
 def retrieve(label):
  result=call(label,'sudo -n cat '+shlex.quote(OP+'/xer-delivery/transaction-receipt.json'))
  if result['exit']==0:
   state=result['result'];assert state['operation']==OP and state['plan_sha256']==PLAN_SHA
   (HERE/('transaction-receipt-'+label+'-20261116.json')).write_text(json.dumps(state,indent=2)+'\n',encoding='utf8',newline='\n')
   return state
  return None
 def action(name):
  result=call(name,command+('' if name=='inspect' else ' --action '+name+' --execute'))
  assert result['exit']==0,result
  return result['result']
 try:
  script='OP='+repr(OP)+'\nEXPECTED='+repr(d['files'])+'\nROWS='+repr({n:base64.b64encode(raw).decode() for n,raw in rows.items()})+'\nBUILD_SHA='+repr(p['build_receipt_sha256'])+'\n'+'''from pathlib import Path
import base64,hashlib,json,os
root=Path('/home/kong/fix_oran/hardware_migration_20261113');op=Path(OP)
assert op.parent==root/'private' and op.name=='reestab-xer-20261116T095107' and op.resolve()==op
assert hashlib.sha256((op/'built-manifest.json').read_bytes()).hexdigest()==BUILD_SHA
assert hashlib.sha256((root/'ran/build-dpdkrf/nr-uesoftmodem').read_bytes()).hexdigest()=='8d35db24f609b70c4424bb61bd3bed5ad6e592e8a096785da6ccc4413da99c97'
for proc in Path('/proc').glob('[0-9]*'):
 try:
  assert (proc/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem','lte-softmodem','lte-uesoftmodem')
  assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (proc/'cmdline').read_bytes().split(b'\\0') if x)
 except (FileNotFoundError,ProcessLookupError):pass
dest=op/'xer-delivery';assert not dest.exists() and not dest.is_symlink();dest.mkdir(mode=0o700)
for rel,encoded in ROWS.items():
 p=dest/rel;assert p.is_relative_to(dest) and '..' not in Path(rel).parts and not p.exists()
 p.parent.mkdir(parents=True,exist_ok=True);raw=base64.b64decode(encoded);assert hashlib.sha256(raw).hexdigest()==EXPECTED[rel]
 with p.open('xb') as f:f.write(raw)
 os.chmod(p,0o600);assert hashlib.sha256(p.read_bytes()).hexdigest()==EXPECTED[rel]
print(json.dumps({'status':'uploaded_exact_private_delivery','files':EXPECTED}))
'''
  uploaded=call('upload','sudo -n python3 -B -',script);assert uploaded['exit']==0,uploaded
  inspected=action('inspect');assert inspected['status']=='RF_off_plan_verified'
  installed=action('install-main');assert installed['status']=='main_installed_bindings_pending_RF_off'
  assert retrieve('after-main')==installed
  registered=action('register');assert registered['status']=='registered_RF_off_default_capture_OFF'
  assert retrieve('after-registration')==registered
  record.update(status=registered['status'],main=p['candidate_main'],finished_unix=time.time(),
    rollback_commands=[command+' --action rollback-bindings --execute',command+' --action rollback-main --execute'])
  save();return record
 except BaseException as exc:
  record['failure']=repr(exc);save()
  try:
   state=retrieve('failure')
   if state:
    if state['status'] in ('bindings_prepared','bindings_failed','registered_RF_off_default_capture_OFF'):
     action('rollback-bindings');state=retrieve('after-bindings-rollback')
    if state['status'] in ('main_prepared','main_failed','main_installed_bindings_pending_RF_off','bindings_restored_RF_off'):
     action('rollback-main');state=retrieve('after-main-rollback')
    record['rollback_status']=state['status']
  except BaseException as error:record['rollback_error']=repr(error)
  record['finished_unix']=time.time();save();raise
 finally:c.close()

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');args=parser.parse_args()
 if args.execute:
  r=execute();print(json.dumps({k:r[k] for k in ('status','operation','main','RF_started','rollback_commands')},indent=2))
 else:
  d,p,rows=local_plan();print(json.dumps({'status':'local_plan_no_network','operation':OP,'files':len(rows),'plan_sha256':PLAN_SHA,'candidate_main':p['candidate_main']},indent=2))
