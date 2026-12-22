"""Upload exact reviewed assets and inspect; --execute additionally applies.

Run only in a root-agent-authorized maintenance window. This uploader never
starts RF or accesses UE. --check-local does not connect to any host.
"""
from pathlib import Path
import argparse,hashlib,json,shlex,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import remote_ops

BASE=Path(__file__).resolve().parent
ROOT='/home/yuzhuo/fix_oran/hardware_migration_20261113'
FILES=('apply_zero_cache_candidate.py','prototype-dpdkrf_lib.c',
       'vendor_rf_tx_zero_cache.h','current_source/manifest.json')

def local_assets():
    manifest=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['default']=='off' and not manifest['deployed']
    data={}
    for rel in FILES:
        raw=(BASE/rel).read_bytes()
        assert b'\r' not in raw and not raw.startswith(b'\xef\xbb\xbf'),('Expected UTF8/LF asset',rel)
        raw.decode('utf-8')
        assert hashlib.sha256(raw).hexdigest()==manifest['assets'][rel],('Unreviewed asset hash',rel)
        data[rel]=raw
    assert hashlib.sha256(data['prototype-dpdkrf_lib.c']).hexdigest()==manifest['prototype_sha256']
    assert hashlib.sha256(data['vendor_rf_tx_zero_cache.h']).hexdigest()==manifest['header_sha256']
    return manifest,data

def save(record):
    target=BASE/'deployment-result.json';temp=target.with_suffix('.json.tmp')
    temp.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n')
    temp.replace(target)

def run_helper(client,helper,args):
    cmd='sudo -n python3 '+shlex.quote(helper)+args
    _,out,err=client.exec_command(cmd,timeout=180)
    output=out.read().decode(errors='replace');errors=err.read().decode(errors='replace')
    code=out.channel.recv_exit_status();result={'exit':code,'stderr':errors}
    try:result['result']=json.loads(output)
    except json.JSONDecodeError:result['stdout']=output
    return result

def retrieve(client,path,target):
    _,out,err=client.exec_command('sudo -n cat '+shlex.quote(path),timeout=20)
    data=out.read();errors=err.read().decode(errors='replace');code=out.channel.recv_exit_status()
    assert code==0,(path,errors)
    target.write_bytes(data)

def deploy(execute=False):
    manifest,assets=local_assets()
    remote=ROOT+'/control/tx_zero_cache_assets_'+str(time.time_ns())
    record={'role':'gnb','mode':'execute' if execute else 'inspect',
            'authorization':'Requires root-agent maintenance-window instruction; --execute is not implicit approval',
            'assets_directory':remote,'RF_started':False,
            'asset_hashes':{r:hashlib.sha256(b).hexdigest() for r,b in assets.items()},
            'expected_source_before':manifest['baseline_source_sha256'],
            'expected_library_before':manifest['baseline_library_sha256']}
    c=remote_ops.connect('gnb')
    try:
        sf=c.open_sftp()
        try:
            try:sf.stat(ROOT+'/control')
            except FileNotFoundError:sf.mkdir(ROOT+'/control')
            sf.mkdir(remote);sf.mkdir(remote+'/current_source')
            for rel,raw in assets.items():
                with sf.open(remote+'/'+rel,'wb') as stream:stream.write(raw)
                sf.chmod(remote+'/'+rel,0o644)
                with sf.open(remote+'/'+rel,'rb') as stream:observed=stream.read()
                assert observed==raw,('Remote byte mismatch',rel)
        finally:sf.close()
        record['upload_exact_bytes_verified']=True;save(record)
        helper=remote+'/apply_zero_cache_candidate.py'
        phases=[('inspect','')]+([('execute',' --execute')] if execute else [])
        for phase,args in phases:
            result=run_helper(c,helper,args);record[phase]=result;save(record)
            print(json.dumps({'phase':phase,'exit':result['exit'],'status':result.get('result',{}).get('status'),'stderr':result['stderr']}),flush=True)
            if result['exit']:
                raise RuntimeError(phase+' failed; inspect local record and guarded helper backup manifest. Never bypass rollback guards.')
        if not execute:
            assert record['inspect']['result']['status']=='inspected_read_only'
            return record
        state=record['execute']['result']
        assert state['status']=='applied_default_off' and state['RF_started'] is False
        operation=state['operation']
        assert operation.startswith(ROOT+'/backups/gnb-tx-zero-cache-')
        for name in ('manifest.json','build.log'):
            retrieve(c,operation+'/'+name,BASE/('deployed-'+name))
        observed=json.loads((BASE/'deployed-manifest.json').read_text(encoding='utf-8'))
        assert observed==state,'Retrieved authoritative manifest differs from helper result'
        assert state['before'][ROOT+'/driver-source/dpdkrf_lib.c']['sha256']==manifest['baseline_source_sha256']
        assert state['before'][ROOT+'/driver-source/OAI_IF/libdpdkrf.so']['sha256']==manifest['baseline_library_sha256']
        assert state['after_source']==manifest['prototype_sha256'] and state['new_header_sha256']==manifest['header_sha256']
        assert state['protected_before']==state['protected_after_build']
        record['authoritative_manifest_retrieved']=True
        record['rollback_command']='sudo -n python3 '+shlex.quote(helper)+' --rollback '+shlex.quote(operation)+' --execute'
        save(record)
        print(json.dumps({'status':state['status'],'operation':operation,'assets':remote,
                          'binary_after':state['candidate_lib_sha256'],'protected_unchanged':True,
                          'RF_started':False,'rollback_command':record['rollback_command']},indent=2))
        return record
    except BaseException as e:
        record['uploader_error']=repr(e);save(record)
        raise
    finally:c.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    choices=parser.add_mutually_exclusive_group()
    choices.add_argument('--execute',action='store_true')
    choices.add_argument('--check-local',action='store_true',help='Validate exact reviewed UTF8/LF hashes; no network')
    args=parser.parse_args()
    if args.check_local:
        _,assets=local_assets()
        print(json.dumps({'status':'local_assets_verified_no_network','assets':{r:hashlib.sha256(b).hexdigest() for r,b in assets.items()}},indent=2))
    else:deploy(args.execute)
