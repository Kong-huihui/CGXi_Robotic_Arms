"""Bounded real-library tests in the previously created supplier scratch only."""
from pathlib import Path
import hashlib
import json
import shlex
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
import remote_ops

build = json.loads((HERE/'scratch-build.json').read_text())
scratch = build['scratch']
assert scratch.startswith('/tmp/oai-llr-replay-') and '..' not in scratch
record = {'scope': 'independent supplier scratch only; no RF or production writes',
          'scratch': scratch, 'sources': {}}
client = remote_ops.connect('vendor_gnb')
try:
    sftp = client.open_sftp()
    for leaf in ('decoder_adapter.c', 'fixture_encoder.c', 'nr_segmentation.c'):
        source = HERE/leaf
        sftp.put(str(source), scratch+'/'+leaf)
        sftp.chmod(scratch+'/'+leaf, 0o600)
        record['sources'][leaf] = hashlib.sha256(source.read_bytes()).hexdigest()
    sftp.close()
    script = r'''
import hashlib,json,pathlib,subprocess,os
s=pathlib.Path(SCRATCH);previous=BUILD
result={'builds':[],'fixtures':[],'replays':[]}
def run(cmd,timeout=30,env=None):
 p=subprocess.run(['nice','-n','19','taskset','-c','0',*cmd],capture_output=True,text=True,timeout=timeout,env=env)
 return {'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
def parsed(r):
 lines=[x for x in r['stdout'].splitlines() if x.startswith('{')]
 return json.loads(lines[-1]) if len(lines)==1 else None
libraries={name:next((s/(name+'_snapshot/ran')).rglob('libldpc.so')) for name in ['own','vendor']}
for name in ['own','vendor']:
 cmd=next(x['command'] for x in previous['builds'] if x['name']==name).copy()
 ix=cmd.index(str(s/'decoder_adapter.c'));cmd[ix]=str(s/'fixture_encoder.c');cmd.insert(ix+1,str(s/'nr_segmentation.c'))
 cmd[-1]=str(s/('encoder-'+name))
 b=run(cmd,75);b.update(name=name,kind='fixture_encoder',command=cmd);result['builds'].append(b)
 if b['exit']:break
else:
 for origin in ['own','vendor']:
  for mcs,A in [(19,118896),(20,131176),(21,143400)]:
   prefix=s/('nonzero-'+origin+'-'+str(mcs))
   f=run([str(s/('encoder-'+origin)),str(libraries[origin]),str(prefix),str(A),'235872',str(mcs)])
   expected=parsed(f);f.update(origin=origin,mcs=mcs,result=expected);result['fixtures'].append(f)
   if f['exit'] or not expected:continue
   for name in ['own','vendor']:
    for mode in ['shared','independent']:
     r=run([str(s/('adapter-'+name)),str(libraries[name]),str(prefix)+'.txt',str(prefix)+'.llr16',mode])
     actual=parsed(r)
     okay=bool(not r['exit'] and actual and actual['accepted'] and actual['tb_crc_ok'] and not actual['zero_pdu_rejected'] and actual['output_sha256']==expected['expected_output_sha256'] and actual['input_sha256']==expected['input_sha256'] and all(x['kernel_calls']==1 and x['crc_ok'] for x in actual['segments']))
     result['replays'].append({'origin':origin,'decoder':name,'mcs':mcs,'mode':mode,'passed':okay,'exit':r['exit'],'result':actual,'stderr':r['stderr'],'unparsed_stdout':r['stdout'] if not actual else None})
result['library_sha256']={k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in libraries.items()}
result['all_passed']=len(result['replays'])==24 and all(x['passed'] for x in result['replays'])
print(json.dumps(result))
'''.replace('SCRATCH', repr(scratch)).replace('BUILD', repr(build))
    _, stdout, stderr = client.exec_command('python3 -c '+shlex.quote(script), timeout=240)
    raw = stdout.read().decode()
    record['exit'] = stdout.channel.recv_exit_status()
    record['stderr'] = stderr.read().decode()
    if record['exit'] == 0:
        record.update(json.loads(raw))
    else:
        record['stdout'] = raw
finally:
    client.close()
    (HERE/'roundtrip-results.json').write_text(json.dumps(record,indent=2)+'\n', encoding='utf-8')
print(json.dumps({'exit':record.get('exit'),'passed':record.get('all_passed'),
    'builds':[{k:v for k,v in x.items() if k not in ('command','stdout')} for x in record.get('builds',[])],
    'fixtures':[{k:v for k,v in x.items() if k!='stdout'} for x in record.get('fixtures',[])],
    'replays':[{k:x[k] for k in ('origin','decoder','mcs','mode','passed','exit')} for x in record.get('replays',[])]}))
