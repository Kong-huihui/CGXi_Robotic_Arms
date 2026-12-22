"""Collect this case's private LLR files after RF is OFF; default no SSH.

An explicit --execute-after-rf-off is required. A read-only remote process check
must show no radio or radio_session supervisor before any file transfer. This
does not stop processes or restore settings. Never prints raw LLR or credentials.
"""
from pathlib import Path
import argparse,hashlib,json,re,shlex,stat,sys
HERE=Path(__file__).resolve().parent;WORKSPACE=HERE.parents[2]
REMOTE='/home/kong/fix_oran/hardware_migration_20261113'

def collect(case,output,execute=False):
    if not re.fullmatch('[A-Za-z0-9_-]+',case):raise ValueError('Invalid case')
    if not execute:return {'mode':'plan_no_SSH','role':'ue','case':case,'source':REMOTE+'/private/'+case+'/llr-capture','output':str(output),'requires_RF_off':True}
    output=Path(output)
    if output.exists():raise ValueError('Output directory already exists')
    sys.path.insert(0,str(WORKSPACE));from remote_ops import connect
    client=connect('ue');rows=[]
    try:
        code=r'''
from pathlib import Path
import json
root=Path(ROOT);work=root/'private'/CASE;cap=work/'llr-capture'
assert work.resolve()==work and cap.resolve()==cap and not cap.is_symlink()
for proc in Path('/proc').glob('[0-9]*'):
 try:
  assert (proc/'comm').read_text().strip() not in ('nr-uesoftmodem','nr-softmodem','lte-uesoftmodem','lte-softmodem'),'Radio still active'
  assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (proc/'cmdline').read_bytes().split(b'\0') if x),'Radio supervisor active'
 except (FileNotFoundError,ProcessLookupError):pass
proof=json.loads((cap/'provenance.json').read_text());summary=json.loads((cap/'summary.json').read_text())
assert proof['case']==CASE and proof['radio_stopped'] is True and proof['identity_gate_passed'] is True and proof['synthetic'] is False
assert proof['directory']==str(cap) and 1<=summary['written']<=12 and summary['pending']==summary['io_errors']==0 and summary['written']==summary['reserved']
print(json.dumps({'state_verified':True,'case':CASE,'source':str(cap),'records':summary['written'],'radio_off':True}))
'''.replace('ROOT',repr(REMOTE)).replace('CASE',repr(case))
        _,o,e=client.exec_command(shlex.join(['sudo','-n','python3','-c',code]),timeout=20);raw=o.read().decode();err=e.read().decode()
        if o.channel.recv_exit_status()!=0:raise RuntimeError('Remote RF-off/provenance check failed: '+err[-1200:])
        proof=json.loads(raw)
        # Root-owned0600 captures need a bounded read-only export through sudo;
        # no chmod, ownership change or intermediate public copies are made.
        output.mkdir(parents=True,mode=0o700,exist_ok=False)
        listing=r'''
from pathlib import Path
import json,re,stat
root=Path(DIR);out=[]
for p in root.iterdir():
 assert re.fullmatch(r'(summary|provenance)\.json|record-\d{3}(\.raw)?\.json|record-\d{3}\.llr16',p.name),'Unexpected capture file'
 s=p.lstat();assert stat.S_ISREG(s.st_mode) and not p.is_symlink()
 limit=800000 if p.suffix=='.llr16' else 131072
 assert 0<s.st_size<=limit
 out.append({'name':p.name,'bytes':s.st_size})
assert len(out)<=38 and sum(x['bytes'] for x in out)<=11200000
print(json.dumps(out))
'''.replace('DIR',repr(proof['source']))
        _,o,e=client.exec_command(shlex.join(['sudo','-n','python3','-c',listing]),timeout=15);raw=o.read().decode();err=e.read().decode()
        if o.channel.recv_exit_status()!=0:raise RuntimeError('Private listing failed: '+err[-1000:])
        items=json.loads(raw)
        for item in items:
            remote=proof['source']+'/'+item['name']
            _,o,e=client.exec_command(shlex.join(['sudo','-n','cat','--',remote]),timeout=20);data=o.read();err=e.read().decode()
            if o.channel.recv_exit_status()!=0 or len(data)!=item['bytes']:raise RuntimeError('Private capture transfer incomplete '+item['name'])
            with (output/item['name']).open('xb') as f:f.write(data)
            (output/item['name']).chmod(0o600);rows.append({**item,'sha256':hashlib.sha256(data).hexdigest()})
        from finalize_capture import finalize
        if any(p.name.endswith('.json') and re.fullmatch(r'record-\d{3}\.json',p.name) for p in output.iterdir()):
            finalized={'note':'Already finalized remotely; will validate complete bundle'}
        else:finalized=finalize(output)
        from batch_replay import checked_bundle
        checked=checked_bundle(output,HERE/'offline-registry.json')
        receipt={'mode':'private_collected_finalized','RF_started':False,'remote_RF_off_proof':proof,'files':rows,'finalized':finalized,'bundle':checked}
        (output/'transfer-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');(output/'transfer-receipt.json').chmod(0o600)
        return {'status':receipt['mode'],'output':str(output),'records':len(checked['records']),'high_resource_failure':checked['selection_assessment']['has_high_resource_failure_sample']}
    finally:client.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--execute-after-rf-off',action='store_true');a=p.parse_args()
    print(json.dumps(collect(a.case,a.output,a.execute_after_rf_off),indent=2))
