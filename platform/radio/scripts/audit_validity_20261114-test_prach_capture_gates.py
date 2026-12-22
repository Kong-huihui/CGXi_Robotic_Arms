"""Independent local fixtures; never SSH, run radio, or edit launch helpers."""
from pathlib import Path,PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch
import ast,copy,hashlib,json,os,subprocess,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import prach_capture as p
results=[]
def check(name,fn,wanted=True):
    try:fn();accepted=True
    except (AssertionError,ValueError,KeyError,FileNotFoundError):accepted=False
    results.append(dict(test=name,expected_accept=wanted,actual_accept=accepted,passed=accepted==wanted))
args=SimpleNamespace(driver='rebuilt',dpdk_haswell=True,iq_diagnostics=False,ue_reference=False,gnb_reference=False,reference_current_io=False,reference_reliable_v2=False,ue_pipeline_variant=None,role='ue',ue_control_reliable=True,ue_software_fo=True,ue_sync_iq_gain2=True,rx_shift=1,rx_after_sync_shift=None,rx_headroom=False,siso_copy_mode='both',ue_driver=None)
check('CLI_valid_UE',lambda:p.validate_cli(args));check('CLI_valid_platform',lambda:p.validate_cli(args,True))
for key,value in [('driver','installed'),('dpdk_haswell',False),('iq_diagnostics',True),('ue_reference',True),('gnb_reference',True),('reference_current_io',True),('reference_reliable_v2',True),('ue_pipeline_variant','test'),('ue_control_reliable',False),('ue_software_fo',False),('ue_sync_iq_gain2',False),('rx_shift',2),('rx_after_sync_shift',1),('rx_headroom',True),('ue_driver','installed'),('siso_copy_mode','rx')]:
    x=copy.copy(args);setattr(x,key,value);check('CLI_reject_'+key,lambda x=x:p.validate_cli(x,True),False)
gnb=copy.copy(args);gnb.role='gnb';gnb.ue_software_fo=False;gnb.ue_sync_iq_gain2=False
check('CLI_gNB_does_not_require_UE_local_flags',lambda:p.validate_cli(gnb))

FILES={};LINKS={};STATS={};CREATED=[]
class VP(PurePosixPath):
    def resolve(self):return VP(LINKS.get(str(self),str(self)))
    def is_symlink(self):return str(self) in LINKS
    def is_file(self):return str(self) in FILES
    def read_bytes(self):
        if str(self) in FILES:return FILES[str(self)]
        if str(self).startswith(('/fixture','/proc')):raise FileNotFoundError(str(self))
        return Path(str(self)).read_bytes()
    def read_text(self,*a,**k):return self.read_bytes().decode()
    def stat(self):return STATS[str(self)]
    def mkdir(self,mode=0o777,parents=False,exist_ok=False):CREATED.append((str(self),mode,parents,exist_ok))
vr=VP('/fixture');work=vr/'private/case';proc=VP('/proc/17')
exe=vr/'ran/build-dpdkrf/nr-uesoftmodem';adapter=vr/'ran/build-dpdkrf/liboai_dpdkrfdevif.so';lower=vr/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so';reg=vr/'configs/prach-capture-registry.json'
def reset():
    FILES.clear();LINKS.clear();STATS.clear();CREATED.clear()
    for i,path in enumerate([exe,adapter,lower]):
        FILES[str(path)]=('fixture-'+str(i)).encode();STATS[str(path)]=SimpleNamespace(st_dev=2049,st_ino=100+i)
    hashes={str(x):hashlib.sha256(FILES[str(x)]).hexdigest() for x in [exe,adapter,lower]}
    item=dict(schema=1,root=str(vr),role='ue',mode='bounded-adapter-capture-v1',files=hashes,candidate_adapter_sha256=hashes[str(adapter)])
    FILES[str(reg)]=json.dumps(item).encode()
    env={'DPDKRF_UE_TX_CAPTURE_DIR':str(work/'prach-tx-capture')}
    binding=dict(case='case',role='ue',registry_sha256=hashlib.sha256(FILES[str(reg)]).hexdigest(),helper_sha256=hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest(),files=hashes,environment=env)
    m=dict(role='ue',command=['taskset','-c','6-11',str(exe),'--fixture'],env=env,files=hashes,prach_capture=binding)
    LINKS[str(proc/'exe')]=str(exe);LINKS[str(proc/'cwd')]=str(work)
    FILES[str(proc/'cmdline')]=b'\0'.join(x.encode() for x in m['command'][3:])+b'\0'
    FILES[str(proc/'environ')]=b'DPDKRF_UE_TX_CAPTURE_DIR='+env['DPDKRF_UE_TX_CAPTURE_DIR'].encode()+b'\0'
    FILES[str(proc/'maps')]='\n'.join('1000-2000 r-xp 00000000 08:01 '+str(100+i)+' '+str(x) for i,x in enumerate([exe,adapter,lower])).encode()
    FILES[str(proc/'stat')]=('17 (fixture) '+' '.join(['S']+['0']*18+['100'])).encode()
    return m
