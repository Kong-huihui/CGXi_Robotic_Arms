"""Compile exact generator/candidate on idle vendor; no ownUE or RF access."""
import hashlib,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];REPLAY=HERE.parent/'prach_replay';sys.path.insert(0,str(ROOT))
from remote_ops import connect
old=json.loads((REPLAY/'build-receipt.json').read_text(encoding='utf-8'))
src=(REPLAY/'private/replay/prach_generator.c').read_text(encoding='utf-8')
assert src.count('  const int16_t amp = prach_pdu->prach_tx_power;')==1
src=src.replace('#define INITIAL_SSS_NR 7','#include "common/utils/oai_prach_linear_amp.h"\n#define INITIAL_SSS_NR 7').replace('  const int16_t amp = prach_pdu->prach_tx_power;', '  const int16_t amp = oai_prach_select_linear_amp(prach_pdu->prach_tx_power, frame, slot, prach_pdu->ra_PreambleIndex);')
p=HERE/'private/fixture_generator.c';p.parent.mkdir(parents=True,exist_ok=True);p.write_text(src,encoding='utf-8',newline='\n')
references={str(a):json.loads((REPLAY/'private/templates'/('amp'+str(a))/'manifest.json').read_text(encoding='utf-8')) for a in [-32,0,32,64,128]}
c=connect('vendor_gnb')
def run(cmd,timeout=90):
 _,o,e=c.exec_command(cmd,timeout=timeout);a=o.read().decode();b=e.read().decode();return {'exit':o.channel.recv_exit_status(),'stdout':a,'stderr':b}
try:
 r=run('mktemp -d /tmp/oran-prach-policy.XXXXXX');assert r['exit']==0
 stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-prach-policy.')
 with c.open_sftp() as sf:
  sf.mkdir(stage+'/common');sf.mkdir(stage+'/common/utils')
  sf.mkdir(stage+'/openair1');sf.mkdir(stage+'/openair1/PHY');sf.mkdir(stage+'/openair1/PHY/NR_TRANSPORT')
  sf.put(str(REPLAY/'private/extra_headers/openair1/PHY/NR_TRANSPORT/nr_prach.h'),stage+'/openair1/PHY/NR_TRANSPORT/nr_prach.h')
  sf.put(str(HERE/'oai_prach_linear_amp.h'),stage+'/common/utils/oai_prach_linear_amp.h')
  sf.put(str(p),stage+'/fixture_generator.c')
  sf.put(str(HERE/'private/preview/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c'),stage+'/candidate-nr_prach.c')
  with sf.open(stage+'/references.json','w') as f:f.write(json.dumps(references))
 commands={};builds={}
 for kind in ['normal','sanitized','full_source_object']:
  cmd=[v.replace(old['stage']+'/prach_generator.c',stage+'/fixture_generator.c').replace(old['stage']+'/prach-generator',stage+'/fixture-'+kind) for v in old['command']]
  cmd.insert(cmd.index('cc')+1,'-I'+stage)
  if kind=='sanitized':
   cmd[cmd.index('-O2')]='-O1';cmd[cmd.index('cc')+1:cmd.index('cc')+1]=['-fsanitize=address,undefined','-fno-omit-frame-pointer']
  elif kind=='full_source_object':
   cmd=[x for x in cmd if x not in [old['stage']+'/signal_energy.c','-ldl','-lm']]
   cmd[cmd.index(stage+'/fixture_generator.c')]=stage+'/candidate-nr_prach.c';cmd.insert(cmd.index('cc')+1,'-c')
  commands[kind]=cmd;builds[kind]=run(shlex.join(cmd));assert builds[kind]['exit']==0,(kind,builds[kind])
 remote=r'''
import hashlib,json,os,pathlib,resource,subprocess,sys
base=pathlib.Path(sys.argv[1]);dft=sys.argv[2]
refs=json.loads((base/'references.json').read_text());results=[]
def nocore():resource.setrlimit(resource.RLIMIT_CORE,(0,0))
for kind in ['normal','sanitized']:
 for mode,request,reference in [(None,-32,-32),(None,0,0),('32',-34,32),('32',-15,32),('32',0,32),('32',20,32),('64',-34,64),('64',-15,64),('64',0,64),('64',20,64),('128',-34,128),('128',-15,128),('128',0,128),('128',20,128)]:
  name=kind+'-'+str(mode)+'-'+str(request);target=base/name;target.mkdir()
  env=dict(os.environ);env.pop('DPDKRF_PRACH_LINEAR_AMP',None)
  if mode is not None:env['DPDKRF_PRACH_LINEAR_AMP']=mode
  env['ASAN_OPTIONS']='detect_leaks=0:abort_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1'
  p=subprocess.run(['nice','-n','15','taskset','-c','2,3',str(base/('fixture-'+kind)),dft,str(target),str(request),'273'],env=env,text=True,capture_output=True,timeout=30,preexec_fn=nocore)
  (target/'stdout.txt').write_text(p.stdout);(target/'stderr.txt').write_text(p.stderr)
  expect={('preamble-%02d.iq16'%x['preamble']):x['sha256'] for x in refs[str(reference)]}
  match=p.returncode==0 and all((target/n).exists() and hashlib.sha256((target/n).read_bytes()).hexdigest()==h for n,h in expect.items())
  init=p.stderr.count('PRACH_LINEAR_AMP_INIT');calls=p.stderr.count('PRACH_LINEAR_AMP_CALL')
  passed=match and init==(0 if mode is None else 1) and calls==(0 if mode is None else 16)
  results.append(dict(kind=kind,mode=mode,requested_dbm=request,reference=reference,exit=p.returncode,all64_waveforms_exact=match,init_logs=init,call_logs=calls,passed=passed))
 for bad in ['0','-32','31','129','2048','32 ',' 32','64x']:
  env=dict(os.environ,DPDKRF_PRACH_LINEAR_AMP=bad,ASAN_OPTIONS='detect_leaks=0:abort_on_error=1',UBSAN_OPTIONS='halt_on_error=1')
  p=subprocess.run([str(base/('fixture-'+kind)),dft,str(base),'-32','273'],env=env,text=True,capture_output=True,timeout=30,preexec_fn=nocore)
  results.append(dict(kind=kind,invalid_mode=bad,exit=p.returncode,passed=p.returncode!=0 and 'DPDKRF_PRACH_LINEAR_AMP must be' in p.stderr))
out={'results':results,'all_passed':all(x['passed'] for x in results),'cases':len(results),'full_waveform_comparisons':28*64,'RF':False,'ownUE_connected':False,'ASan_UBSan':True,'leak_check':False}
(base/'test-results.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
'''
 with c.open_sftp() as sf:
  with sf.open(stage+'/run_tests.py','w') as f:f.write(remote)
 result=run(shlex.join(['python3',stage+'/run_tests.py',stage,old['headers_stage']+'/libdfts-own.so']),180)
 assert result['exit']==0,result
 proof=json.loads(result['stdout'].splitlines()[-1]);proof.update({'stage':stage,'builds':builds,'commands':commands,'fixture_source_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'candidate_header_sha256':hashlib.sha256((HERE/'oai_prach_linear_amp.h').read_bytes()).hexdigest()})
 (HERE/'scratch-test-results.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:proof[k] for k in ['stage','all_passed','cases','full_waveform_comparisons','RF','ownUE_connected','ASan_UBSan','leak_check']}))
 assert proof['all_passed']
finally:c.close()
