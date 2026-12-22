"""Independent local parser/AST/environment/stage review; no SSH or RF."""
from pathlib import Path
import argparse,ast,contextlib,copy,hashlib,importlib.util,io,json,re,subprocess,sys,tempfile,textwrap,types
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'audit_timing/rlc_launcher_review';OUT.mkdir(exist_ok=True)
FILES=['platform_control.py','radio_session.py','run_link_trial.py','verify_gnb_rlc_poll.py']
source={f:(ROOT/f).read_text(encoding='utf-8') for f in FILES}
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def parse(name,argv):
 s=source[name];begin=s.index('p=argparse.ArgumentParser');end=s.index("if a.action!='status'") if name=='platform_control.py' else s.index('os.umask(')
 ns={'argparse':argparse,'re':re,'os':types.SimpleNamespace(geteuid=lambda:0)}
 saved=sys.argv;sys.argv=[name,*argv]
 try:
  with contextlib.redirect_stderr(io.StringIO()):exec(compile(s[begin:end],name+'-guard-only','exec'),ns)
  return ns['a']
 except (AssertionError,SystemExit):return None
 finally:sys.argv=saved

stage='rlc-poll-highest-v2-review01';tests=[];known_findings=[]
for file,prefix in [('platform_control.py',['start','review']),('radio_session.py',['gnb','review'])]:
 cases=[('default',[],True),('explicit_OFF',['--gnb-rlc-poll-stage',stage],True),
 ('explicit_ON',['--gnb-rlc-poll-stage',stage,'--gnb-rlc-poll-highest'],True),
 ('ON_without_stage',['--gnb-rlc-poll-highest'],False),
 ('gnb_reference',['--gnb-rlc-poll-stage',stage,'--gnb-reference'],False),
 ('ue_reference',['--gnb-rlc-poll-stage',stage,'--ue-reference'],False),
 ('pipeline_variant',['--gnb-rlc-poll-stage',stage,'--ue-pipeline-variant','bad'],False)]
 for value in ['../outside','rlc-poll-highest-v2-a/b','rlc-poll-highest-v2-a;true','rlc-poll-highest-v1-old','rlc-poll-highest-v2-','']:
  cases.append(('bad_name_'+value,['--gnb-rlc-poll-stage',value],False))
 for name,args,want in cases:
  a=parse(file,prefix+args);got=a is not None
  if name=='bad_name_' and got:
   known_findings.append(file+': explicitempty stage silentlytreatedasomitted');tests.append({'file':file,'case':name,'accepted':True,'pass':False});continue
  assert got==want,(file,name,want)
  tests.append({'file':file,'case':name,'accepted':want,'pass':True})
assert parse('radio_session.py',['ue','review','--gnb-rlc-poll-stage',stage]) is None
tests.append({'file':'radio_session.py','case':'UE_role','accepted':False,'pass':True})

s=source['platform_control.py'];begin=s.index('   driver=a.ue_driver');end=s.index("   print(role,'supervisor launch'",begin)
forward={}
for enabled in [False,True]:
 a=parse('platform_control.py',['start','review','--gnb-rlc-poll-stage',stage]+(['--gnb-rlc-poll-highest'] if enabled else []))
 for role in ['gnb','ue']:
  ns={'a':a,'role':role,'r':'/owned/'+role};exec(textwrap.dedent(s[begin:end]),ns)
  command=ns['command'];assert ('--gnb-rlc-poll-stage' in command)==(role=='gnb')
  assert ('--gnb-rlc-poll-highest' in command)==(role=='gnb' and enabled)
  forward[str(enabled)+'-'+role]=command

# Select only real env initialization/sanitization/RLC assignment statements.
nodes=[];active=False
for node in ast.parse(source['radio_session.py']).body:
 text=ast.get_source_segment(source['radio_session.py'],node) or ''
 if text=='env=os.environ.copy()':active=True;nodes.append(node);continue
 if active and 'OAI_RLC_POLL_HIGHEST_SN' in text:nodes.append(node)
 if text.startswith("if a.role=='ue': env['DPDKRF_RX_SHIFT']"):break
env_results={}
for enabled in [False,True]:
 for inherited in [None,'0','1','invalid']:
  ns={'a':types.SimpleNamespace(gnb_rlc_poll_highest=enabled),'os':types.SimpleNamespace(environ={} if inherited is None else {'OAI_RLC_POLL_HIGHEST_SN':inherited})}
  exec(compile(ast.Module(body=nodes,type_ignores=[]),'RLC-env-only','exec'),ns)
  want={'OAI_RLC_POLL_HIGHEST_SN':'1'} if enabled else {}
  assert ns['env']==want,(enabled,inherited,ns['env'])
  env_results[f'ON={enabled},inherited={inherited}']=ns['env']

dryruns=[]
for args,want in [([],True),(['--rlc-poll-stage',stage],True),(['--rlc-poll-stage',stage,'--rlc-poll-highest'],True),(['--rlc-poll-highest'],False),(['--rlc-poll-stage','../bad'],False),(['--rlc-poll-stage',''],False),(['--rlc-poll-stage',stage,'--gnb-reference','--no-mcs-ceiling','--no-harq-trace'],False),(['--rlc-poll-stage',stage,'--reference-reliable-v2','--no-harq-trace'],False)]:
 q=subprocess.run([sys.executable,str(ROOT/'run_link_trial.py'),'review','--dry-run',*args],capture_output=True,text=True,timeout=5)
 assert (q.returncode==0)==want,(args,q.stderr)
 if want:
  output=json.loads(q.stdout)['arguments']
  assert ('--gnb-rlc-poll-stage' in output)==('--rlc-poll-stage' in args)
  assert ('--gnb-rlc-poll-highest' in output)==('--rlc-poll-highest' in args)
 dryruns.append({'args':args,'accepted':want,'pass':True})

