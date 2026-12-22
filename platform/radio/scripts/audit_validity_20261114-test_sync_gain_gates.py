"""Independent offline negatives against actual launch/gate functions.
No SSH, radios, process launches except dry-run Python argument renderers.
Virtual /proc is used only for identity tests; registry hashes use real SHA256.
"""
from pathlib import Path,PurePosixPath
import ast,contextlib,copy,hashlib,io,json,os,re,subprocess,sys,tempfile
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import ue_sync_iq_gain as g
import ue_software_fo as fo
import verify_ue_control as hw
import recovery_probe as recovery
HERE=Path(__file__).resolve().parent
RESULTS=[]
GOOD='DPDKRF_UE_SYNC_IQ_GAIN gain=2 samples=2457600 clipped_components=0 components=4915200 input_rx_shift=1 effective_shift=2 peak_input=100 peak_output=200 antenna=0 gscn=0\n'
def check(name,fn,expected=True):
 try: observed=fn();ok=observed.get('state_verified',True) if isinstance(observed,dict) else observed is not False
 except (AssertionError,ValueError,KeyError,FileNotFoundError):ok=False
 RESULTS.append({'test':name,'expected_accept':expected,'actual_accept':ok,'passed':ok==expected})

for name,text,expected in [
 ('valid_full_record',GOOD,True),('ANSI_log_prefix','\x1b[32m[PHY] '+GOOD+'\x1b[0m',True),
 ('no_operation','Got synch: only\n',False),('clip_positive',GOOD.replace('clipped_components=0','clipped_components=1'),False),
 ('gain_wrong',GOOD.replace('gain=2','gain=4'),False),('samples_wrong',GOOD.replace('samples=2457600','samples=1228800'),False),
 ('malformed_after_valid',GOOD+GOOD.replace('clipped_components=0','clipped_components=oops'),False),
 ('truncated_prefix',GOOD.split(' components=')[0],False),
 ('wrong_input_shift',GOOD.replace('input_rx_shift=1','input_rx_shift=2'),False),
 ('wrong_effective_shift',GOOD.replace('effective_shift=2','effective_shift=3'),False),
 ('wrong_antenna',GOOD.replace('antenna=0','antenna=1'),False),('wrong_gscn',GOOD.replace('gscn=0','gscn=1'),False),
 ('wrong_components',GOOD.replace('components=4915200','components=2457600'),False),
 ('wrong_peak_doubling',GOOD.replace('peak_output=200','peak_output=201'),False),
 ('zero_input',GOOD.replace('peak_input=100 peak_output=200','peak_input=0 peak_output=0'),False),
 ('input_outside_headroom',GOOD.replace('peak_input=100 peak_output=200','peak_input=16385 peak_output=32770'),False),
 ('negative_min_exact',GOOD.replace('peak_input=100 peak_output=200','peak_input=16384 peak_output=32768'),True),
 ('negative_unsigned_field',GOOD.replace('clipped_components=0','clipped_components=-1'),False),
 ('duplicate_marker_same_line',GOOD.strip()+' '+GOOD,False),
 ]:check('log_'+name,lambda text=text:g.verify_log(text),expected)

args=SimpleNamespace(ue_software_fo=True,role='ue',ue_control_reliable=True,dpdk_haswell=True,driver='rebuilt',ue_driver=None,cont_fo_comp=1,rx_shift=1,rx_headroom=False,rx_after_sync_shift=None,rxgain=30,txgain=0,ue_reference=False,gnb_reference=False,reference_current_io=False,reference_reliable_v2=False,ue_pipeline_variant=None)
def combined_cli(a,platform=False):fo.validate_cli(a,platform);g.validate_cli(a,platform);return True
check('cli_valid_radio',lambda:combined_cli(args));check('cli_valid_platform',lambda:combined_cli(args,True))
for key,value in [('role','gnb'),('ue_software_fo',False),('ue_control_reliable',False),('dpdk_haswell',False),('driver','installed'),('cont_fo_comp',0),('rx_shift',2),('rx_after_sync_shift',1),('rx_headroom',True),('rxgain',29),('txgain',1),('ue_reference',True),('gnb_reference',True),('reference_current_io',True),('reference_reliable_v2',True),('ue_pipeline_variant','other')]:
 a=copy.copy(args);setattr(a,key,value);check('cli_reject_'+key,lambda a=a:combined_cli(a),False)

