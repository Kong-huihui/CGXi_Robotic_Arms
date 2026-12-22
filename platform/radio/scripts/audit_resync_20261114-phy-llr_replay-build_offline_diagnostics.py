"""Build/test new aggregate-only adapters in idle supplier scratch; never RF.

Six targeted comparisons against the original registered adapters, on existing
MCS19 ideal/random/zero fixtures. No original adapter/library/file is modified.
This does not repeat the prior broad capture/decoder validation suite.
"""
from pathlib import Path
import hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect

def execute():
    build=json.loads((HERE/'scratch-build.json').read_text());registry=json.loads((HERE/'offline-registry.json').read_text())
    source=HERE/'decoder_adapter_diagnostics.c';receipt={'RF':False,'owned_hosts_connected':False,'production_changed':False,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
    c=connect('vendor_gnb')
    try:
        _,o,e=c.exec_command("mktemp -d /tmp/oran-llr-stats.XXXXXX",timeout=15);stage=o.read().decode().strip();assert o.channel.recv_exit_status()==0,e.read().decode()
        assert stage.startswith('/tmp/oran-llr-stats.');receipt['stage']=stage
        with c.open_sftp() as s:s.put(str(source),stage+'/decoder_adapter_diagnostics.c')
        code=r'''
from pathlib import Path
import hashlib,json,subprocess
s=Path(STAGE);b=BUILD;registry=REGISTRY;old=Path(b['scratch']);result={'builds':[],'comparisons':[]}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(cmd,timeout=60):
 p=subprocess.run(['nice','-n','19','taskset','-c','2',*map(str,cmd)],capture_output=True,text=True,timeout=timeout)
 assert p.returncode==0,{'command':list(map(str,cmd)),'exit':p.returncode,'stderr':p.stderr[-2000:]}
 return p.stdout
def result_json(text):
 lines=[line for line in text.splitlines() if line.startswith('{')];assert len(lines)==1;return json.loads(lines[0])
libs={n:next((old/(n+'_snapshot/ran')).rglob('libldpc.so')) for n in ('own','vendor')}
protected={str(old/('adapter-'+n)):registry['adapters'][n]['adapter_sha256'] for n in ('own','vendor')}
protected.update({str(libs[n]):registry['adapters'][n]['library_sha256'] for n in ('own','vendor')})
for path,digest in protected.items():assert sha(path)==digest,('protected_input_changed',path)
for name in ('own','vendor'):
 cmd=next(x['command'] for x in b['builds'] if x['name']==name).copy()
 cmd[cmd.index(str(old/'decoder_adapter.c'))]=str(s/'decoder_adapter_diagnostics.c');cmd[-1]=str(s/('adapter-'+name))
 output=run(cmd,75);result['builds'].append({'name':name,'command':cmd,'exit':0,'sha256':sha(s/('adapter-'+name)),'stdout':output})
 for kind,payload in [('ideal',old/'nonzero-own-19.llr16'),('random',old/'readonly-random-19.llr16'),('zero',old/'readonly-zero-19.llr16')]:
  args=[libs[name],old/'nonzero-own-19.txt',payload,'shared']
  previous=result_json(run([old/('adapter-'+name),*args]));current=result_json(run([s/('adapter-'+name),*args]))
  before=dict(previous);after=dict(current);before.pop('elapsed_ns');after.pop('elapsed_ns')
  observed=[]
  for segment in after['segments']:
   d=segment.pop('packed8_statistics');r=segment['r']
   assert bool(d['observed'])==bool(segment['kernel_calls'])
   if d['observed']:
    assert d['negative']+d['positive']+d['zero']==d['data_samples']
    assert d['minus128']<=d['negative'] and d['plus127']<=d['positive'] and d['max_abs']<=128
    assert d['puncture_nonzero']==0 and d['filler_not127']==0
   observed.append({'r':r,**d})
  assert before==after,'Statistical wrapper changed an actual decoder result'
  result['comparisons'].append({'layout':name,'kind':kind,'all_original_fields_equal_except_elapsed':True,'input_sha256':previous['input_sha256'],
     'accepted':previous['accepted'],'packed_statistics':observed})
for path,digest in protected.items():assert sha(path)==digest,('protected_input_changed_after',path)
result.update(protected_unchanged=True,all_passed=len(result['comparisons'])==6,original_registry_unchanged=True)
print(json.dumps(result))
'''.replace('STAGE',repr(stage)).replace('BUILD',repr(build)).replace('REGISTRY',repr(registry))
        _,o,e=c.exec_command(shlex.join(['python3','-c',code]),timeout=180);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status()
        receipt.update(exit=rc,stderr=err)
        if not rc:receipt.update(json.loads(out))
        else:receipt['stdout']=out
    finally:
        c.close();(HERE/'offline-diagnostics-build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    if receipt.get('all_passed'):
        for item in receipt['builds']:
            registered=registry['adapters'][item['name']];registered['adapter_sha256']=item['sha256'];registered['adapter_source_sha256']=receipt['source_sha256']
            registered['diagnostic_extension']='Packed8 aggregates excluding puncture/filler; unchanged real decoder/CRC; boundary occupancy is not exact clipping count.'
        (HERE/'offline-diagnostics-registry.json').write_text(json.dumps(registry,indent=2)+'\n')
    return {key:receipt.get(key) for key in ('stage','exit','all_passed','protected_unchanged','owned_hosts_connected')}

if __name__=='__main__':print(json.dumps(execute(),indent=2))
