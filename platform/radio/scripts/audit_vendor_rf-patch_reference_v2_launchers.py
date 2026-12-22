"""Idempotent pure transforms; preview only. Never overwrites root working scripts.

Run after concurrent launcher changes finish. Exact anchors fail closed. Parent
reviews the generated diffs, then deploys the complete files plus sealed guard.
"""
from pathlib import Path
import argparse,ast,difflib,hashlib,json
MARK='# REFERENCE_RELIABLE_V2_REGISTERED'

def once(s,old,new):
 assert s.count(old)==1,('Expected unique reference-v2 patch anchor',old)
 return s.replace(old,new,1)

def common(s,radio):
 if MARK in s:return s
 s=MARK+'\n'+s
 anchor="p.add_argument('--ue-reference',action='store_true')"
 s=once(s,anchor,anchor+"\np.add_argument('--reference-reliable-v2',action='store_true',help='Registered reference UE v2 adapter with current verified hardware control')")
 anchor='\nif a.ue_control_reliable:\n'
 block="\nif a.reference_reliable_v2:\n from reference_reliable_v2 import validate_cli\n validate_cli(a,platform="+str(not radio)+")\n"
 s=once(s,anchor,block+anchor)
 old="assert a.role=='ue' and a.driver=='rebuilt' and not a.ue_reference and not a.cont_fo_comp" if radio else "assert (a.ue_driver or a.driver)=='rebuilt' and not a.ue_reference and not a.cont_fo_comp"
 s=once(s,old,old.replace('not a.ue_reference','(not a.ue_reference or a.reference_reliable_v2)'))
 old="if a.ue_worker_profile: assert a.role=='ue' and a.ue_control_reliable and a.ue_wide_cpus and not a.pcore_workers and not a.ue_reference" if radio else "if a.ue_worker_profile: assert a.ue_control_reliable and a.ue_wide_cpus and not a.pcore_workers and not a.ue_reference"
 s=once(s,old,old.replace('not a.ue_reference','(not a.ue_reference or a.reference_reliable_v2)'))
 if not radio:
  old='if a.ue_aligned_tx_layout: assert a.ue_control_reliable and not a.ue_reference'
  s=once(s,old,old.replace('not a.ue_reference','(not a.ue_reference or a.reference_reliable_v2)'))
 return s

def platform(s):
 if MARK in s:return s
 s=common(s,False)
 anchor="   if role=='ue' and a.ue_reference: command=command.replace(' > ',' --ue-reference > ',1)"
 s=once(s,anchor,anchor+"\n   if role=='ue' and a.reference_reliable_v2: command=command.replace(' > ',' --reference-reliable-v2 > ',1)")
 anchor='    if a.ue_control_reliable:\n'
 block='''    if a.reference_reliable_v2:
     v2=json.loads(call('ue',f'sudo -n python3 {ROOTS["ue"]}/scripts/reference_reliable_v2.py {a.name}',20))
     if not v2['verified']:
      assert v2['status']=='awaiting_launcher_mapping',v2
      time.sleep(1)
      continue
     print('REFERENCE_UE_V2_MAPS_AND_WORKERS_VERIFIED',flush=True)
'''
 return once(s,anchor,block+anchor)

def radio(s):
 if MARK in s:return s
 s=common(s,True)
 anchor='env=os.environ.copy()'
 block='''reference_v2=None
if a.reference_reliable_v2:
 from reference_reliable_v2 import verify_package,verify_live
 reference_v2=verify_package(root,full_hash=True)
 loader_dir=Path(reference_v2['loader'])
 adapter=loader_dir/'liboai_dpdkrfdevif.so'
 assert not (build/'libdpdkrf.so').exists() and not list(build.glob('librte_*.so*')), 'Reference directory shadows registered transport'
'''
 s=once(s,anchor,block+'\n'+anchor)
 anchor="if a.role=='gnb':\n env['DPDKRF_RX_BURST_LIMIT']"
 s=once(s,anchor,"if reference_v2: env['LD_LIBRARY_PATH']=str(loader_dir)+':'+env['LD_LIBRARY_PATH']\n"+anchor)
 anchor="cache=Path(pipeline_variant['saved_cache_path']) if pipeline_variant else build/'CMakeCache.txt'"
 block="""if reference_v2:
 manifest['reference_reliable_v2']={k:v for k,v in reference_v2.items() if k!='dpdk_dependencies'}
 manifest['reference_reliable_v2'].update(case=a.name,runtime_verified=False)
 manifest['experiment_options']['reference_reliable_v2']=True
 manifest['radio_loader']={'mode':'reference-reliable-v2','directory':str(loader_dir),'adapter':str(adapter),
  'adapter_sha256':reference_v2['adapter_sha256'],'reference_library_directory':str(build),
  'driver_directory':str(driverdir),'registration_sha256':reference_v2['registration_sha256']}
"""
 s=once(s,anchor,block+anchor)
 anchor='  recorded=False\n'
 block="""  if reference_v2:
   manifest['reference_reliable_v2'].update(pid=proc.pid,
    start_ticks=int((Path('/proc')/str(proc.pid)/'stat').read_text().rsplit(')',1)[1].split()[19]))
   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\\n')
"""
 s=once(s,anchor,block+anchor)
 anchor="    manifest['mapped_libraries']={f:hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in libraries if Path(f).is_file()}"
 block="""    if reference_v2:
     proof=verify_live(root,work,manifest,require_runtime=False)
     manifest['reference_reliable_v2'].update(runtime_verified=True,runtime_proof=proof)
"""
 return once(s,anchor,block+anchor)

