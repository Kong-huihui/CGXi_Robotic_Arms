"""Run only the parent-authorized HARQ deployment; credentials never logged."""
import concurrent.futures
import json
from pathlib import Path
import shlex
import sys
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect,credentials
root=Path(__file__).resolve().parent
def deploy(role):
    client=connect(role)
    try:
        package='/tmp/harq-link-deploy-'+uuid.uuid4().hex
        sftp=client.open_sftp();sftp.mkdir(package,0o700)
        for name in ('deploy_remote.py','source-manifest.json','nr_harq_link_diag.h',role+'-harq-link.patch'):
            sftp.put(str(root/name),package+'/'+name)
        command='sudo -S -p '+shlex.quote('')+' python3 '+shlex.quote(package+'/deploy_remote.py')+' '+role+' '+shlex.quote(package)
        stdin,stdout,stderr=client.exec_command(command,timeout=900)
        stdin.write(credentials()[role][2]+'\n');stdin.flush();stdin.channel.shutdown_write()
        output=stdout.read().decode();error=stderr.read().decode();code=stdout.channel.recv_exit_status()
        record={'role':role,'exit':code,'stderr':error}
        try:record['result']=json.loads(output)
        except ValueError:record['stdout']=output
        (root/('deployment-'+role+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
        result=record.get('result',{})
        if 'backup'in result:
            for name in ('deployment.json','diagnostic_default_off.log','rollback_original.log'):
                try:sftp.get(result['backup']+'/'+name,str(root/(role+'-'+name)))
                except OSError:pass
        return {'role':role,'exit':code,'phase':result.get('phase'),'backup':result.get('backup'),'changed_outputs':result.get('changed_outputs'),'collector_symbols':result.get('collector_symbols'),'stderr':error[-1000:]}
    finally:client.close()
if __name__=='__main__':
    with concurrent.futures.ThreadPoolExecutor(max_workers=2)as pool:
        for result in pool.map(deploy,('gnb','ue')):print(json.dumps(result),flush=True)
