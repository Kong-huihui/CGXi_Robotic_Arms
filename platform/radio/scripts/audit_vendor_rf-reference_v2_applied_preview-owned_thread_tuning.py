# REFERENCE_RELIABLE_V2_REGISTERED
"""Tune only a verified active migration session; restore exact thread settings.

Deploy beside radio_session.py. Does not change IRQs, RCU, governors or RT budget.
Example: sudo python3 owned_thread_tuning.py ue NAME apply --profile pollrr
         sudo python3 owned_thread_tuning.py ue NAME restore --profile pollrr
wide changes existing affinities; it cannot create more Tpool workers.
CPU0 fourth-worker profile was withdrawn after management-session problems.
"""
import argparse,hashlib,json,os,re,time
from pathlib import Path

def verified_ue_pipeline_variant(root,name):
 # Shared verbatim with owned_thread_tuning.py; no build/cache/source mutation.
 assert re.fullmatch('[A-Za-z0-9_-]+',name), 'Invalid variant name'
 operation=root/'variants'/name
 package=operation/'pipeline5'
 assert operation.resolve()==operation and package.resolve()==package, 'Symlinked variant directory'
 manifest_path=package/'variant-manifest.json'
 state_path=operation/'state.json'
 baseline_path=operation/'baseline.json'
 cache=operation/'pipeline5-proof/CMakeCache.txt'
 sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
 v=json.loads(manifest_path.read_text())
 state=json.loads(state_path.read_text())
 baseline=json.loads(baseline_path.read_text())
 assert state.get('phase')=='complete' and state.get('main_build_restored') is True
 assert state.get('baseline_outputs_exact') is True and state.get('variant_ready') is True
 assert v.get('actual_binary_pipeline_slots')==5 and v.get('launch_ready') is True
 assert v.get('requires_explicit_variant_aware_launcher') is True
 assert v.get('main_build_cache_after_restore')==3
 assert v.get('source_snapshot')=='../baseline.json' and v.get('build_proof')=='../pipeline5-proof'
 assert baseline.get('build')==str(root/'ran/build-dpdkrf')
 exe=package/'nr-uesoftmodem'
 assert v.get('executable')==str(exe) and v.get('runtime_ld_library_path_prefix')==str(package)
 assert not exe.is_symlink() and exe.resolve()==exe and sha(exe)==v.get('executable_sha256')
 assert sha(cache)==v.get('saved_cache_sha256'), 'Saved pipeline5 cache changed'
 cache_text=cache.read_text()
 assert re.findall(r'^NRUE_RX_TO_TX_SLOTS:[^=]+=([^\n]+)$',cache_text,re.M)==['5']
 outputs=v.get('runtime_outputs')
 assert isinstance(outputs,dict) and {'nr-uesoftmodem','liboai_dpdkrfdevif.so','liboai_device.so'}<=set(outputs)
 assert {x.name for x in package.iterdir()}==set(outputs)|{'variant-manifest.json'}, 'Unrecorded package file'
 for filename,item in outputs.items():
  assert Path(filename).name==filename and filename not in ('.','..'), 'Unsafe package filename'
  path=package/filename
  if item['kind']=='file':
   assert path.is_file() and not path.is_symlink() and path.resolve()==path
   assert sha(path)==item['sha256'] and path.stat().st_size==item['bytes'], filename
  else:
   assert item['kind']=='symlink' and path.is_symlink(), filename
   target=item['target']
   assert Path(target).name==target and target in outputs, 'Unsafe package alias'
   assert os.readlink(path)==target and path.resolve()==package/target
   assert item['resolved']==str(path.resolve()) and sha(path.resolve())==item['resolved_sha256']
 assert outputs['nr-uesoftmodem']['sha256']==v['executable_sha256']
 assert (package/'liboai_device.so').resolve()==package/'liboai_dpdkrfdevif.so'
 external=v.get('external_runtime_dependencies')
 expected_external={k:x for k,x in baseline['runtime_dependencies'].items() if not x['in_build']}
 assert external==expected_external and external, 'External dependency provenance mismatch'
 driver=root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
 assert str(driver) in external, 'Variant requires the recorded rebuilt UE driver'
 assert any(str(root/'deps-haswell/lib')+'/' in x for x in external), 'No Haswell runtime provenance'
 for filename,item in external.items():
  path=Path(filename)
  assert path.is_absolute() and path.is_file() and sha(path)==item['sha256'], filename
 expected_package_maps=[]
 for filename,item in baseline['runtime_dependencies'].items():
  if item['in_build']:
   target=package/Path(filename).name
   assert target.name in outputs and target.exists()
   expected_package_maps.append(str(target.resolve()))
 return {'name':name,'directory':str(package),'executable':str(exe),
  'actual_binary_pipeline_slots':5,'main_build_restored_slots':3,
  'variant_manifest_path':str(manifest_path),'variant_manifest_sha256':sha(manifest_path),
  'saved_cache_path':str(cache),'saved_cache_sha256':sha(cache),
  'restore_state_path':str(state_path),'restore_state_sha256':sha(state_path),
  'source_snapshot_path':str(baseline_path),'source_snapshot_sha256':sha(baseline_path),
  'source_head':baseline['source']['head'],'expected_package_maps':sorted(set(expected_package_maps)),
  'external_dependencies':external,'package_files':outputs,'executable_sha256':v['executable_sha256'],
  'build_settings':[line for line in cache_text.splitlines() if line.startswith(('NRUE_RX_TO_TX_SLOTS:','AVX512:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:'))]}