def control(s):
 if MARK in s:return s
 s=MARK+'\n'+s
 anchor="    assert manifest['role']=='ue'"
 block="""
    reference_v2_proof=None
    if manifest.get('reference_reliable_v2'):
        from reference_reliable_v2 import verify_live
        reference_v2_proof=verify_live(root,work,manifest)
    elif any('/reference-ue-bin/' in arg for arg in manifest['command']):
        raise AssertionError('Reliable hardware gate refuses an unregistered reference UE')
"""
 s=once(s,anchor,anchor+block)
 anchor="    result=verify(text,option('--ue-rxgain'),option('--ue-txgain'))"
 return once(s,anchor,anchor+"\n    if reference_v2_proof:result['reference_reliable_v2']=reference_v2_proof")

def tuning(s):
 if MARK in s:return s
 s=MARK+'\n'+s
 anchor="variant_record=session_manifest.get('ue_pipeline_variant')"
 block="""reference_v2_proof=None
if session_manifest.get('reference_reliable_v2') or runtime_exe.is_relative_to(root/'reference-ue-bin'):
    assert a.role=='ue' and a.profile=='uerxnormal','Registered reference v2 supports only the matching RX-normal profile'
    from reference_reliable_v2 import verify_live
    reference_v2_proof=verify_live(root,session,session_manifest)
"""
 s=once(s,anchor,block+anchor)
 anchor="executable_identity={'path':str(runtime_exe)}"
 s=once(s,anchor,anchor+"\nif reference_v2_proof:executable_identity.update(reference_registration_sha256=reference_v2_proof['registration_sha256'])")
 old="if variant_record:assert d.get('executable_identity')==executable_identity, 'Variant executable identity changed after tuning'"
 return once(s,old,old.replace('if variant_record:','if variant_record or reference_v2_proof:'))

def snapshot(s):
 if MARK in s:return s
 s=MARK+'\n'+s
 anchor="    record=manifest.get('ue_pipeline_variant')"
 block="""    if manifest.get('reference_reliable_v2'):
        assert role=='ue','Reference v2 only applies to UE'
        from reference_reliable_v2 import verify_live
        binding=manifest['reference_reliable_v2']
        verify_live(root,root/'private'/binding['case'],manifest)
        return Path(binding['executable']),binding['executable_sha256'],manifest['command'][3:]
"""
 return once(s,anchor,block+anchor)

TRANSFORMS={'platform_control.py':platform,'radio_session.py':radio,'verify_ue_control.py':control,
            'owned_thread_tuning.py':tuning,'owned_thread_snapshot.py':snapshot}

def main():
 p=argparse.ArgumentParser();p.add_argument('--input-root',type=Path,default=Path.cwd());p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 a.output.mkdir(parents=True,exist_ok=True);report={}
 for name,transform in TRANSFORMS.items():
  src=a.input_root/name
  if name=='owned_thread_tuning.py' and not src.exists():src=a.input_root/'audit_timing'/name
  old=src.read_text(encoding='utf-8');new=transform(old);ast.parse(new)
  assert transform(new)==new,'Reference v2 transform is not idempotent'
  (a.output/name).write_text(new,encoding='utf-8')
  (a.output/(name+'.patch')).write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile=str(src),tofile=name)),encoding='utf-8')
  report[name]={'source':str(src),'before_sha256':hashlib.sha256(old.encode()).hexdigest(),'after_sha256':hashlib.sha256(new.encode()).hexdigest()}
 (a.output/'patch-manifest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'status':'preview_only','files':list(report),'output':str(a.output)}))

if __name__=='__main__':main()