with patch.object(p,'Path',VP),patch.object(p,'ROOTS',{'ue':vr,'gnb':VP('/fixture-gnb')}),patch.object(p.os,'makedev',lambda a,b:(a<<8)|b,create=True):
    m=reset();check('runtime_valid',lambda:p.verify_runtime(vr,work,m,17))
    variants=[
      ('different_cwd',lambda m:LINKS.__setitem__(str(proc/'cwd'),'/elsewhere')),
      ('different_exe',lambda m:LINKS.__setitem__(str(proc/'exe'),'/elsewhere/main')),
      ('different_argv',lambda m:FILES.__setitem__(str(proc/'cmdline'),FILES[str(proc/'cmdline')]+b'extra\0')),
      ('missing_actual_env',lambda m:FILES.__setitem__(str(proc/'environ'),b'')),
      ('extra_capture_env',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'DPDKRF_GNB_RX_CAPTURE=1\0')),
      ('LD_PRELOAD',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'LD_PRELOAD=/other/lib.so\0')),
      ('LD_AUDIT',lambda m:FILES.__setitem__(str(proc/'environ'),FILES[str(proc/'environ')]+b'LD_AUDIT=/other/audit.so\0')),
      ('wrong_case_binding',lambda m:m['prach_capture'].__setitem__('case','other')),
      ('wrong_helper_sha',lambda m:m['prach_capture'].__setitem__('helper_sha256','0'*64)),
      ('modified_adapter',lambda m:FILES.__setitem__(str(adapter),b'changed')),
      ('missing_adapter_mapping',lambda m:FILES.__setitem__(str(proc/'maps'),FILES[str(proc/'maps')].replace(str(adapter).encode(),b'/other.so'))),
      ('forged_adapter_inode',lambda m:FILES.__setitem__(str(proc/'maps'),FILES[str(proc/'maps')].replace(b' 101 ',b' 999 '))),
      ('forged_device',lambda m:FILES.__setitem__(str(proc/'maps'),FILES[str(proc/'maps')].replace(b'08:01',b'09:02'))),
      ('deleted_adapter',lambda m:FILES.__setitem__(str(proc/'maps'),FILES[str(proc/'maps')].replace(str(adapter).encode(),str(adapter).encode()+b' (deleted)'))),
      ('symlink_registry',lambda m:LINKS.__setitem__(str(reg),'/elsewhere/registry')),
      ('symlink_adapter',lambda m:LINKS.__setitem__(str(adapter),'/elsewhere/adapter')),
      ('extra_same_soname_foreign_adapter',lambda m:FILES.__setitem__(str(proc/'maps'),FILES[str(proc/'maps')]+b'\n5000-6000 r-xp 00000000 08:01 999 /other/liboai_dpdkrfdevif.so')),
    ]
    for name,edit in variants:
        m=reset();edit(m);check('runtime_reject_'+name,lambda m=m:p.verify_runtime(vr,work,m,17),False)

    def nic_reset():
        m=reset();item=json.loads(FILES[str(reg)])
        item['nic_capture']=True;item['candidate_lower_sha256']=item['files'][str(lower)]
        FILES[str(reg)]=json.dumps(item).encode()
        m['prach_capture']['registry_sha256']=hashlib.sha256(FILES[str(reg)]).hexdigest()
        m['prach_capture']['nic_capture']=True
        m['env']['DPDKRF_UE_NIC_CAPTURE_DIR']=str(work/'prach-nic-capture')
        FILES[str(proc/'environ')]=b'\0'.join((k+'='+v).encode() for k,v in m['env'].items())+b'\0'
        return m
    m=nic_reset();check('NIC_runtime_valid',lambda:p.verify_runtime(vr,work,m,17))
    def env_remove_consistent(m):
        m['env'].pop('DPDKRF_UE_NIC_CAPTURE_DIR')
        FILES[str(proc/'environ')]=b'\0'.join((k+'='+v).encode() for k,v in m['env'].items())+b'\0'
    def env_wrong_consistent(m):
        m['env']['DPDKRF_UE_NIC_CAPTURE_DIR']='/fixture/private/other/prach-nic-capture'
        FILES[str(proc/'environ')]=b'\0'.join((k+'='+v).encode() for k,v in m['env'].items())+b'\0'
    def reg_change(m,key,value):
        item=json.loads(FILES[str(reg)]);item[key]=value;FILES[str(reg)]=json.dumps(item).encode()
        m['prach_capture']['registry_sha256']=hashlib.sha256(FILES[str(reg)]).hexdigest()
    for name,edit in [
        ('binding_flag_false',lambda m:m['prach_capture'].__setitem__('nic_capture',False)),
        ('binding_flag_missing',lambda m:m['prach_capture'].pop('nic_capture')),
        ('consistent_missing_NIC_env',env_remove_consistent),
        ('consistent_wrong_case_NIC_dir',env_wrong_consistent),
        ('registry_lower_mismatch',lambda m:reg_change(m,'candidate_lower_sha256','0'*64)),
        ('registry_NIC_nonbool',lambda m:reg_change(m,'nic_capture',1)),
        ('actual_NIC_missing',lambda m:FILES.__setitem__(str(proc/'environ'),b'DPDKRF_UE_TX_CAPTURE_DIR='+str(work/'prach-tx-capture').encode()+b'\0')),
    ]:
        m=nic_reset();edit(m);check('NIC_reject_'+name,lambda m=m:p.verify_runtime(vr,work,m,17),False)
    m=nic_reset();env={};active=p.activate(vr,work,args,env)
    check('NIC_activate_exact_private_outputs',lambda:(_ for _ in ()).throw(AssertionError()) if
          env!=m['env'] or active['nic_capture'] is not True or CREATED!=[
              (str(work/'prach-tx-capture'),0o700,False,False),
              (str(work/'prach-nic-capture'),0o700,False,False)] else None)
    for key in p.KEYS:
        m=nic_reset();check('activate_reject_inherited_'+key,lambda key=key:p.activate(vr,work,args,{key:'inherited'}),False)
    m=reset();env={};active=p.activate(vr,work,args,env)
    check('legacy_capture_no_NIC_directory',lambda:(_ for _ in ()).throw(AssertionError()) if
          active['nic_capture'] is not False or 'DPDKRF_UE_NIC_CAPTURE_DIR' in env or
          CREATED!=[(str(work/'prach-tx-capture'),0o700,False,False)] else None)

