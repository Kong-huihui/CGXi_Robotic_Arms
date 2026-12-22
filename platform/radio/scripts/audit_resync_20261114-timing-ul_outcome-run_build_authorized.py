from pathlib import Path
import datetime,hashlib,json,shlex,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import remote_ops
A=Path(__file__).resolve().parent
client=remote_ops.connect('gnb')
receipt={'RF_started':False,'installed':False}
try:
    remote='/tmp/oran-ul-outcome-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S')
    sf=client.open_sftp();sf.mkdir(remote)
    assets=['build_isolated.py','build-inventory.json','candidate-manifest.json','gNB_scheduler_ulsch.c','oai_ul_outcome_diag.h','fixture.c']
    receipt['uploaded_assets']={}
    for name in assets:
        data=(A/name).read_bytes()
        with sf.open(remote+'/'+name,'wb') as f:f.write(data)
        with sf.open(remote+'/'+name,'rb') as f:assert f.read()==data
        receipt['uploaded_assets'][name]=hashlib.sha256(data).hexdigest()
    ra='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_RA.c'
    with sf.open(ra,'rb') as f:(A/'gNB_scheduler_RA.current.c').write_bytes(f.read())
    print('assets_uploaded_RA_fetched',flush=True)
    for name,flag in [('inspect',''),('build',' --build')]:
        _,out,err=client.exec_command('sudo -n python3 '+shlex.quote(remote+'/build_isolated.py')+flag,timeout=420)
        stdout=out.read().decode();stderr=err.read().decode();code=out.channel.recv_exit_status()
        receipt[name]={'exit':code,'stdout':stdout,'stderr':stderr}
        (A/'execution-result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
        print(name,code,stdout[-1000:],stderr[-2000:],flush=True)
        if name=='build' and stdout.strip():
            last=json.loads(stdout.strip().splitlines()[-1]);op=last['operation'];receipt['operation']=op
            _,o,e=client.exec_command('sudo -n cat '+shlex.quote(op+'/built-manifest.json'))
            raw=o.read();assert o.channel.recv_exit_status()==0
            (A/'built-manifest.json').write_bytes(raw)
            if code:
                for label in ('candidate-compile','baseline-link','candidate-link','fixture-compile','fixture-0','fixture-1','ldd-r'):
                    _,o,e=client.exec_command('sudo -n tail -c 6000 '+shlex.quote(op+'/'+label+'.log'))
                    b=o.read();o.channel.recv_exit_status()
                    if b:(A/(label+'.log')).write_bytes(b)
        assert code==0, name
finally:
    client.close();receipt['SSH_closed']=True
    (A/'execution-result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print('SSH_CLOSED',flush=True)
