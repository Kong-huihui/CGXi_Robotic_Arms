"""Upload/build isolated reviewed assets only; default local plan, no install/RF."""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys,time
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]));import remote_ops
R='/home/kong/fix_oran/hardware_migration_20261113'
NAMES=['build_isolated.py','build-inventory.json','candidate-manifest.json','nr_phy_common.c','oai_fo_phase_continuous.h','scratch-test-results.json','fo-phase-continuous.patch','phy-final-manifest.json','phy-review-report.json','real-iq-comparison.json']

def execute():
    data={name:(HERE/name).read_bytes() for name in NAMES}
    assert all(b'\r' not in raw for name,raw in data.items() if name!='build-inventory.json')
    hashes={name:hashlib.sha256(raw).hexdigest() for name,raw in data.items()}
    remote=R+'/control/fo_continuous_assets_'+str(time.time_ns())
    record={'assets':hashes,'delivery':remote,'RF_started':False,'install_requested':False}
    def save():
        (HERE/'isolated-build-result.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n')
    c=remote_ops.connect('ue')
    def call(command,script=None):
        i,o,e=c.exec_command(command,timeout=900)
        if script:i.write(script);i.flush();i.channel.shutdown_write()
        raw=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status()
        result={'exit':rc,'stderr':err}
        try:result['result']=json.loads(raw)
        except json.JSONDecodeError:result['output']=raw.decode(errors='replace')
        return result
    try:
        payload={n:base64.b64encode(v).decode() for n,v in data.items()}
        script='DEST='+repr(remote)+'\nROOT='+repr(R)+'\nPAYLOAD='+repr(payload)+'\n'+'''from pathlib import Path
import base64,hashlib,json,os
p=Path(DEST);r=Path(ROOT)
assert p.parent==r/'control' and p.name.startswith('fo_continuous_assets_') and not p.exists()
p.mkdir(mode=0o700)
result={}
for name,v in PAYLOAD.items():
 assert Path(name).name==name
 raw=base64.b64decode(v);f=p/name
 with f.open('xb') as out:out.write(raw)
 os.chmod(f,0o644);assert f.read_bytes()==raw
 result[name]=hashlib.sha256(raw).hexdigest()
inc=p/'include/common/utils';inc.mkdir(parents=True)
(inc/'oai_fo_phase_continuous.h').write_bytes((p/'oai_fo_phase_continuous.h').read_bytes())
print(json.dumps(result))
'''
        record['upload']=call('sudo -n python3 -B -',script);save()
        assert record['upload']['exit']==0 and record['upload']['result']==hashes
        command='sudo -n python3 -B '+shlex.quote(remote+'/build_isolated.py')
        record['inspect']=call(command);save();assert record['inspect']['exit']==0
        record['build']=call(command+' --build');save();assert record['build']['exit']==0
        state=record['build']['result'];assert state['status']=='isolated_built_not_installed' and state['protected_unchanged']
        operation=state['operation'];assert operation.startswith(R+'/private/ue-fo-continuous-')
        for name in ['manifest.json','baseline-compile.log','baseline-link.log','candidate-compile.log','candidate-link.log']:
            _,out,err=c.exec_command('sudo -n cat '+shlex.quote(operation+'/'+name),timeout=30)
            raw=out.read();assert out.channel.recv_exit_status()==0
            (HERE/('built-'+name)).write_bytes(raw)
        assert json.loads((HERE/'built-manifest.json').read_text())==state
        record['authoritative_manifest_retrieved']=True;save()
        return state
    except BaseException as e:record['error']=repr(e);save();raise
    finally:c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute-build',action='store_true');args=p.parse_args()
    if args.execute_build:
        s=execute();print(json.dumps({k:s[k] for k in ('status','operation','candidate_main_sha256','candidate_archive_sha256','candidate_object_sha256','protected_unchanged','active_resync_logic_preserved')},indent=2))
    else:print(json.dumps({'status':'local_plan_no_network','assets':{n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in NAMES}},indent=2))
