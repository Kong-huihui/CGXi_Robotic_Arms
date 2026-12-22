"""Independent local-only review of root-owned launchers; no SSH/runpy launch."""
from pathlib import Path
import argparse,ast,contextlib,hashlib,importlib.util,io,json,re,subprocess,sys,textwrap,types
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
files=['platform_control.py','radio_session.py','run_link_trial.py','verify_gnb_tx_zero_cache.py']
captured={n:(ROOT/n).read_text(encoding='utf-8') for n in files}

def parse_guard(name,args):
 s=captured[name];start=s.index('p=argparse.ArgumentParser')
 end=s.index("if a.action!='status'") if name=='platform_control.py' else s.index('os.umask(')
 # This slice contains only parser construction, argument validation and
 # guarded helper imports. Valid cases here do not enable those imports.
 namespace={'argparse':argparse,'re':re,'os':types.SimpleNamespace(geteuid=lambda:0)}
 saved=sys.argv;sys.argv=[name,*args]
 try:
  with contextlib.redirect_stderr(io.StringIO()):exec(compile(s[start:end],name+'-parser-only','exec'),namespace)
  return True,namespace['a']
 except (AssertionError,SystemExit):return False,None
 finally:sys.argv=saved

tests=[]
base=['--driver','rebuilt','--dpdk-haswell','--siso-copy-mode','both']
for name,prefix in [('platform_control.py',['start','review']),('radio_session.py',['gnb','review'])]:
 samples=[('default',base,True),('zero',base+['--gnb-tx-zero-cache'],True),('reuse',base+['--gnb-reuse-rx-mbuf'],True),
  ('both',base+['--gnb-tx-zero-cache','--gnb-reuse-rx-mbuf'],False),
  ('installed',base+['--gnb-tx-zero-cache','--driver','installed'],False),
  ('reference',base+['--gnb-tx-zero-cache','--gnb-reference'],False),
  ('without_haswell',[x for x in base if x!='--dpdk-haswell']+['--gnb-tx-zero-cache'],False)]
 for mode in ['off','rx-skip','tx-zero']:
  samples.append(('mode_'+mode,base+['--gnb-tx-zero-cache','--siso-copy-mode',mode],False))
 for label,options,want in samples:
  got,_=parse_guard(name,prefix+options);assert got==want,(name,label,got,want)
  tests.append({'file':name,'case':label,'pass':True,'accepted':got})
got,_=parse_guard('radio_session.py',['ue','review',*base,'--gnb-tx-zero-cache'])
assert not got;tests.append({'file':'radio_session.py','case':'UE_role_rejected','pass':True})

# Exercise the actual command-building statements without remote call/print.
_,a=parse_guard('platform_control.py',['start','review',*base,'--gnb-tx-zero-cache'])
s=captured['platform_control.py'];start=s.index('   driver=a.ue_driver');end=s.index("   print(role,'supervisor launch'",start)
command_slice=textwrap.dedent(s[start:end]);forwards={}
for role in ['gnb','ue']:
 ns={'a':a,'role':role,'r':'/owned/'+role};exec(command_slice,ns)
 forwards[role]=ns['command'];assert ('--gnb-tx-zero-cache' in ns['command'])==(role=='gnb')

# Dry-run entrypoint alone never invokes run_controlled_case.
dryruns=[]
for extra in [[],['--gnb-tx-zero-cache'],['--gnb-reuse-rx-mbuf'],['--gnb-tx-zero-cache','--gnb-reuse-rx-mbuf']]:
 q=subprocess.run([sys.executable,str(ROOT/'run_link_trial.py'),'review','--dry-run',*extra],capture_output=True,text=True,timeout=5)
 want=not(len(extra)==2)
 assert (q.returncode==0)==want,(extra,q.stderr)
 args=json.loads(q.stdout)['arguments'] if want else None
 if want:assert ('--gnb-tx-zero-cache' in args)==('--gnb-tx-zero-cache' in extra)
 dryruns.append({'extra':extra,'exit':q.returncode,'accepted':want})

