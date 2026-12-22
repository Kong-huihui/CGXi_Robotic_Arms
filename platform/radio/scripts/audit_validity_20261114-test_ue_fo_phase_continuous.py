"""Independent pure-file/live-process fixtures; no SSH or RF."""
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch
import ast, copy, hashlib, importlib.util, json, subprocess, sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ue_fo_phase_continuous as f
spec=importlib.util.spec_from_file_location('prach_candidate',ROOT/'audit_validity_20261114/fo_phase_gate_candidate/ue_prach_linear_amp.py')
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
f.prach=p
tests=[]
def check(name,fn,accept=True):
    try:
        result=fn()
        actual=result.get('state_verified',True) if isinstance(result,dict) else result is not False
    except (ValueError,KeyError,AssertionError,FileNotFoundError):actual=False
    tests.append(dict(test=name,expected_accept=accept,actual_accept=actual,passed=accept==actual))

args=SimpleNamespace(ue_fo_phase_continuous=True,ue_prach_linear_amp=128,role='ue',driver='rebuilt',ue_driver=None,
 dpdk_haswell=True,ue_software_fo=True,cont_fo_comp=1,ue_control_reliable=True,ue_sync_iq_gain2=True,
 rx_shift=1,rx_after_sync_shift=None,rx_headroom=False,ue_reference=False,gnb_reference=False,
 reference_current_io=False,reference_reliable_v2=False,ue_pipeline_variant=None,iq_diagnostics=False,prach_capture=False)
check('CLI_valid',lambda:f.validate_cli(args))
for key,value in [('ue_fo_phase_continuous',False),('ue_fo_phase_continuous',1),('role','gnb'),('driver','installed'),
 ('dpdk_haswell',False),('ue_software_fo',False),('cont_fo_comp',0),('cont_fo_comp',2),('ue_control_reliable',False),
 ('ue_sync_iq_gain2',False),('ue_prach_linear_amp',None),('ue_prach_linear_amp',256),('rx_shift',2),
 ('rx_after_sync_shift',1),('rx_headroom',True),('ue_reference',True),('reference_current_io',True),
 ('reference_reliable_v2',True),('ue_pipeline_variant','p5'),('iq_diagnostics',True),('prach_capture',True)]:
    a=copy.copy(args);setattr(a,key,value)
    check('CLI_reject_'+key+'_'+str(value),lambda a=a:f.validate_cli(a),False)
a=copy.copy(args);a.driver='installed';a.ue_driver='rebuilt'
check('CLI_platform_explicit_UE_driver',lambda:f.validate_cli(a,True))

GOOD='[PHY] '+f.INIT+'\n'
for name,text in [('LF',GOOD),('CRLF',GOOD.replace('\n','\r\n')),('ANSI','\x1b[32m'+GOOD+'\x1b[0m'),
 ('unrelated_CR','unrelated\rprogress\n'+GOOD)]:
    check('log_accept_'+name,lambda text=text:f.verify_log(text))
for name,text in [('empty',''),('no_newline',GOOD.rstrip()),('duplicate',GOOD+GOOD),
 ('wrongmode',GOOD.replace('mode=1','mode=0')),('wrongchunk',GOOD.replace('128','256')),
 ('wrongLUT',GOOD.replace('512','1024')),('notimmutable',GOOD.replace('immutable_base=1','immutable_base=0')),
 ('timestampchanged',GOOD.replace('timestamp_api_unchanged=1','timestamp_api_unchanged=0')),
 ('truncated',GOOD[:-10]),('extra',GOOD.rstrip()+' extra=1\n'),
 ('unknownmarker',GOOD+'FO_PHASE_CONTINUOUS_OTHER x=1\n'),
 ('secondpartial',GOOD+'FO_PHASE_CONTINUOUS_INIT mode=1'),
 ('twoperline',GOOD.rstrip()+' '+f.INIT+'\n')]:
    check('log_reject_'+name,lambda text=text:f.verify_log(text),False)

