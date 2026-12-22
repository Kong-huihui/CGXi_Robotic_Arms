"""RF-off fine-gain trial transaction with exact controller rollback."""
from pathlib import Path
import argparse, hashlib, json, shlex, subprocess, sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT))
import remote_ops
D='/home/kong/fix_oran/hardware_migration_20261113/private/ue-tx-fine-20261119'
FILES=['radio_session.py','platform_control.py','ue_tx_observer.py']
def sha(b):return hashlib.sha256(b).hexdigest()
def remote(action):
 r=remote_ops.run('ue','sudo -n python3 '+shlex.quote(D+'/switch_tx_fine.py')+' '+action,60)
 assert r['exit']==0,r
 print(r['stdout'])
def deploy():
 subprocess.run([sys.executable,'-u','-X','utf8',str(ROOT/'audit_validity_20261114/deploy_rfplan_helpers.py'),'--execute'],cwd=ROOT,check=True)
p=argparse.ArgumentParser();p.add_argument('action',choices=['install','restore']);args=p.parse_args()
before=A/'controller-before';receipt=A/'controller-state.json'
if args.action=='install':
 assert not before.exists() and not receipt.exists();before.mkdir()
 old={name:(ROOT/name).read_bytes() for name in FILES};new={}
 for name,data in old.items():
  (before/name).write_bytes(data);s=data.decode()
  if name=='ue_tx_observer.py':
   for a,b in [('5001cd76c54cb11b6bd844f88b66f8752bc9338e88b742606f233af300e1fe95','fc66c3adcb8d823b892f36d1c59648dfadc731768a5891432080dbeb8bd0ba51'),('942b360938e2b5ffcca6edcdc90f7bfcfab4b86b38402c51c8aeb77c5543fcc6','47d911228a757fc2d5ac7a68f967ba6b41a4dd690c46b0e7af9741e6bed831d7'),("('4','8','16')","('4','8','12','14','16')"),('UE-TX-linear-factor-v2','UE-TX-linear-factor-v3')]:
    assert s.count(a)==1;s=s.replace(a,b)
  else:
   a="choices=[4,8,16]";assert s.count(a)==1;s=s.replace(a,"choices=[4,8,12,14,16]")
  new[name]=s.encode();compile(new[name],name,'exec')
 state={'before':{n:sha(b) for n,b in old.items()},'after':{n:sha(b) for n,b in new.items()},'phase':'prepared_RFoff'}
 receipt.write_text(json.dumps(state,indent=2)+'\n')
 remote('install')
 try:
  for name,data in new.items():assert (ROOT/name).read_bytes()==old[name];(ROOT/name).write_bytes(data)
  deploy();state['phase']='installed_trial_RFoff'
 except BaseException:
  remote('restore')
  for name,data in old.items():(ROOT/name).write_bytes(data)
  deploy();state['phase']='failed_restored_RFoff';raise
 finally:receipt.write_text(json.dumps(state,indent=2)+'\n')
else:
 state=json.loads(receipt.read_bytes());assert state['phase']=='installed_trial_RFoff'
 for name in FILES:
  assert sha((ROOT/name).read_bytes())==state['after'][name]
  assert sha((before/name).read_bytes())==state['before'][name]
 remote('restore')
 for name in FILES:(ROOT/name).write_bytes((before/name).read_bytes())
 deploy();state['phase']='restored_RFoff';receipt.write_text(json.dumps(state,indent=2)+'\n')
print(state['phase'])
