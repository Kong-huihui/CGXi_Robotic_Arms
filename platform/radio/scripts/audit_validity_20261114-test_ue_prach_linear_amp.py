"""Independent local PRACH gate fixtures; no SSH, RF or shared-source edits."""
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch
import ast
import copy
import hashlib
import json
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ue_prach_linear_amp as p

tests=[]
def check(name,fn,accept=True):
    try:
        result=fn()
        actual=result.get('state_verified',True) if isinstance(result,dict) else result is not False
    except (ValueError,AssertionError,KeyError,FileNotFoundError):actual=False
    tests.append(dict(test=name,expected_accept=accept,actual_accept=actual,passed=actual==accept))

args=SimpleNamespace(ue_prach_linear_amp=32,role='ue',driver='rebuilt',ue_driver=None,dpdk_haswell=True,
    ue_software_fo=True,cont_fo_comp=1,ue_control_reliable=True,ue_sync_iq_gain2=True,rx_shift=1,
    rx_after_sync_shift=None,rx_headroom=False,ue_reference=False,gnb_reference=False,
    reference_current_io=False,reference_reliable_v2=False,ue_pipeline_variant=None,iq_diagnostics=False,prach_capture=False)
for amp in (32,64,128):
    arg=copy.copy(args);arg.ue_prach_linear_amp=amp
    check('CLI_accept_'+str(amp),lambda arg=arg:p.validate_cli(arg))
for key,value in [('ue_prach_linear_amp',None),('ue_prach_linear_amp',0),('ue_prach_linear_amp',-32),
    ('ue_prach_linear_amp',True),('ue_prach_linear_amp','64'),('role','gnb'),('driver','installed'),
    ('dpdk_haswell',False),('ue_software_fo',False),('cont_fo_comp',0),('ue_control_reliable',False),
    ('ue_sync_iq_gain2',False),('rx_shift',2),('rx_after_sync_shift',1),('rx_headroom',True),
    ('ue_reference',True),('gnb_reference',True),('reference_current_io',True),('reference_reliable_v2',True),
    ('ue_pipeline_variant','p5'),('iq_diagnostics',True),('prach_capture',True)]:
    arg=copy.copy(args);setattr(arg,key,value)
    check('CLI_reject_'+key+'_'+str(value),lambda arg=arg:p.validate_cli(arg),False)
arg=copy.copy(args);arg.driver='installed';arg.ue_driver='rebuilt'
check('CLI_platform_uses_explicit_UE_driver',lambda:p.validate_cli(arg,True))
argbad=copy.copy(args);argbad.ue_driver='installed'
check('CLI_platform_rejects_wrong_UE_driver',lambda:p.validate_cli(argbad,True),False)

def log(amp=32,n=1):
    return 'ordinary log\n[PHY] PRACH_LINEAR_AMP_INIT enabled=1 q15_coefficient='+str(amp)+' requested_dbm_unchanged=1 calibrated_rf_dbm=0\n'+''.join(
      f'[PHY] PRACH_LINEAR_AMP_CALL record={i} frame=7 slot=19 preamble=32 requested_dbm=-34 q15_coefficient={amp}\n' for i in range(1,n+1))
GOOD=log()
for amp in (32,64,128):check('log_accept_'+str(amp),lambda amp=amp:p.verify_log(log(amp),amp))
check('log_accept_16_calls',lambda:p.verify_log(log(n=16),32))
check('log_accept_ANSI',lambda:p.verify_log('\x1b[32m'+GOOD+'\x1b[0m',32))
for name,text in [
    ('empty',''),('init_only',GOOD.split('[PHY] PRACH_LINEAR_AMP_CALL')[0]),
    ('call_only',GOOD.splitlines()[-1]),('duplicate_init',GOOD+GOOD.splitlines()[1]+'\n'),
    ('duplicate_call',GOOD+GOOD.splitlines()[-1]+'\n'),('missing_first_call',GOOD.replace('record=1','record=2')),
    ('wrong_coefficient',GOOD.replace('q15_coefficient=32','q15_coefficient=64')),
    ('calibrated_claim',GOOD.replace('calibrated_rf_dbm=0','calibrated_rf_dbm=1')),
    ('request_metadata_changed',GOOD.replace('requested_dbm_unchanged=1','requested_dbm_unchanged=0')),
    ('truncated_init',GOOD.replace(' calibrated_rf_dbm=0','')),
    ('truncated_call',GOOD[:-20]),('extra_call_field',GOOD.rstrip()+' extra=1\n'),
    ('unknown_marker',GOOD+'PRACH_LINEAR_AMP_OTHER value=1\n'),
    ('bad_frame',GOOD.replace('frame=7','frame=1024')),('bad_slot',GOOD.replace('slot=19','slot=20')),
    ('bad_preamble',GOOD.replace('preamble=32','preamble=64')),('out_of_int16',GOOD.replace('requested_dbm=-34','requested_dbm=-32769')),
    ('17_calls',log(n=17)),('duplicate_marker_same_line',GOOD.rstrip()+' PRACH_LINEAR_AMP_INIT enabled=1\n')]:
    check('log_reject_'+name,lambda text=text:p.verify_log(text,32),False)

