"""Authorized tiny compile/test in vendor scratch; no production writes or RF."""
from pathlib import Path
import base64,hashlib,json,time
import fetch_sources as fetch

FILES=['sync_state_harness.c','baseline-sync-functions.inc','candidate-sync-functions.inc']
assets={name:base64.b64encode((fetch.OUT/name).read_bytes()).decode() for name in FILES}
prefix=fetch.CODE[:fetch.CODE.index('def git(')]
code=prefix+r'''
assert not radios and not supervisors, 'host_RF_present'
scratch=Path('/home/oi/fix_oran_audit')/('resync-state-'+str(time.time_ns()))
scratch.mkdir(parents=True,exist_ok=False)
receipt={'read_only_production':True,'RF_started':False,'scratch':str(scratch),
         'all_radio_processes':radios,'radio_supervisors':supervisors,'assets':{},'tests':[]}
for name,b64 in ASSETS.items():
 assert name in ['sync_state_harness.c','baseline-sync-functions.inc','candidate-sync-functions.inc']
 raw=base64.b64decode(b64);(scratch/name).write_bytes(raw)
 receipt['assets'][name]=hashlib.sha256(raw).hexdigest()
def run(argv,env=None):
 p=subprocess.run(['taskset','-c','0','nice','-n','19',*argv],cwd=scratch,env=env,
                  capture_output=True,text=True,timeout=35)
 return {'argv':argv,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
for label in ['baseline','candidate']:
 flags=['-DBASELINE'] if label=='baseline' else []
 binary='sync-state-'+label
 build=run(['gcc','-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror',
            '-fsanitize=address,undefined','-fno-omit-frame-pointer',*flags,
            'sync_state_harness.c','-o',binary])
 item={'label':label,'build':build};receipt['tests'].append(item)
 if build['exit']:break
 env=dict(os.environ);env.update(ASAN_OPTIONS='detect_leaks=1:abort_on_error=1',UBSAN_OPTIONS='halt_on_error=1')
 item['run']=run(['./'+binary],env)
 item['binary_sha256']=hashlib.sha256((scratch/binary).read_bytes()).hexdigest()
 if item['run']['exit']:break
receipt['pass']=len(receipt['tests'])==2 and all(t['build']['exit']==0 and t.get('run',{}).get('exit')==0 for t in receipt['tests'])
(scratch/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps(receipt),flush=True)
'''
client=fetch.remote_ops.connect('vendor_ue')
try:
 stdin,stdout,stderr=client.exec_command('python3 -B -',timeout=120)
 stdin.write('ROOTPATH='+repr(fetch.ROOTS['vendor_ue'])+'\nASSETS='+repr(assets)+'\n'+code)
 stdin.flush();stdin.channel.shutdown_write()
 raw=stdout.read();rc=stdout.channel.recv_exit_status()
 assert rc==0,'vendor_scratch_harness_failed'
 result=json.loads(raw)
 (fetch.OUT/'sync-state-harness-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
 print(json.dumps(result,indent=2))
 assert result['pass'],'state_harness_failed'
finally:client.close()