built=json.loads((ROOT/'audit_resync_20261114/timing/fo_continuous/built-manifest.json').read_text())
check('seal_main_matches_build',lambda:f.EXPECTED_FILES['ran/build-dpdkrf/nr-uesoftmodem']==built['candidate_main_sha256'])
check('seal_TU_matches_build',lambda:f.EXPECTED_FILES['ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c']==built['source_candidate_sha256'])
check('seal_header_matches_build',lambda:f.EXPECTED_FILES['ran/common/utils/oai_fo_phase_continuous.h']==built['assets']['oai_fo_phase_continuous.h'])
check('seal_PRACH_helper',lambda:hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest()==f.PRACH_HELPER_SHA256)
old=(ROOT/'ue_prach_linear_amp.py').read_bytes();new=Path(p.__file__).read_bytes()
check('old_active_helper_unchanged',lambda:hashlib.sha256(old).hexdigest()=='0cad608a4e1942540a0eb1f798dca45493094e122a7dabfd24a334cfe0162e13')
check('PRACH_candidate_only_main_constant',lambda:old.replace(b'465b03211cd612307e9a77dcd2ba30d5cadf1b5c662ba47b2d21ca8b79b7d32a',b'f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38')==new)

FILES={};LINKS={};STATS={}
class VP(PurePosixPath):
    def resolve(self):return VP(LINKS.get(str(self),str(self)))
    def is_symlink(self):return str(self) in LINKS
    def is_file(self):return str(self) in FILES
    def read_bytes(self):
        if str(self) in FILES:return FILES[str(self)]
        if str(self).startswith(('/fixture','/proc')):raise FileNotFoundError(str(self))
        return Path(str(self)).read_bytes()
    def read_text(self,*a,**k):return self.read_bytes().decode(errors=k.get('errors','strict')).replace('\r\n','\n').replace('\r','\n')
    def stat(self):return STATS[str(self)]
vr=VP('/fixture');work=vr/'private/case';proc=VP('/proc/17');exe=vr/'ran/build-dpdkrf/nr-uesoftmodem'
freg=vr/'configs/ue-fo-phase-continuous-registry.json';preg=vr/'configs/ue-prach-linear-amp-registry.json'
fake={key:hashlib.sha256(key.encode()).hexdigest() for key in f.EXPECTED_FILES}
pfake={key:fake[key] for key in p.EXPECTED_FILES}
PLOG='PRACH_LINEAR_AMP_INIT enabled=1 q15_coefficient=128 requested_dbm_unchanged=1 calibrated_rf_dbm=0\nPRACH_LINEAR_AMP_CALL record=1 frame=1 slot=19 preamble=3 requested_dbm=-34 q15_coefficient=128\n'
LOG=GOOD+PLOG
def reset():
    FILES.clear();LINKS.clear();STATS.clear()
    for key in fake:FILES[str(vr/key)]=key.encode()
    for reg,mode,seals in [(freg,f.MODE,fake),(preg,p.MODE,pfake)]:
        FILES[str(reg)]=json.dumps(dict(schema=1,mode=mode,files={str(vr/k):v for k,v in seals.items()})).encode()
    env={f.ENV:'1',p.ENV:'128','DPDKRF_RX_SHIFT':'1','DPDKRF_UE_SYNC_IQ_GAIN':'2','DPDKRF_UE_CTRL_RELIABLE':'1'}
    command=['taskset','-c','6,8',str(exe),'--cont-fo-comp','1','--ue-fo-compensation']
    m=dict(role='ue',env=env,command=command,experiment_options=dict(ue_fo_phase_continuous=True,
        ue_prach_linear_amp=128,ue_software_fo=True,ue_sync_iq_gain2=True),files={str(exe):fake['ran/build-dpdkrf/nr-uesoftmodem']})
    for key,module in [('ue_prach_linear_amp',p),('ue_fo_phase_continuous',f)]:
        m[key]=module.launch_binding(vr,work,m)
        m[key].update(pid=17,start_ticks=100,log_identity=[2049,111])
    FILES[str(work/'radio.pid')]=b'17\n'
    FILES[str(work/'radio.log')]=LOG.replace('\n','\r\n').encode()
    FILES[str(proc/'stat')]=('17 (nr-uesoftmodem) '+' '.join(['S']+['0']*18+['100'])).encode()
    FILES[str(proc/'cmdline')]=b'\0'.join(x.encode() for x in command[3:])+b'\0'
    FILES[str(proc/'environ')]=b'\0'.join((k+'='+v).encode() for k,v in env.items())+b'\0'
    LINKS[str(proc/'exe')]=str(exe);LINKS[str(proc/'cwd')]=str(work)
    for name in (work/'radio.log',proc/'fd/1',proc/'fd/2'):STATS[str(name)]=SimpleNamespace(st_dev=2049,st_ino=111)
    return m