# Exercise unchanged software-FO/hardware gate on real complete long170 log.
old=(ROOT/'private_snapshots/recent/long170/ue/radio.log').read_text(errors='replace')
check('legacy_software_FO_fixed1_real_log',lambda:fo.verify_nominal_log(old,hw.verify,nominal_hz=3349380000))
check('legacy_log_not_gain2_proof',lambda:g.verify_log(old),False)

# Exact production registry/live logic, with a synthetic read-only filesystem.
FILES={};LINKS={};STATS={}
class VP(PurePosixPath):
 def resolve(self):return VP(LINKS.get(str(self),str(self)))
 def is_symlink(self):return str(self) in LINKS
 def is_file(self):return str(self) in FILES
 def read_bytes(self):
  if str(self) in FILES:return FILES[str(self)]
  if str(self).startswith(('/fixture','/proc')):raise FileNotFoundError(str(self))
  return Path(str(self)).read_bytes()
 def read_text(self,*a,**k):return self.read_bytes().decode(k.get('encoding','utf-8'),errors=k.get('errors','strict'))
 def stat(self):return STATS[str(self)]
vr=VP('/fixture');work=vr/'private/case';exe=vr/'ran/build-dpdkrf/nr-uesoftmodem';reg=vr/'configs/ue-sync-iq-gain2-registry.json';proc=VP('/proc/17')
def reset_fixture():
 FILES.clear();LINKS.clear();STATS.clear()
 FILES[str(exe)]=b'non-executed fixture main';FILES[str(vr/'ran/executables/nr-ue.c')]=(ROOT/'audit_resync_20261114/timing/candidate/executables/nr-ue.c').read_bytes();FILES[str(vr/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c')]=b'fixture initial sync source'
 hashes={p:hashlib.sha256(x).hexdigest() for p,x in FILES.items()}
 item={'schema':1,'mode':g.MODE,'gain':2,'resync_source_sha256':'90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461','files':hashes}
 FILES[str(reg)]=json.dumps(item).encode()
 m={'role':'ue','env':{g.ENV:'2','DPDKRF_RX_SHIFT':'1'},'experiment_options':{'ue_software_fo':True},'files':{str(exe):hashes[str(exe)]},'command':['taskset','-c','6-11',str(exe),'--fixture-only']}
 m['ue_sync_iq_gain']=g.launch_binding(vr,work,m);m['ue_sync_iq_gain'].update(pid=17,start_ticks=100,log_identity=[4,9])
 FILES[str(work/'radio.pid')]=b'17';FILES[str(proc/'stat')]=('17 (fixture) '+' '.join(['S']+['0']*18+['100'])).encode()
 FILES[str(proc/'environ')]=b'DPDKRF_UE_SYNC_IQ_GAIN=2\0DPDKRF_RX_SHIFT=1\0';FILES[str(proc/'cmdline')]=b'\0'.join(x.encode() for x in m['command'][3:])+b'\0'
 LINKS[str(proc/'exe')]=str(exe);LINKS[str(proc/'cwd')]=str(work)
 info=SimpleNamespace(st_dev=4,st_ino=9,st_mode=0o100600,st_size=len(GOOD));STATS[str(work/'radio.log')]=info
 STATS[str(proc/'fd/1')]=info;STATS[str(proc/'fd/2')]=info
 return m
def mutate_json(path,fn):
 d=json.loads(FILES[str(path)]);fn(d);FILES[str(path)]=json.dumps(d).encode()
with patch.object(g,'Path',VP),patch.object(g,'ROOT',vr):
 m=reset_fixture();check('live_valid_identity',lambda:g.verify_live(vr,work,m,GOOD))
 edits=[
  ('reused_PID',lambda m:FILES.__setitem__(str(proc/'stat'),FILES[str(proc/'stat')][:-3]+b'101')),
  ('wrong_PID_file',lambda m:FILES.__setitem__(str(work/'radio.pid'),b'18')),
  ('wrong_exe',lambda m:LINKS.__setitem__(str(proc/'exe'),'/other/exe')),
  ('wrong_cwd',lambda m:LINKS.__setitem__(str(proc/'cwd'),'/other/case')),
  ('wrong_argv',lambda m:FILES.__setitem__(str(proc/'cmdline'),FILES[str(proc/'cmdline')]+b'extra\0')),
  ('wrong_actual_gain',lambda m:FILES.__setitem__(str(proc/'environ'),b'DPDKRF_UE_SYNC_IQ_GAIN=1\0DPDKRF_RX_SHIFT=1\0')),
  ('missing_actual_gain',lambda m:FILES.__setitem__(str(proc/'environ'),b'DPDKRF_RX_SHIFT=1\0')),
  ('wrong_actual_RXshift',lambda m:FILES.__setitem__(str(proc/'environ'),b'DPDKRF_UE_SYNC_IQ_GAIN=2\0DPDKRF_RX_SHIFT=2\0')),
  ('replaced_log_inode',lambda m:STATS.__setitem__(str(work/'radio.log'),SimpleNamespace(st_dev=4,st_ino=10))),
  ('redirected_stderr',lambda m:STATS.__setitem__(str(proc/'fd/2'),SimpleNamespace(st_dev=4,st_ino=10))),
  ('changed_main_bytes',lambda m:FILES.__setitem__(str(exe),b'changed main')),
  ('wrong_case',lambda m:m['ue_sync_iq_gain'].__setitem__('case','another')),
  ('changed_helper_hash',lambda m:m['ue_sync_iq_gain'].__setitem__('helper_sha256','0'*64)),
  ('old_resync_source',lambda m:FILES.__setitem__(str(vr/'ran/executables/nr-ue.c'),b'old source')),
  ('wrong_registry_mode',lambda m:mutate_json(reg,lambda d:d.__setitem__('mode','other'))),
  ('wrong_registry_resync',lambda m:mutate_json(reg,lambda d:d.__setitem__('resync_source_sha256','0'*64))),
  ('registry_symlink',lambda m:LINKS.__setitem__(str(reg),'/elsewhere')),
 ]
 for name,edit in edits:
  m=reset_fixture();edit(m);check('live_reject_'+name,lambda m=m:g.verify_live(vr,work,m,GOOD),False)

# Execute the actual recovery epoch body against private local temporary logs.
with tempfile.TemporaryDirectory(prefix='sync-gate-fixture-') as tmp:
 r=Path(tmp);w=r/'private/case';w.mkdir(parents=True);(r/'scripts').mkdir();h=r/'scripts/ue_sync_iq_gain.py';h.write_bytes((ROOT/'ue_sync_iq_gain.py').read_bytes())
 (w/'manifest.json').write_text(json.dumps({'experiment_options':{'ue_sync_iq_gain2':True},'ue_sync_iq_gain':{'helper_sha256':hashlib.sha256(h.read_bytes()).hexdigest()}}))
 log=w/'radio.log'
 def epoch(suffix,wrong_inode=False,oversized_offset=False):
  old=GOOD.encode();log.write_bytes(old+suffix.encode());st=log.stat();v={'root':str(r),'case':'case','offset':len(old)+(9999 if oversized_offset else 0),'log_identity':[st.st_dev,st.st_ino+int(wrong_inode)]}
  capture=io.StringIO()
  with contextlib.redirect_stdout(capture):exec(recovery.SYNC_GAIN_EPOCH,{'v':v,'json':json})
  return json.loads(capture.getvalue())
 check('recovery_old_good_only_rejected',lambda:epoch(''),False)
 check('recovery_fresh_good_accepted',lambda:epoch(GOOD))
 check('recovery_fresh_clip_rejected',lambda:epoch(GOOD.replace('clipped_components=0','clipped_components=1')),False)
 check('recovery_wrong_inode_rejected',lambda:epoch(GOOD,wrong_inode=True),False)
 check('recovery_truncated_log_rejected',lambda:epoch(GOOD,oversized_offset=True),False)

# Real CLI dry runs, with inherited env deliberately hostile: no SSH is used.
def dry(script,args):
 p=subprocess.run([sys.executable,str(ROOT/script),*args,'--dry-run'],cwd=ROOT,capture_output=True,text=True,env=dict(os.environ,DPDKRF_UE_SYNC_IQ_GAIN='2'),timeout=10)
 if p.returncode:raise AssertionError(p.stderr)
 return json.loads(p.stdout.strip().splitlines()[-1])['arguments']
base=dry('run_link_trial.py',['fixture','--software-fo','--fixed-rx-shift','1'])
new=dry('run_link_trial.py',['fixture','--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2'])
check('trial_only_flag_changes',lambda:[x for x in new if x!='--ue-sync-iq-gain2']==base)
pbase=dry('run_communication_profile.py',['fixture','--seconds','60'])
pnew=dry('run_communication_profile.py',['fixture','--seconds','60','--ue-sync-iq-gain2'])
check('profile_only_flag_changes',lambda:[x for x in pnew if x!='--ue-sync-iq-gain2']==pbase)
check('old_profile_has_no_gainflag',lambda:'--ue-sync-iq-gain2' not in pbase)

# Run actual platform parsing/validation and actual role-specific command assembly.
text=(ROOT/'platform_control.py').read_text();start=text.index('p=argparse.ArgumentParser');end=text.index("if a.action!='status'")
chunk=text[start:end];loopstart=text.index('  for role,r in ROOTS.items():\n   driver=');loopend=text.index("   print(role,'supervisor launch'",loopstart)
loop=text[loopstart:loopend];loop='\n'.join(line[2:] for line in loop.splitlines())+'\n commands[role]=command\n'
import argparse
from rf_channel_plan import NAME,NAMES
def commands(enabled):
 argv=['platform_control.py','start','fixture','--seconds','120',*pbase[pbase.index('--radio-options')+1:]]
 if enabled:argv.append('--ue-sync-iq-gain2')
 ns={'argparse':argparse,'re':re,'NAME':NAME,'NAMES':NAMES,'ROOTS':recovery.ROOTS,'commands':{}}
 with patch.object(sys,'argv',argv):exec(chunk,ns)
 exec(loop,ns);return ns['commands']
try:
 a=commands(False);b=commands(True)
 check('platform_gNB_unchanged',lambda:a['gnb']==b['gnb'])
 check('platform_UE_only_flag',lambda:b['ue'].replace(' --ue-sync-iq-gain2','')==a['ue'])
except Exception as e:RESULTS.append({'test':'platform_fixture_execution','passed':False,'error':type(e).__name__+':'+str(e)})

# Actual radio_session AST env branches: verify explicit flag rather than inherited env.
tree=ast.parse((ROOT/'radio_session.py').read_text());nodes=[]
for node in tree.body:
 segment=ast.get_source_segment((ROOT/'radio_session.py').read_text(),node) or ''
 if segment.startswith("env.pop('DPDKRF_UE_SYNC_IQ_GAIN'") or segment.startswith("if a.ue_sync_iq_gain2: env['DPDKRF_UE_SYNC_IQ_GAIN']"):
  nodes.append(node)
assert len(nodes)==2
code=compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'<actual-env-branches>','exec')
for enabled in (False,True):
 ns={'a':SimpleNamespace(ue_sync_iq_gain2=enabled),'env':{g.ENV:'2'}};exec(code,ns)
 check('env_explicit_'+str(enabled),lambda ns=ns,enabled=enabled:ns['env'].get(g.ENV)==('2' if enabled else None))

files=['ue_sync_iq_gain.py','radio_session.py','platform_control.py','run_link_trial.py','run_communication_profile.py','verify_ue_control.py','recovery_probe.py']
proof={'passed':all(r['passed'] for r in RESULTS),'test_count':len(RESULTS),'results':RESULTS,'tested_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files},'no_remote_operations':True,'limitations':['Virtual process identity tests do not substitute for real /proc checks after deployment.','No RF test, PBCH decode or throughput is claimed.','Recovery epoch uses real temporary-file fstat/byte offsets and the unmodified helper body.']}
(HERE/'sync-gain-gate-test-results.json').write_text(json.dumps(proof,indent=2)+'\n')
print(json.dumps({'passed':proof['passed'],'test_count':len(RESULTS),'failed':[r for r in RESULTS if not r['passed']]}))
raise SystemExit(0 if proof['passed'] else 1)