p=argparse.ArgumentParser()
p.add_argument('role',choices=['gnb','ue']);p.add_argument('session')
p.add_argument('action',choices=['apply','restore'])
p.add_argument('--profile',required=True,choices=['pollrr','wide','rlc6','pdcp6','uerxnormal','gtp2','timer6','pdcp12'])
a=p.parse_args()
assert os.geteuid()==0
if a.profile=='gtp2':assert a.role=='gnb','gtp2 is only defined for the owned gNB'
if a.profile=='timer6':assert a.role=='gnb','timer6 is only defined for the owned gNB'
if a.profile=='pdcp12':assert a.role=='ue','pdcp12 is only defined for the owned UE'
assert re.fullmatch('[A-Za-z0-9_-]+',a.session)
root=Path('/home/yuzhuo' if a.role=='gnb' else '/home/kong')/'fix_oran/hardware_migration_20261113'
session=root/'private'/a.session
pid=int((session/'radio.pid').read_text());proc=Path('/proc')/str(pid)
exe='nr-softmodem' if a.role=='gnb' else 'nr-uesoftmodem'
assert (proc/'exe').resolve().name==exe
assert (proc/'cwd').resolve()==session.resolve()
runtime_exe=(proc/'exe').resolve()
session_manifest=json.loads((session/'manifest.json').read_text())
reference_v2_proof=None
if session_manifest.get('reference_reliable_v2') or runtime_exe.is_relative_to(root/'reference-ue-bin'):
    assert a.role=='ue' and a.profile=='uerxnormal','Registered reference v2 supports only the matching RX-normal profile'
    from reference_reliable_v2 import verify_live
    reference_v2_proof=verify_live(root,session,session_manifest)
variant_record=session_manifest.get('ue_pipeline_variant')
executable_identity={'path':str(runtime_exe)}
if reference_v2_proof:executable_identity.update(reference_registration_sha256=reference_v2_proof['registration_sha256'])
if variant_record:
    assert a.role=='ue' and variant_record.get('runtime_verified') is True, 'Variant runtime must pass launcher mapping verification first'
    variant=verified_ue_pipeline_variant(root,variant_record['name'])
    assert runtime_exe==Path(variant['executable']), 'Not the registered variant executable'
    for key,value in variant.items():
        assert variant_record.get(key)==value, ('Variant session provenance changed',key)
    assert session_manifest['files'][str(runtime_exe)]==variant['executable_sha256']
    assert str(runtime_exe) in session_manifest['command']
    executable_identity.update(variant_name=variant['name'],executable_sha256=variant['executable_sha256'],
                              variant_manifest_sha256=variant['variant_manifest_sha256'])
else:
    assert not runtime_exe.is_relative_to(root/'variants'), 'Unregistered variant executable'
supervisor=int((session/'supervisor.pid').read_text())
superargs=(Path('/proc')/str(supervisor)/'cmdline').read_bytes().split(b'\0')
assert str(root/'scripts/radio_session.py').encode() in superargs
assert a.session.encode() in superargs
def start_ticks(path):
    return int((path/'stat').read_text().rsplit(')',1)[1].split()[19])
process_start=start_ticks(proc)
save=session/('thread-tuning-'+a.profile+'.json')
def info(task):
    tid=int(task.name)
    return {'tid':tid,'comm':(task/'comm').read_text().strip(),
            'start_ticks':start_ticks(task),'affinity':sorted(os.sched_getaffinity(tid)),
            'scheduler':os.sched_getscheduler(tid),
            'priority':os.sched_getparam(tid).sched_priority}

