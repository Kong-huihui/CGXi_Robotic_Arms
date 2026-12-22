"""Explicit authorized install of sealed candidate; default local plan only."""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]));import remote_ops
OP='/home/kong/fix_oran/hardware_migration_20261113/private/ue-prach-linear-amp-20261114T103421'

def execute():
    raw=(HERE/'install_candidate.py').read_bytes();assert b'\r' not in raw
    helper=OP+'/install_candidate.py';h=hashlib.sha256(raw).hexdigest()
    record={'operation':OP,'helper':helper,'helper_sha256':h,'RF_started':False}
    def save():(HERE/'install-result.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n')
    c=remote_ops.connect('ue')
    def call(command,script=None):
        i,o,e=c.exec_command(command,timeout=180)
        if script:i.write(script);i.flush();i.channel.shutdown_write()
        data=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status()
        result={'exit':rc,'stderr':err}
        try:result['result']=json.loads(data)
        except json.JSONDecodeError:result['output']=data.decode(errors='replace')
        return result
    try:
        script='OP='+repr(OP)+'\nRAW='+repr(base64.b64encode(raw).decode())+'\nEXPECTED='+repr(h)+'\n'+'''from pathlib import Path
import base64,hashlib,json,os
p=Path(OP);assert p.parent==Path('/home/kong/fix_oran/hardware_migration_20261113/private') and p.name=='ue-prach-linear-amp-20261114T103421'
assert p.resolve()==p and not p.is_symlink()
assert hashlib.sha256((p/'manifest.json').read_bytes()).hexdigest()=='4f246cc27a1a366a8fdf3db11a37b2a6add89cf8e5fbdd939365e739cea945c9'
raw=base64.b64decode(RAW);assert hashlib.sha256(raw).hexdigest()==EXPECTED
f=p/'install_candidate.py';assert not f.exists()
with f.open('xb') as out:out.write(raw)
os.chmod(f,0o644);assert f.read_bytes()==raw
print(json.dumps({'helper_sha256':hashlib.sha256(f.read_bytes()).hexdigest()}))
'''
        record['upload']=call('sudo -n python3 -B -',script);save()
        assert record['upload']['exit']==0 and record['upload']['result']['helper_sha256']==h
        command='sudo -n python3 -B '+shlex.quote(helper)
        record['inspect']=call(command);save();assert record['inspect']['exit']==0
        record['install']=call(command+' --execute');save()
        _,out,err=c.exec_command('sudo -n cat '+shlex.quote(OP+'/install-manifest.json'),timeout=30)
        state_raw=out.read();assert out.channel.recv_exit_status()==0
        (HERE/'installed-manifest.json').write_bytes(state_raw)
        state=json.loads(state_raw);record['authoritative_manifest_retrieved']=True
        record['rollback_command']=command+' --rollback --execute';save()
        assert record['install']['exit']==0 and state['status']=='installed_default_off_RF_off'
        assert record['install']['result']==state and state['protected_unchanged']
        return record
    except BaseException as e:record['error']=repr(e);save();raise
    finally:c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');a=p.parse_args()
    if a.execute:
        r=execute();s=r['install']['result'];print(json.dumps({'status':s['status'],'operation':OP,'main':s['main_candidate'],'protected_unchanged':s['protected_unchanged'],'rollback_command':r['rollback_command']},indent=2))
    else:print(json.dumps({'status':'local_plan_no_network','helper_sha256':hashlib.sha256((HERE/'install_candidate.py').read_bytes()).hexdigest(),'operation':OP},indent=2))