spec=importlib.util.spec_from_file_location('rlc_gate_review',ROOT/'verify_gnb_rlc_poll.py');g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
supplier=ROOT/'audit_vendor_rf/rlc_poll_candidate/verify_gnb_rlc_poll.py'
assert sha(supplier)==sha(ROOT/'verify_gnb_rlc_poll.py')
assert sha(supplier.parent/'candidate_v2/nr_rlc_entity_am.c')==g.SOURCE_SHA
oldtests=json.loads((supplier.parent/'gate-test-results.json').read_text());proof=json.loads(oldtests['stdout'])
assert oldtests['returncode']==0 and proof['count']==37
gate_tests=[]
for mode in [False,True]:
 rec={'schema':1,'enabled':mode,'scope':'process_all_am','selection':'highest_wait_sn' if mode else 'legacy_wait_head'}
 good=g.PREFIX+json.dumps(rec)
 r=g.verify_records(good,mode);assert r['state_verified'] and not r['timeout_execution_verified'];gate_tests.append('valid'+str(mode))
 for bad in [good+'\n'+good,good+' badtrailer',good.replace('"schema": 1','"schema": true'),good.replace('"enabled": '+str(mode).lower(),'"enabled": 1'),good.replace('process_all_am','DRB1'),good.replace('"schema": 1','"schema": 1,"schema": 1')]:
  assert not g.verify_records(bad,mode)['state_verified'];gate_tests.append('negative')
 assert not g.verify_records(good,not mode)['state_verified'];gate_tests.append('opposite')

# Filesystem stage/hash fixtures are local. Live Linux /proc tests are covered
# by the byte-identical supplier helper's preserved 37-case executed proof.
stage_checks=[]
with tempfile.TemporaryDirectory(prefix='rlc-stage-review-') as td:
 root=Path(td).resolve();g.ROOT=root;build=root/'ran/build-dpdkrf';build.mkdir(parents=True)
 exe=build/'nr-softmodem';exe.write_bytes(b'non-executable test fixture')
 st=root/'candidates'/stage;st.mkdir(parents=True)
 state={'phase':'complete','stage':str(st),'source_sha256':g.SOURCE_SHA,'main_sha256':g.sha(exe),'current':{str(exe):{'sha256':g.sha(exe)}}}
 def save(s):(st/'state.json').write_text(json.dumps(s))
 save(state);assert g.checked_stage(root,st)==(exe,g.sha(exe));stage_checks.append('valid')
 for key,value in [('phase','failed_manual_rollback_required'),('rf_restart_forbidden',True),('source_sha256','0'*64),('main_sha256','0'*64),('stage','wrong')]:
  bad=copy.deepcopy(state);bad[key]=value;save(bad)
  try:g.checked_stage(root,st);raise RuntimeError('Stage guard accepted '+key)
  except ValueError:stage_checks.append('reject_'+key)
 save(state)
 exe.write_bytes(b'changed executable')
 try:g.checked_stage(root,st);raise RuntimeError('Stage guard accepted changed main')
 except ValueError:stage_checks.append('reject_changed_main')

rs=source['radio_session.py'];ps=source['platform_control.py']
positions={'checked_stage':rs.index(' checked_stage(root,rlc_stage_path)'), 'Popen':rs.index('proc=subprocess.Popen('),
 'register_launch':rs.index("manifest['gnb_rlc_poll']=register_launch"),'gate_before_ready':ps.index("strategy=json.loads(call('gnb',f'sudo -n python3 {ROOTS[\"gnb\"]}/scripts/verify_gnb_rlc_poll.py"), 'PDU_READY':ps.index("print('PDU_SESSION_READY'")}
assert positions['checked_stage']<positions['Popen']<positions['register_launch']
assert positions['gate_before_ready']<positions['PDU_READY']
assert "k.startswith('OAI_RLC_')" in rs
assert 'manifest[\'gnb_rlc_poll\']' in rs
for f in FILES:assert (ROOT/f).read_text(encoding='utf-8')==source[f],'File changed during review'
report={'status':'review_pass_no_blocking_findings' if not known_findings else 'known_input_validation_issue','scope':'Local only, no root-file edits, no remote operations or RF','known_findings':known_findings,
 'hashes':{f:sha(ROOT/f) for f in FILES},'parser_tests':tests,'command_forwarding':forward,'env_cases':env_results,
 'dryruns':dryruns,'pure_gate_cases':gate_tests,'local_stage_cases':stage_checks,'AST_order':positions,
 'reused_live_guard_proof':{'source_identical':True,'executed_cases':37,'artifact':str(supplier.parent/'gate-test-results.json')},
 'findings':['OFF and ON both bind the registeredstage;highest requiresstage.','Default/unregistered path removesinheritedRLC env;OFF omitskey instead of0.','OnlygNB receivesstage/ON flags;UE/reference/pipeline combinations rejected.','Root helper bindsstagehash/maininode/case/PIDgeneration/supervisor/cwd/argv/env/logFD and uniqueinitializationrecord.','Gate explicitly certifiesconfiguration only, notactualtimerexecution.'],
 'limits':['Actualmainbuild/stage doesnotexistyet; runtimegate cannot pass until vendor build completes and isregistered.','37liveLinuxproc guardcases were previously executed by vendoragent and exacthelperhashmatches; this independent pass did notrerun remoteprocesses.']}
(OUT/'review.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'status':report['status'],'parser_tests':len(tests),'env_cases':len(env_results),'dryruns':len(dryruns),'gate_cases':len(gate_tests),'stage_cases':len(stage_checks),'reused_actual_live_guard_cases':37}))
