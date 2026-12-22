"""Parent-authorized RF-off deployment. Does not start a radio process."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

p=argparse.ArgumentParser();p.add_argument('role',choices=['gnb','ue']);p.add_argument('package');a=p.parse_args()
os.umask(0o077);os.environ['GIT_OPTIONAL_LOCKS']='0'
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113' if a.role=='gnb' else '/home/kong/fix_oran/hardware_migration_20261113')
ran=root/'ran';build=ran/'build-dpdkrf';target='nr-softmodem' if a.role=='gnb' else 'nr-uesoftmodem'
package=Path(a.package);patch=package/(a.role+'-harq-link.patch')
expected={'gnb':'99df960d8af3b883427eee7ce979cb075854847abd07a9cea75c85bf5a37e7b6','ue':'4016a364f0ed8a11cee982915c901d9199ef955fa8776bc619298cb42a2de6ca'}
def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()
def rf_off():
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            comm=(proc/'comm').read_text().strip()
            if comm in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('RF process active: '+proc.name)
        except (FileNotFoundError,ProcessLookupError):pass
def no_build():
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if (proc/'comm').read_text().strip() in {'ninja','make','cmake','cc1','cc1plus','ld','lto1'}:
                cwd=(proc/'cwd').resolve(strict=True)
                if cwd==ran or ran in cwd.parents:raise RuntimeError('Build active: '+proc.name)
        except (FileNotFoundError,ProcessLookupError):pass
def run(argv,cwd=ran):
    c=subprocess.run(argv,cwd=cwd,capture_output=True,text=True,timeout=60)
    assert c.returncode==0,(argv,c.returncode,c.stderr[-2000:])
    return c.stdout
assert os.geteuid()==0
rf_off();no_build();assert digest(patch)==expected[a.role]
sites=[x for x in json.loads((package/'source-manifest.json').read_text()) if x['role']==a.role]
for x in sites:assert digest(ran/x['file'])==x['before_sha256'],('Source differs',x['file'])
header=ran/'common/utils/nr/nr_harq_link_diag.h';assert not header.exists()
run(['git','apply','--check',str(patch)])
reference=json.loads((root/'private/pairon131/manifest.json').read_text())
assert reference['files'][str(build/target)]==digest(build/target),'Current executable differs from RF-off baseline'
dependencies=reference['mapped_libraries']
assert dependencies and all(digest(path)==sha for path,sha in dependencies.items()),'Runtime dependency differs from baseline'
out=root/'backups'/('harq-link-'+a.role+'-'+time.strftime('%Y%m%dT%H%M%S'))
out.mkdir(parents=True,exist_ok=False);(out/'source').mkdir();(out/'outputs').mkdir()
state={'role':a.role,'backup':str(out),'phase':'preflight','patch_sha256':digest(patch),'before_sources':{x['file']:digest(ran/x['file'])for x in sites},'mapped_dependencies_before':dependencies,'default_enabled':False,'rf_started':False}
protected=['CMakeLists.txt','openair1/PHY/impl_defs_top.h','executables/nr-ue.c','radio/DPDKRF/dpdkrf_oai.c']
state['protected_source_hashes']={name:digest(ran/name) for name in protected}
state['amp_source_lines']=[line for line in (ran/'openair1/PHY/impl_defs_top.h').read_text().splitlines() if 'AMP_SHIFT'in line or '#define AMP 'in line]
def update(phase,**kw):
    state.update(phase=phase,updated_unix=time.time(),**kw);(out/'deployment.json').write_text(json.dumps(state,indent=2)+'\n')
for x in sites:
    dst=out/'source'/x['file'];dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ran/x['file'],dst)
shutil.copy2(build/'CMakeCache.txt',out/'CMakeCache.txt');shutil.copy2(build/'build.ninja',out/'build.ninja')
shutil.copy2(patch,out/patch.name);shutil.copy2(package/'source-manifest.json',out/'source-manifest.json')
outputs={build/target,*[x for x in build.glob('*.so*') if x.is_file()]}
inventory={}
for x in sorted(outputs):
    inventory[x.name]={'sha256':digest(x),'symlink':os.readlink(x) if x.is_symlink() else None}
    if x.is_symlink():
        assert x.resolve().parent==build and x.resolve() in outputs,('External output alias',str(x))
        (out/'outputs'/x.name).symlink_to(x.resolve().name)
    else:shutil.copy2(x,out/'outputs'/x.name)
cache=(build/'CMakeCache.txt').read_text()
state['before_outputs']=inventory
state['build_settings']=[line for line in cache.splitlines() if line.startswith(('NRUE_RX_TO_TX_SLOTS:','CMAKE_BUILD_TYPE:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:'))]
assert 'NRUE_RX_TO_TX_SLOTS:STRING=3' in cache
state['git_head']=run(['git','rev-parse','HEAD']).strip()
state['git_diff_before_sha256']=hashlib.sha256(run(['git','diff','--',*[x['file']for x in sites]]).encode()).hexdigest()
update('backup_complete')
def compile_target(label):
    rf_off();no_build();cpus='6,8' if a.role=='gnb' else '0,6'
    command=['taskset','-c',cpus,'nice','-n','10','cmake','--build',str(build),'--target',target,'-j2']
    begin=time.monotonic();update(label+'_running',last_command=command)
    with (out/(label+'.log')).open('wb') as stream:
        child=subprocess.Popen(command,cwd=ran,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            while child.poll() is None:
                if time.monotonic()-begin>600:raise TimeoutError('Bounded build exceeded 600 seconds')
                rf_off();time.sleep(1)
        except BaseException:
            os.killpg(child.pid,signal.SIGTERM)
            try:child.wait(timeout=8)
            except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
            raise
    state.setdefault('builds',{})[label]={'exit':child.returncode,'elapsed_seconds':time.monotonic()-begin,'command':command}
    update(label+'_finished')
    assert child.returncode==0,('Build failed',str(out/(label+'.log')))
applied=False
try:
    rf_off();run(['git','apply',str(patch)]);applied=True
    for x in sites:assert digest(ran/x['file'])==x['after_sha256'],('Patched source mismatch',x['file'])
    assert digest(header)==digest(package/'nr_harq_link_diag.h')
    update('patch_applied',after_sources={x['file']:digest(ran/x['file'])for x in sites},header_sha256=digest(header))
    compile_target('diagnostic_default_off')
    assert (build/'CMakeCache.txt').read_text()==cache,'Unexpected CMake option changes'
    assert all(digest(ran/name)==sha for name,sha in state['protected_source_hashes'].items()),'Protected AMP/pipeline/driver source changed'
    state['after_outputs']={x.name:{'sha256':digest(x),'symlink':os.readlink(x) if x.is_symlink() else None}for x in sorted(outputs)}
    state['changed_outputs']=[name for name,before in inventory.items() if state['after_outputs'][name]!=before]
    state['mapped_dependencies_after']={name:digest(name)for name in dependencies}
    assert all(state['mapped_dependencies_after'][name]==sha for name,sha in dependencies.items() if Path(name).resolve().parent!=build),'External dependency changed'
    symbols=run(['nm','-a',str(build/target)])
    state['collector_symbols']=sum(line.split()[-1]=='nr_hq_collector' for line in symbols.splitlines() if line.split())
    assert state['collector_symbols']==(2 if a.role=='gnb' else 3),state['collector_symbols']
    state['compiled_capability_lines']=list(set(line for line in run(['ninja','-C',str(build),'-t','commands',target]).splitlines() if 'NR_UE_CAPABILITY_SLOT_RX_TO_TX='in line))
    assert all('NR_UE_CAPABILITY_SLOT_RX_TO_TX=3 'in line for line in state['compiled_capability_lines'])
    state['compiled_capability_lines']=len(state['compiled_capability_lines'])
    rf_off();update('complete_default_off')
except BaseException as exc:
    update('failure',error=repr(exc))
    if applied:
        for x in sites:shutil.copy2(out/'source'/x['file'],ran/x['file'])
        if header.exists():
            assert digest(header)==digest(package/'nr_harq_link_diag.h'),'Refuse to remove unexpectedly changed diagnostic header'
            header.unlink()
        try:compile_target('rollback_original')
        except BaseException as rollback:state['rollback_build_error']=repr(rollback)
        for name,item in inventory.items():
            if item['symlink'] is None:shutil.copy2(out/'outputs'/name,build/name)
        assert all(digest(build/name)==item['sha256'] for name,item in inventory.items())
        assert all(digest(ran/x['file'])==x['before_sha256'] for x in sites)
        update('rolled_back_original',requires_build_review='rollback_build_error'in state)
    print(json.dumps(state));raise
print(json.dumps(state))
