"""Default local plan only. --execute uploads/inspects/registers; no RF or binary edits."""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]));import remote_ops
OP='/home/kong/fix_oran/hardware_migration_20261113/private/ue-fo-continuous-20261114T110659'
def execute():
    raw=(HERE/'register_candidates.py').read_bytes();assert b'\r' not in raw
    candidate=(HERE/'ue_prach_linear_amp_candidate.py').read_bytes()
    assert hashlib.sha256(candidate).hexdigest()=='f33a2bef93362405404fcd96ffcf38b942a40659b0bde7d1db9ffd044f493f03'
    h=hashlib.sha256(raw).hexdigest();helper=OP+'/register_candidates.py'
    receipt={'operation':OP,'helper_sha256':h,'RF_started':False,'binary_changes':False,'local_and_other_host_helper_update_owned_by_root':True}
    def save():(HERE/'registration-result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8',newline='\n')
    c=remote_ops.connect('ue')
    def call(command,script=None):
        i,o,e=c.exec_command(command,timeout=90)
        if script:i.write(script);i.flush();i.channel.shutdown_write()
        raw=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status()
        result={'exit':rc,'stderr':err}
        try:result['result']=json.loads(raw)
        except json.JSONDecodeError:result['output']=raw.decode(errors='replace')
        return result
    try:
        script='OP='+repr(OP)+'\nRAW='+repr(base64.b64encode(raw).decode())+'\nSHA='+repr(h)+'\nCANDIDATE='+repr(base64.b64encode(candidate).decode())+'\n'+'''from pathlib import Path
import base64,hashlib,json,os
p=Path(OP);assert p.resolve()==p and not p.is_symlink()
assert p.parent==Path('/home/kong/fix_oran/hardware_migration_20261113/private') and p.name=='ue-fo-continuous-20261114T110659'
assert hashlib.sha256((p/'manifest.json').read_bytes()).hexdigest()=='23416c56dd0a7a77285e9d18e777240fdc5ee4fa9ad79f1823b1a41cdf4d3d3e'
data=base64.b64decode(RAW);assert hashlib.sha256(data).hexdigest()==SHA
f=p/'register_candidates.py';assert not f.exists() and not f.is_symlink()
with f.open('xb') as out:out.write(data)
os.chmod(f,0o644)
assets=p/'registry-assets';assert not assets.exists();assets.mkdir(mode=0o700)
new=base64.b64decode(CANDIDATE);assert hashlib.sha256(new).hexdigest()=='f33a2bef93362405404fcd96ffcf38b942a40659b0bde7d1db9ffd044f493f03'
(assets/'ue_prach_linear_amp.py').write_bytes(new)
print(json.dumps({'helper_sha256':hashlib.sha256(f.read_bytes()).hexdigest()}))
'''
        receipt['upload']=call('sudo -n python3 -B -',script);save()
        assert receipt['upload']['exit']==0 and receipt['upload']['result']['helper_sha256']==h
        command='sudo -n python3 -B '+shlex.quote(helper)
        receipt['inspect']=call(command);save();assert receipt['inspect']['exit']==0
        receipt['registration']=call(command+' --execute');save()
        receipt['rollback_command_before_main_rollback']=command+' --rollback --execute'
        _,out,err=c.exec_command('sudo -n cat '+shlex.quote(OP+'/registry-update-manifest.json'),timeout=30)
        data=out.read();assert out.channel.recv_exit_status()==0
        (HERE/'registered-manifest.json').write_bytes(data);state=json.loads(data)
        receipt['authoritative_manifest_retrieved']=True;save()
        assert receipt['registration']['exit']==0 and state['status']=='registered_RF_off'
        assert receipt['registration']['result']==state
        return receipt
    except BaseException as e:receipt['error']=repr(e);save();raise
    finally:c.close()
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');a=p.parse_args()
    if a.execute:
        result=execute();print(json.dumps({'status':result['registration']['result']['status'],'operation':OP,'rollback_before_main':result['rollback_command_before_main_rollback']},indent=2))
    else:print(json.dumps({'status':'local_plan_no_network','operation':OP,'helper_sha256':hashlib.sha256((HERE/'register_candidates.py').read_bytes()).hexdigest()},indent=2))
