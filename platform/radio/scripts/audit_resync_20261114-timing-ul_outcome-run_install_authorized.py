from pathlib import Path
import datetime,hashlib,json,shlex,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import remote_ops
A=Path(__file__).resolve().parent
OP='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/gnb-ul-outcome-20261116T082042'
client=remote_ops.connect('gnb');receipt={'RF_started':False,'operation':OP}
try:
    temp='/tmp/oran-ul-install-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S')
    sf=client.open_sftp();sf.mkdir(temp);assets={}
    for name in ('install_candidate.py','verify_gnb_rx_burst.py'):
        data=(A/name).read_bytes();assets[name]=hashlib.sha256(data).hexdigest()
        with sf.open(temp+'/'+name,'wb') as f:f.write(data)
    code="""from pathlib import Path
import hashlib,json,shutil
source=Path(SOURCE);dest=Path(DEST);dest.mkdir(exist_ok=False)
for name,expected in ASSETS.items():
 p=source/name;assert hashlib.sha256(p.read_bytes()).hexdigest()==expected
 shutil.copyfile(p,dest/name);assert hashlib.sha256((dest/name).read_bytes()).hexdigest()==expected
print('sealed_assets_copied')
""".replace('SOURCE',repr(temp)).replace('DEST',repr(OP+'/install-assets')).replace('ASSETS',repr(assets))
    stdin,out,err=client.exec_command('sudo -n python3 -',timeout=30);stdin.write(code);stdin.channel.shutdown_write();out.read();assert out.channel.recv_exit_status()==0,err.read().decode()
    receipt['assets']=assets
    for label,flag in [('inspect',''),('execute',' --execute')]:
        _,out,err=client.exec_command('sudo -n python3 '+shlex.quote(OP+'/install-assets/install_candidate.py')+flag,timeout=60)
        stdout=out.read().decode();stderr=err.read().decode();status=out.channel.recv_exit_status()
        receipt[label]={'exit':status,'stdout':stdout,'stderr':stderr}
        print(label,status,stdout,stderr[-3000:],flush=True)
        if status:break
    for remote,local in [(OP+'/install-receipt.json','install-receipt.json'),(OP+'/../..'+'/candidates/rlc-poll-highest-v2-ul-outcome01/state.json','registered-stage.json')]:
        _,out,err=client.exec_command('sudo -n cat '+shlex.quote(remote));data=out.read();status=out.channel.recv_exit_status()
        if status==0:(A/local).write_bytes(data)
    assert receipt.get('execute',{}).get('exit')==0,'Install did not complete'
finally:
    client.close();receipt['SSH_closed']=True
    (A/'installation-execution-result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print('SSH_CLOSED',flush=True)