# Check the six sealed constants against the independent isolated build receipt.
built=json.loads((ROOT/'audit_resync_20261114/timing/prach_linear_amp/built-manifest.json').read_text())
sealed=p.EXPECTED_FILES
check('seal_main_matches_build',lambda:sealed['ran/build-dpdkrf/nr-uesoftmodem']==built['candidate_main_sha256'])
check('seal_prach_source_matches_build',lambda:sealed['ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c']==built['source_candidate_sha256'])
check('seal_new_header_matches_build',lambda:sealed['ran/common/utils/oai_prach_linear_amp.h']==built['candidate_header_sha256'])
for name in ('ran/executables/nr-ue.c','ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c','ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h'):
    check('seal_preserved_'+Path(name).name,lambda name=name:sealed[name]==built['protected'][(p.ROOT/name).as_posix()]['sha256'])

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
reg=vr/'configs/ue-prach-linear-amp-registry.json'
fake={key:hashlib.sha256(key.encode()).hexdigest() for key in sealed}
def reset():
    FILES.clear();LINKS.clear();STATS.clear()
    for key in sealed:FILES[str(vr/key)]=key.encode()
    item=dict(schema=1,mode=p.MODE,files={str(vr/k):v for k,v in fake.items()})
    FILES[str(reg)]=json.dumps(item).encode()
    env={p.ENV:'32','DPDKRF_RX_SHIFT':'1','DPDKRF_UE_SYNC_IQ_GAIN':'2','DPDKRF_UE_CTRL_RELIABLE':'1'}
    command=['taskset','-c','6,8',str(exe),'--cont-fo-comp','1','--ue-fo-compensation']
    m=dict(role='ue',env=env,command=command,experiment_options=dict(ue_prach_linear_amp=32,
        ue_software_fo=True,ue_sync_iq_gain2=True),files={str(exe):fake['ran/build-dpdkrf/nr-uesoftmodem']})
    m['ue_prach_linear_amp']=p.launch_binding(vr,work,m)
    m['ue_prach_linear_amp'].update(pid=17,start_ticks=100,log_identity=[2049,111])
    FILES[str(work/'radio.pid')]=b'17\n'
    FILES[str(work/'radio.log')]=GOOD.replace('\n','\r\n').encode()
    FILES[str(proc/'stat')]=('17 (nr-uesoftmodem) '+' '.join(['S']+['0']*18+['100'])).encode()
    FILES[str(proc/'cmdline')]=b'\0'.join(x.encode() for x in command[3:])+b'\0'
    FILES[str(proc/'environ')]=b'\0'.join((k+'='+v).encode() for k,v in env.items())+b'\0'
    LINKS[str(proc/'exe')]=str(exe);LINKS[str(proc/'cwd')]=str(work)
    for name in (work/'radio.log',proc/'fd/1',proc/'fd/2'):STATS[str(name)]=SimpleNamespace(st_dev=2049,st_ino=111)
    return m