with patch.object(f,'Path',VP),patch.object(p,'Path',VP),patch.object(f,'ROOT',vr),patch.object(p,'ROOT',vr),\
     patch.object(f,'EXPECTED_FILES',fake),patch.object(p,'EXPECTED_FILES',pfake):
    m=reset();check('live_valid_full_identity_CRLF',lambda:f.verify_live(vr,work,m,LOG))
    m=reset();FILES[str(work/'radio.log')]+=b'new log\n'
    check('live_valid_appended_log',lambda:f.verify_live(vr,work,m,LOG))
    for name,edit in [
      ('main_bytes',lambda m:FILES.__setitem__(str(exe),b'changed')),
      ('TU_bytes',lambda m:FILES.__setitem__(str(vr/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c'),b'changed')),
      ('header_bytes',lambda m:FILES.__setitem__(str(vr/'ran/common/utils/oai_fo_phase_continuous.h'),b'changed')),
      ('registry_symlink',lambda m:LINKS.__setitem__(str(freg),'/elsewhere')),
      ('registry_mode',lambda m:FILES.__setitem__(str(freg),FILES[str(freg)].replace(f.MODE.encode(),b'bad'))),
      ('registry_extra',lambda m:FILES.__setitem__(str(freg),json.dumps(dict(schema=1,mode=f.MODE,files={})).encode())),
      ('option_off',lambda m:m['experiment_options'].__setitem__('ue_fo_phase_continuous',False)),
      ('env_OFF',lambda m:m['env'].__setitem__(f.ENV,'0')),
      ('actual_env_OFF',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')].replace(b'OAI_FO_PHASE_CONTINUOUS=1',b'OAI_FO_PHASE_CONTINUOUS=0'))),
      ('binding_case',lambda m:m['ue_fo_phase_continuous'].__setitem__('case','old')),
      ('binding_helper',lambda m:m['ue_fo_phase_continuous'].__setitem__('helper_sha256','0'*64)),
      ('binding_dependency',lambda m:m['ue_fo_phase_continuous'].__setitem__('prach_helper_sha256','0'*64)),
      ('binding_PID',lambda m:m['ue_fo_phase_continuous'].__setitem__('pid',18)),
      ('binding_start',lambda m:m['ue_fo_phase_continuous'].__setitem__('start_ticks',99)),
      ('binding_log',lambda m:m['ue_fo_phase_continuous'].__setitem__('log_identity',[2049,110])),
      ('actual_PID',lambda m:FILES.__setitem__(str(work/'radio.pid'),b'18')),
      ('actual_start',lambda m:FILES.__setitem__(str(proc/'stat'),FILES[str(proc/'stat')][:-3]+b'101')),
      ('actual_argv',lambda m:FILES.__setitem__(str(proc/'cmdline'),b'wrong\0')),
      ('actual_cwd',lambda m:LINKS.__setitem__(str(proc/'cwd'),'/fixture/private/old')),
      ('actual_exe',lambda m:LINKS.__setitem__(str(proc/'exe'),str(exe)+' (deleted)')),
      ('actual_stderr',lambda m:STATS.__setitem__(str(proc/'fd/2'),SimpleNamespace(st_dev=2049,st_ino=112))),
      ('actual_log',lambda m:STATS.__setitem__(str(work/'radio.log'),SimpleNamespace(st_dev=2049,st_ino=112))),
      ('actual_preload',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'LD_PRELOAD=bad\0')),
      ('actual_capture',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'DPDKRF_UE_NIC_CAPTURE_DIR=/tmp/x\0')),
    ]:
        m=reset();edit(m);check('live_reject_'+name,lambda m=m:f.verify_live(vr,work,m,LOG),False)
    m=reset();check('live_reject_marker_excerpt',lambda:f.verify_live(vr,work,m,PLOG),False)
    m=reset();FILES[str(work/'radio.log')]=GOOD.encode()
    check('live_reject_missing_PRACH_CALL',lambda:f.verify_live(vr,work,m,GOOD),False)
    m=reset();FILES[str(work/'radio.log')]=PLOG.encode()
    check('live_reject_missing_FO_INIT',lambda:f.verify_live(vr,work,m,PLOG),False)
    m=reset();FILES[str(work/'radio.log')]=(LOG+GOOD).encode()
    check('live_reject_duplicate_FO_INIT',lambda:f.verify_live(vr,work,m,LOG+GOOD),False)

# Execute only the actual environment-clear / explicit-enable AST nodes.
# Never run the radio launcher or a remote control operation.
tree=ast.parse((ROOT/'radio_session.py').read_text())
clear=[s for s in tree.body if isinstance(s,ast.Expr) and isinstance(s.value,ast.Call) and
       isinstance(s.value.func,ast.Attribute) and s.value.func.attr=='pop' and
       s.value.args and isinstance(s.value.args[0],ast.Constant) and s.value.args[0].value==f.ENV]
enable=[s for s in tree.body if isinstance(s,ast.If) and ast.unparse(s.test)=='a.ue_fo_phase_continuous' and
        len(s.body)==1 and isinstance(s.body[0],ast.Assign) and f.ENV in ast.unparse(s.body[0])]
check('launcher_one_clear_and_explicit_enable',lambda:len(clear)==1 and len(enable)==1)
for on in (False,True):
    env={f.ENV:'1','KEEP':'yes'}
    exec(compile(ast.Module(body=clear+enable,type_ignores=[]),'<isolated-FO-env>','exec'),
         {'env':env,'a':SimpleNamespace(ue_fo_phase_continuous=on)})
    check('launcher_env_'+str(on),lambda env=env,on=on:env==({'KEEP':'yes',f.ENV:'1'} if on else {'KEEP':'yes'}))
base=[sys.executable,str(ROOT/'run_link_trial.py'),'fo_fixture','--dry-run','--software-fo','--fixed-rx-shift','1']
def dry(extra):
    run=subprocess.run(base+extra,capture_output=True,text=True,cwd=ROOT)
    if run.returncode:raise ValueError('dry-run rejected')
    return json.loads(run.stdout)['arguments']
default=dry([])
check('wrapper_OFF_has_no_new_option',lambda:'--ue-fo-phase-continuous' not in default)
ready=['--ue-sync-iq-gain2','--prach-linear-amp','128']
on=dry(ready+['--fo-phase-continuous'])
check('wrapper_ON_forwards_once',lambda:on.count('--ue-fo-phase-continuous')==1)
check('wrapper_ON_other_arguments_unchanged',lambda:[x for x in on if x!='--ue-fo-phase-continuous']==dry(ready))
for name,extra in [('missing_PRACH',['--ue-sync-iq-gain2','--fo-phase-continuous']),
 ('missing_sync',['--prach-linear-amp','128','--fo-phase-continuous']),
 ('capture',ready+['--fo-phase-continuous','--prach-capture']),
 ('IQdiag',ready+['--fo-phase-continuous','--iq-diagnostics']),
 ('reference',ready+['--fo-phase-continuous','--reference-reliable-v2'])]:
    check('wrapper_reject_'+name,lambda extra=extra:dry(extra),False)
run=subprocess.run([sys.executable,str(ROOT/'run_communication_profile.py'),'fo_profile_fixture','--dry-run',
  '--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous'],cwd=ROOT,capture_output=True,text=True)
check('profile_dry_chain_forwards_once',lambda:run.returncode==0 and json.loads(run.stdout)['arguments'].count('--ue-fo-phase-continuous')==1)
platform=(ROOT/'platform_control.py').read_text()
check('platform_forward_is_UE_only',lambda:"if role=='ue' and a.ue_fo_phase_continuous:" in platform)
radio=(ROOT/'radio_session.py').read_text()
check('radio_binds_actual_process',lambda:"manifest['ue_fo_phase_continuous'].update(process_binding(proc.pid,out))" in radio)
verify=(ROOT/'verify_ue_control.py').read_text()
check('measurement_calls_live_FO_gate',lambda:'fo_phase=verify_fo_phase_live(root,work,manifest,text)' in verify and
      "assert 'OAI_FO_PHASE_CONTINUOUS' not in manifest['env']" in verify)

out=dict(passed=all(t['passed'] for t in tests),count=len(tests),tests=tests,
 helper_sha256=hashlib.sha256(Path(f.__file__).read_bytes()).hexdigest(),
 candidate_PRACH_helper_sha256=hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest(),RF=False,SSH=False)
Path(__file__).with_name('ue-fo-phase-continuous-gate-tests.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({'passed':out['passed'],'count':len(tests),'failures':[t for t in tests if not t['passed']],
                  'helper_sha256':out['helper_sha256']},indent=2))
assert out['passed']