# Execute the actual environment-clear statement from radio_session, no other code.
tree=ast.parse((ROOT/'radio_session.py').read_text(encoding='utf-8'))
clear=[x for x in tree.body if isinstance(x,ast.For) and isinstance(x.iter,ast.Name) and x.iter.id=='capture_keys']
assert len(clear)==1
env={k:'inherited-untrusted' for k in p.KEYS};env['KEEP']='1'
exec(compile(ast.Module(body=clear,type_ignores=[]),'<clear>','exec'),{'env':env,'capture_keys':p.KEYS})
check('OFF_all_inherited_capture_env_cleared',lambda:(_ for _ in ()).throw(AssertionError()) if env!={'KEEP':'1'} else None)

base=[sys.executable,str(ROOT/'run_link_trial.py'),'fixture','--dry-run','--software-fo','--fixed-rx-shift','1']
def dry(extra):
    r=subprocess.run(base+extra,capture_output=True,text=True,cwd=ROOT)
    if r.returncode:raise AssertionError(r.stderr[-300:])
    return json.loads(r.stdout)['arguments']
old=dry([]);new=dry(['--ue-sync-iq-gain2','--prach-capture'])
check('OFF_legacy_no_capture_flag',lambda:(_ for _ in ()).throw(AssertionError()) if '--prach-capture' in old else None)
check('ON_wrapper_forwards_once',lambda:(_ for _ in ()).throw(AssertionError()) if new.count('--prach-capture')!=1 else None)
for name,extra in [('missing_private_gain',['--prach-capture']),('iq_diag_conflict',['--ue-sync-iq-gain2','--prach-capture','--iq-diagnostics']),('recovery_conflict',['--ue-sync-iq-gain2','--prach-capture','--recovery-cycles','1'])]:check('wrapper_reject_'+name,lambda extra=extra:dry(extra),False)

output={'helper_sha256':hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest(),'tests':results,'passed':sum(x['passed'] for x in results),'total':len(results),'failures':[x for x in results if not x['passed']]}
(Path(__file__).parent/'prach-capture-gate-tests.json').write_text(json.dumps(output,indent=2)+'\n');print(json.dumps({k:output[k] for k in ['helper_sha256','passed','total','failures']},indent=2))