with patch.object(p,'Path',VP),patch.object(p,'ROOT',vr),patch.object(p,'EXPECTED_FILES',fake):
    m=reset();check('live_valid_CRLF_normalized',lambda:p.verify_live(vr,work,m,GOOD))
    m=reset();FILES[str(work/'radio.log')]+=b'more recent lines\n'
    check('live_valid_log_append',lambda:p.verify_live(vr,work,m,GOOD))
    for name,edit in [
        ('main_bytes',lambda m:FILES.__setitem__(str(exe),b'modified')),
        ('registry_mode',lambda m:FILES.__setitem__(str(reg),FILES[str(reg)].replace(p.MODE.encode(),b'wrong'))),
        ('source_bytes',lambda m:FILES.__setitem__(str(vr/'ran/executables/nr-ue.c'),b'changed')),
        ('registry_symlink',lambda m:LINKS.__setitem__(str(reg),'/elsewhere')),
        ('source_symlink',lambda m:LINKS.__setitem__(str(exe),'/elsewhere')),
        ('case_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('case','oldcase')),
        ('helper_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('helper_sha256','0'*64)),
        ('registry_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('registry_sha256','0'*64)),
        ('pid_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('pid',18)),
        ('start_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('start_ticks',99)),
        ('log_binding',lambda m:m['ue_prach_linear_amp'].__setitem__('log_identity',[2049,112])),
        ('fd_detached',lambda m:STATS.__setitem__(str(proc/'fd/2'),SimpleNamespace(st_dev=2049,st_ino=112))),
        ('cwd',lambda m:LINKS.__setitem__(str(proc/'cwd'),'/wrong')),
        ('exe',lambda m:LINKS.__setitem__(str(proc/'exe'),'/wrong/main')),
        ('actual_amp_env',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')].replace(b'AMP=32',b'AMP=64'))),
        ('actual_capture_env',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'DPDKRF_UE_NIC_CAPTURE_DIR=/tmp\0')),
        ('actual_loader_override',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'LD_PRELOAD=/tmp/other.so\0')),
        ('actual_argv',lambda m:FILES.__setitem__(str(proc/'cmdline'),FILES[str(proc/'cmdline')]+b'--other\0')),
        ('manifest_env',lambda m:m['env'].__setitem__(p.ENV,'64')),
        ('manifest_aftershift',lambda m:m['env'].__setitem__('DPDKRF_RX_AFTER_TUNE_SHIFT','0')),
        ('manifest_reference',lambda m:m.__setitem__('reference_reliable_v2',True)),
        ('binding_environment',lambda m:m['ue_prach_linear_amp']['environment'].__setitem__(p.ENV,'64')),
        ('current_log_no_operation',lambda m:FILES.__setitem__(str(work/'radio.log'),b'new session has no PRACH\n')),
    ]:
        m=reset();edit(m);check('live_reject_'+name,lambda m=m:p.verify_live(vr,work,m,GOOD),False)
    m=reset();check('live_reject_selected_marker_excerpt',lambda:p.verify_live(vr,work,m,'\n'.join(GOOD.splitlines()[1:])+'\n'),False)
    m=reset();check('live_reject_old_complete_log',lambda:p.verify_live(vr,work,m,GOOD.replace('frame=7','frame=8')),False)
    m=reset();item=json.loads(FILES[str(reg)]);item['files']['/fixture/extra']='0'*64;FILES[str(reg)]=json.dumps(item).encode()
    check('registry_extra_file_rejected',lambda:p.registry(vr),False)
    m=reset();item=json.loads(FILES[str(reg)]);item['files'].pop(str(exe));FILES[str(reg)]=json.dumps(item).encode()
    check('registry_missing_file_rejected',lambda:p.registry(vr),False)

# Execute only the real default-clear AST statement, never the launcher itself.
tree=ast.parse((ROOT/'radio_session.py').read_text())
clear=[s for s in tree.body if isinstance(s,ast.Expr) and isinstance(s.value,ast.Call) and
       isinstance(s.value.func,ast.Attribute) and s.value.func.attr=='pop' and
       s.value.args and isinstance(s.value.args[0],ast.Constant) and s.value.args[0].value==p.ENV]
check('launcher_has_one_default_env_clear',lambda:len(clear)==1)
env={p.ENV:'128','KEEP':'yes'}
exec(compile(ast.Module(body=clear,type_ignores=[]),'<isolated-clear>','exec'),{'env':env})
check('launcher_default_env_cleared',lambda:env=={'KEEP':'yes'})
base=[sys.executable,str(ROOT/'run_link_trial.py'),'fixture','--dry-run','--software-fo','--fixed-rx-shift','1']
def dry(extra):
    r=subprocess.run(base+extra,capture_output=True,text=True,cwd=ROOT)
    if r.returncode:raise ValueError('dryrun rejected')
    return json.loads(r.stdout)['arguments']
old=dry([]);new=dry(['--ue-sync-iq-gain2','--prach-linear-amp','32'])
check('wrapper_default_no_PRACH_option',lambda:'--ue-prach-linear-amp' not in old)
check('wrapper_explicit_forwards_once',lambda:new.count('--ue-prach-linear-amp')==1 and new[new.index('--ue-prach-linear-amp')+1]=='32')
for name,extra in [('missing_sync',['--prach-linear-amp','32']),('capture_conflict',['--ue-sync-iq-gain2','--prach-linear-amp','32','--prach-capture']),('iq_diag_conflict',['--ue-sync-iq-gain2','--prach-linear-amp','32','--iq-diagnostics']),('bad_value',['--ue-sync-iq-gain2','--prach-linear-amp','2048'])]:
    check('wrapper_reject_'+name,lambda extra=extra:dry(extra),False)

out={'helper_sha256':hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest(),'tests':tests,
     'passed':sum(t['passed'] for t in tests),'total':len(tests),'failures':[t for t in tests if not t['passed']],
     'scope':'Local synthetic parser/process/filesystem fixtures and real dry-run CLI only; no SSH or RF'}
(Path(__file__).parent/'ue-prach-linear-amp-gate-tests.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:out[k] for k in ('helper_sha256','passed','total','failures')},indent=2))
assert out['passed']==out['total']