def gtp_socket(name):
    # Source gtp_itf.cpp names the receiver GTPrx_<socket fd>.
    match=re.fullmatch(r'GTPrx_(\d+)',name);assert match,name
    fd=int(match.group(1));link=os.readlink(proc/'fd'/str(fd))
    inode_match=re.fullmatch(r'socket:\[(\d+)\]',link);assert inode_match,link
    inode=inode_match.group(1)
    found=[]
    for family in ('udp','udp6'):
        for line in (proc/'net'/family).read_text().splitlines()[1:]:
            fields=line.split()
            if len(fields)>12 and fields[9]==inode:
                port=int(fields[1].rsplit(':',1)[1],16)
                assert port==2152,('Expected GTP-U socket',name,port)
                found.append({'fd':fd,'inode':inode,'family':family,
                              'local':fields[1],'remote':fields[2],
                              'local_port':port,'drops':int(fields[12])})
    assert len(found)==1,('No unique owned UDP socket for',name,found)
    return found[0]
def restore(records):
    for t in records:
        task=proc/'task'/str(t['tid'])
        if not task.exists():continue
        assert start_ticks(task)==t['start_ticks']
        assert (task/'comm').read_text().strip()==t['comm']
        os.sched_setaffinity(t['tid'],set(t['affinity']))
        os.sched_setscheduler(t['tid'],t['scheduler'],os.sched_param(t['priority']))
if a.action=='restore':
    d=json.loads(save.read_text());assert d['pid']==pid and d['process_start']==process_start
    if variant_record or reference_v2_proof:assert d.get('executable_identity')==executable_identity, 'Variant executable identity changed after tuning'
    restore(d['before']);d['restored_unix']=time.time()
    save.write_text(json.dumps(d,indent=2)+'\n')
    print('Restored',a.role,a.session,a.profile,len(d['before']))
else:
    assert not save.exists(),'Profile already recorded; restore before another isolated comparison'
    tasks=[info(x) for x in (proc/'task').iterdir()]
    changes=[]
    for t in tasks:
        name=t['comm'];new={}
        if a.profile=='pollrr' and name=='lcore-worker-4':
            assert t['affinity']==[4]
            new={'scheduler':os.SCHED_RR,'priority':80}
        if a.profile=='rlc6' and a.role=='gnb' and name=='RLC queue':
            assert t['scheduler']==os.SCHED_OTHER
            new={'affinity':[6]}
        if a.profile=='pdcp6' and a.role=='gnb' and name=='PDCP data ind':
            assert t['scheduler']==os.SCHED_OTHER
            new={'affinity':[6]}
        if a.profile=='pdcp12' and a.role=='ue' and name=='PDCP data ind':
            assert t['scheduler']==os.SCHED_OTHER and t['affinity']==list(range(6,12))
            new={'affinity':[12]}
        if a.profile=='timer6' and name=='pdcp_timer':
            assert t['scheduler']==os.SCHED_OTHER
            new={'affinity':[6]}
        if a.profile=='gtp2' and name.startswith('GTPrx_'):
            assert t['scheduler']==os.SCHED_RR and t['priority']==50,t
            t['udp_socket']=gtp_socket(name)
            new={'affinity':[2]}
        if a.profile=='uerxnormal' and a.role=='ue' and name=='UEthread_0':
            assert t['affinity']==[3]
            new={'scheduler':os.SCHED_OTHER,'priority':0}
        if a.profile=='wide':
            if a.role=='ue':
                available=[0,1,6,7,8,9,10,11]
                if name.startswith('Tpool') or name in ['DL__actor','UL__actor','SYNC__actor']:
                    new={'affinity':available}
            elif name.startswith('Tpool'):
                # Independent physical cores 1,3,7; keep RU RX8/L1 RX10/TX12 separate.
                new={'affinity':[2,3,6,7,14,15]}
        if new:changes.append((t,new))
    assert changes,'No eligible task found'
    if a.profile in ['pollrr','rlc6','pdcp6','pdcp12','uerxnormal','timer6']: assert len(changes)==1
    d={'pid':pid,'process_start':process_start,'session':a.session,'role':a.role,
       'executable_identity':executable_identity,
       'profile':a.profile,'created_unix':time.time(),'before':[t for t,n in changes],
       'requested':[{'tid':t['tid'],**n} for t,n in changes]}
    with save.open('x') as f:json.dump(d,f,indent=2);f.write('\n')
    try:
        for t,n in changes:
            task=proc/'task'/str(t['tid']);assert start_ticks(task)==t['start_ticks']
            assert (task/'comm').read_text().strip()==t['comm']
            if 'affinity' in n:os.sched_setaffinity(t['tid'],set(n['affinity']))
            if 'scheduler' in n:os.sched_setscheduler(t['tid'],n['scheduler'],os.sched_param(n['priority']))
        d['after']=[info(proc/'task'/str(t['tid'])) for t,n in changes]
        save.write_text(json.dumps(d,indent=2)+'\n')
        print(json.dumps({'role':a.role,'session':a.session,'profile':a.profile,'changed':d['after']},indent=2))
    except BaseException:
        restore(d['before']);raise
