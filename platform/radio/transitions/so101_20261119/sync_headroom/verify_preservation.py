"""Verify the exact allowed radio transaction and all other saved components."""
import ast,concurrent.futures,json,shlex,sys
from pathlib import Path
A=Path(__file__).resolve().parents[1];sys.path.insert(0,str(A.parent));from remote_ops import connect
template=ast.parse((A/'final_verify.py').read_text())
code=next(ast.literal_eval(node.value) for node in template.body if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='code' for x in node.targets))
code=code.replace('bad=[];count=0','bad=[];count=0;allowed=ALLOWED;intentional=[]')
code=code.replace("else:ok=hashlib.sha256(p.read_bytes()).hexdigest()==expected['sha256']", "else:\n   actual=hashlib.sha256(p.read_bytes()).hexdigest();wanted=allowed.get(name,expected['sha256']);ok=actual==wanted\n   if name in allowed and actual!=expected['sha256']:intentional.append(name)")
code=code.replace('old=OLDAPP', "for name,digest in allowed.items():\n if hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest()!=digest:bad.append(name)\nold=OLDAPP")
code=code.replace("'changed_files':bad", "'unexpected_changed_files':bad,'installed_transaction_files_verified':len(allowed),'intentional_existing_changes':intentional")
def work(role):
 m=json.loads((A/'private_snapshots'/role/'manifest.json').read_text());inv=json.loads((A/(role+'-inventory.json')).read_text())
 plan=json.loads((A/'sync_headroom/install-plan.json').read_text());allowed={}
 if role=='ue':allowed={'/home/kong/fix_oran/hardware_migration_20261113/'+rel:row['after'] for rel,row in plan['files'].items()}
 script=code.replace('SNAPSHOT',repr(m['private_snapshot'])).replace('OLDAPP',repr(inv['app'])).replace('ALLOWED',repr(allowed));compile(script,'remote_verify','exec')
 c=connect(role)
 try:
  _,out,err=c.exec_command('sudo -n taskset -c 0 nice -n 19 python3 -c '+shlex.quote(script),timeout=80);raw=out.read();rc=out.channel.recv_exit_status();d=json.loads(raw);d['check_exit']=rc;assert rc==0,(d,err.read().decode());print(role,json.dumps(d));return role,d
 finally:c.close()
if __name__=='__main__':
 with concurrent.futures.ThreadPoolExecutor(2) as e:result=dict(e.map(work,['gnb','ue']))
 (A/'sync_headroom/preservation-check.json').write_text(json.dumps(result,indent=2)+'\n')