# Demonstrate whether inherited experimental env can bypass explicit OFF.
tree=ast.parse(captured['radio_session.py']);nodes=[]
env_started=False
for node in tree.body:
 if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='env' for t in node.targets):env_started=True
 if env_started:
  text=ast.get_source_segment(captured['radio_session.py'],node) or ''
  if 'env=os.environ.copy()' in text or ('DPDKRF_GNB_TX_ZERO_CACHE' in text or 'DPDKRF_GNB_REUSE_RX_MBUF' in text):nodes.append(node)
  if text.startswith("if a.role=='ue': env['DPDKRF_RX_SHIFT']"):break
env_probe={}
for label,flags,initial in [('omitted',{}, {'DPDKRF_GNB_TX_ZERO_CACHE':'1'}),('zero_with_inherited_reuse',{'gnb_tx_zero_cache':True},{'DPDKRF_GNB_REUSE_RX_MBUF':'1'})]:
 ns={'a':types.SimpleNamespace(role='gnb',gnb_tx_zero_cache=False,gnb_reuse_rx_mbuf=False),'os':types.SimpleNamespace(environ=initial)}
 for k,v in flags.items():setattr(ns['a'],k,v)
 exec(compile(ast.Module(body=nodes,type_ignores=[]),'env-only','exec'),ns)
 env_probe[label]=ns['env']
assert env_probe['omitted']=={}
assert env_probe['zero_with_inherited_reuse']=={'DPDKRF_GNB_TX_ZERO_CACHE':'1'}

spec=importlib.util.spec_from_file_location('root_zero_gate',ROOT/'verify_gnb_tx_zero_cache.py');gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)
good='''DPDKRF_GNB_TX_ZERO_CACHE enabled private=64 objects=40960 initial=DIRTY; active/CTRL invalidate
DPDKRF_GNB_TX_ZERO_CACHE_FIRST_DATA eligible=1 pool_same=1 private=64 data_off=128 buf_len=9874 evidence=first_DATA_only
DPDKRF_GNB_TX_ZERO_CACHE_FIRST_CACHED_UNUSED bank=1 skipped_bytes=8192 payload_all_zero=1 evidence=first_cache_hit_only
'''
gate_cases=[]
for bank in range(1,8):
 assert gate.verify(good.replace('bank=1','bank='+str(bank)))['verified'];gate_cases.append('bank'+str(bank))
bad=[good+good,good+'DPDKRF_GNB_TX_ZERO_CACHE fallback=sticky_original_writes',good.replace('eligible=1','eligible=0'),good.replace('bank=1','bank=0'),good.replace('bank=1','bank=8'),good.replace('private=64','private=0'),good.replace('skipped_bytes=8192','skipped_bytes=8191'),good.replace('payload_all_zero=1','payload_all_zero=0'),good.replace('buf_len=9874','buf_len=8000'),good.replace('eligible=1','eligible=1 eligible=1')]
for i,text in enumerate(bad):assert not gate.verify(text)['verified'];gate_cases.append('negative'+str(i))
for name in files:assert sha(ROOT/name)==hashlib.sha256(captured[name].encode()).hexdigest() or (ROOT/name).read_text(encoding='utf-8')==captured[name],'File changed during review'
report={'scope':'Local extracted parser/guards/command statements, run_link_trial --dry-run and pure verify(text); no remote invocation,RF or launcher edits.',
 'source_sha256':{n:sha(ROOT/n) for n in files},'parser_guard_tests':tests,'role_forwarding':forwards,'dryruns':dryruns,'gate_cases':gate_cases,
 'inherited_environment_probe':env_probe,
 'finding':'Resolved by root during review: both experiment environment keys are removed before CLI overrides. Local extracted actual env statements now prove omittedflags clearinheritedON and explicitzeroON removesinheritedreuseON. No remaining blocking finding in reviewed scope.',
 'other_review':'CLI both-flags rejected,gnb-reference/installed/non-Haswell/non-both/UErole rejected; zero flag forwarded only to gNB; gate occurs before PDU_SESSION_READY; startup strings match the current tested header; full captured fallback scan includes256-character chunk overlap.'}
(OUT/'root-launcher-review.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'parser_tests':len(tests),'dryruns':len(dryruns),'gate_cases':len(gate_cases),'inherited_environment_probe':env_probe},indent=2))
