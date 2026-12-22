"""Run on own gNB after review. Default read-only plan. No RF/launcher actions.

Build exactly three recorded Ninja commands (AM object, RLC archive, main link),
without invoking a recursive build or rewriting original CMake/Ninja metadata.
The source patch is process-wide AM, including SRBs; deploy only this gNB main.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
BUILD = ROOT / 'ran/build-dpdkrf'
SOURCE = ROOT / 'ran/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c'
OBJECT = BUILD / 'openair2/LAYER2/nr_rlc/CMakeFiles/nr_rlc_core.dir/nr_rlc_entity_am.c.o'
ARCHIVE = BUILD / 'openair2/LAYER2/nr_rlc/libnr_rlc.a'
MAIN = BUILD / 'nr-softmodem'
DEP = Path(str(OBJECT) + '.d')
BEFORE = {
 str(SOURCE): '9283de37d39d7187f79cf07ba1118af0160778bb2067b7858df993e74b002a48',
 str(OBJECT): '8e4871581bdd58dcf5f9f8e052ca2d7ee29306980f07e24cc89fbfe9eb7b1569',
 str(ARCHIVE): '8e748eb52da117eb7920f9195a11445ad254ad2d0b9dd0714ae4f6fdc07aad8f',
 str(MAIN): '2dd17347fa9bed0f712e0e82c0262f642add14399511e27fbca1b63f73bd6de9',
}
AFTER_SOURCE = 'c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4'
COMMAND_SHAS = ['3c9215b0d873db794a7770ee06daf4a352e22800e87111adce71711ca733d1fe',
                'ac5f3cd3e648d308f7fc7697ec6f3fb0fcb5859ab8fb63cb5379a21a878ba126',
                '88c0c131c16c2bd8f8cef47c13fc8c81a29c866c0b0ed370414ce7e53fcac401']

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1048576), b''): h.update(b)
    return h.hexdigest()

def snapshot(paths):
    return {str(p): {'sha256': sha(p), 'size': p.stat().st_size,
                    'symlink': os.readlink(p) if p.is_symlink() else None,
                    'resolved': str(p.resolve()), **metadata(p)} if p.exists() else None for p in paths}

def metadata(path):
    st=path.stat()
    return {'uid':st.st_uid,'gid':st.st_gid,'mode':stat.S_IMODE(st.st_mode)}

def restore_metadata(path, item):
    before=path.stat()
    if before.st_uid != item['uid'] or before.st_gid != item['gid']:
        os.chown(path,item['uid'],item['gid'])
    # chown may clear special permission bits, so chmod must follow it.
    os.chmod(path,item['mode'])
    if metadata(path) != {k:item[k] for k in ('uid','gid','mode')}:
        raise RuntimeError('Owner/mode restoration failed: '+str(path))

def radios():
    found = []
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal(): continue
        try:
            comm = (p/'comm').read_text().strip()
            if comm not in ('nr-softmodem', 'nr-uesoftmodem'): continue
            try: exe = os.readlink(p/'exe')
            except PermissionError: exe = 'unreadable'
            found.append({'pid':int(p.name),'comm':comm,'exe':exe})
        except (FileNotFoundError, ProcessLookupError): pass
    return found

def no_rf():
    running = radios()
    if running: raise RuntimeError('RF/main process still present: '+json.dumps(running))

def builders():
    found=[]
    compiler=re.compile(r'^(?:[A-Za-z0-9_]+-)*(?:gcc|g\+\+|cc|c\+\+|clang|clang\+\+)(?:-\d+(?:\.\d+)*)?$')
    binutils=re.compile(r'^(?:[A-Za-z0-9_]+-)*(?:as|ar|ranlib|ld(?:\.bfd|\.gold|\.lld)?)$')
    known={'cc1','cc1plus','as','ar','ranlib','ld','ld.bfd','ld.gold','ld.lld','collect2','ninja','cmake','make','gmake','ccache'}
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name)==os.getpid(): continue
        try:
            comm=(p/'comm').read_text().strip()
            try: executable=Path(os.readlink(p/'exe')).name
            except PermissionError: executable=comm
            if executable not in known and not compiler.fullmatch(executable) and not binutils.fullmatch(executable) and comm not in known:
                continue
            try: cwd=Path(os.readlink(p/'cwd')).resolve()
            except PermissionError:
                found.append({'pid':int(p.name),'exe':executable,'cwd':'unreadable; cannot exclude concurrent target build'})
                continue
            if cwd==BUILD or BUILD in cwd.parents:
                found.append({'pid':int(p.name),'exe':executable,'cwd':str(cwd)})
        except (FileNotFoundError,ProcessLookupError): pass
    return found

def no_builders():
    running=builders()
    if running: raise RuntimeError('Concurrent/unknown build process; no process will be killed: '+json.dumps(running))

def protected_paths():
    files = list(BUILD.glob('*.so*'))
    files += [BUILD/'build.ninja', BUILD/'CMakeCache.txt',
              ROOT/'driver-source/OAI_IF/libdpdkrf.so']
    required=[BUILD/'libdfts.so',BUILD/'libldpc.so',BUILD/'liboai_dpdkrfdevif.so',
              ROOT/'driver-source/OAI_IF/libdpdkrf.so']
    if not all(p.is_file() for p in required): raise RuntimeError('Required protected library missing')
    for sub in ['reference-gnb/build-reference', 'reference-ue-bin']:
        d = ROOT/sub
        files += list(d.glob('*.so*')) + list(d.glob('nr-*softmodem'))
    # Original PHY source must remain exactly as captured; only the selected
    # AM translation unit is replaced. No dependency/header generator is run.
    for d in [ROOT/'ran/openair1', ROOT/'ran/executables']:
        files += [p for p in d.rglob('*') if p.is_file() and p.suffix in ('.c','.cpp','.h')]
    return sorted(set(files))

def commands():
    result = []
    for p in [OBJECT, ARCHIVE, MAIN]:
        target = str(p.relative_to(BUILD))
        output = subprocess.check_output(['ninja','-t','commands',target],cwd=BUILD,text=True)
        command = output.splitlines()[-1]
        if target not in command: raise RuntimeError('Unexpected command for '+target)
        if p == OBJECT and (str(SOURCE) not in command or ' -c ' not in command):
            raise RuntimeError('AM compile source does not match')
        result.append({'target':target,'command':command,'command_sha256':hashlib.sha256(command.encode()).hexdigest()})
    if [x['command_sha256'] for x in result] != COMMAND_SHAS:
        raise RuntimeError('Actual three build commands changed after reviewed plan')
    return result

def dry_before():
    out = subprocess.check_output(['ninja','-n','nr-softmodem'],cwd=BUILD,text=True)
    allowed = ('Generating LDPC bnProc header files for 128-bit SIMD',
               'Generating LDPC cnProc header files for 128-bit SIMD',
               'Checking validity of VCD files')
    for line in out.splitlines():
        if line == 'ninja: no work to do.': continue
        if not re.fullmatch(r'\[\d+/\d+\] (?:'+ '|'.join(map(re.escape,allowed))+')',line):
            raise RuntimeError('Pre-existing build work is outside this candidate: '+line)
    return out

def validate_stage(stage):
    stage = stage.absolute()
    if stage.parent != ROOT/'candidates' or not re.fullmatch(r'rlc-poll-highest-v2-[a-zA-Z0-9_-]+',stage.name):
        raise ValueError('Stage must be ROOT/candidates/rlc-poll-highest-v2-NAME')
    if stage.resolve() != stage: raise ValueError('Symlinked stage path')
    return stage

def atomic_copy(src, dst, original_metadata=None):
    if dst.is_symlink() or not str(dst).startswith(str(ROOT)+'/'):
        raise ValueError('Unexpected destination '+str(dst))
    temp = dst.with_name(dst.name+'.rlcpoll-tmp-'+str(os.getpid()))
    if temp.exists(): raise RuntimeError('Stale temporary file')
    if original_metadata is None:
        original_metadata=metadata(dst)
    shutil.copy2(src,temp)
    restore_metadata(temp,original_metadata)
    os.replace(temp,dst)

def save_state(stage,state):
    temp=stage/'state.new.json'; temp.write_text(json.dumps(state,indent=2))
    os.replace(temp,stage/'state.json')

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',nargs='?',choices=['plan','apply','rollback'],default='plan')
    p.add_argument('--candidate',type=Path,default=Path(__file__).with_name('nr_rlc_entity_am.c'))
    p.add_argument('--stage',type=Path,default=ROOT/'candidates/rlc-poll-highest-v2-initial')
    p.add_argument('--cpu',type=int,default=2)
    p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if os.name != 'posix' or not BUILD.is_dir(): raise SystemExit('Run only on own gNB')
    stage=validate_stage(a.stage)
    if a.mode=='rollback':
        if not a.execute: print(json.dumps({'mode':'rollback_plan','stage':str(stage),'would_restore':list(BEFORE)})); return
        no_rf(); no_builders()
        state=json.loads((stage/'state.json').read_text())
        if state['stage'] != str(stage) or state['before'] != BEFORE: raise RuntimeError('Wrong stage registration')
        current=snapshot([Path(x) for x in state['current']])
        if current != state['current']: raise RuntimeError('Candidate files changed after stage; refuse stale rollback')
        if snapshot([Path(x) for x in state['protected']]) != state['protected']:
            raise RuntimeError('Protected files changed; stop before rollback')
        no_rf(); no_builders()
        for name, item in state['backup'].items():
            dest=Path(name)
            if dest not in [SOURCE,OBJECT,ARCHIVE,MAIN,DEP]: raise RuntimeError('Unknown restore target')
            if item is None:
                if dest.exists(): dest.unlink() # exact optional dependency file created by this stage only
            else:
                source=stage/item['backup_name']
                if sha(source)!=item['sha256']: raise RuntimeError('Backup corruption')
                atomic_copy(source,dest,item)
        if {k:sha(Path(k)) for k in BEFORE} != BEFORE: raise RuntimeError('Restoration hash mismatch')
        state.update(phase='rolled_back',current=snapshot([SOURCE,OBJECT,ARCHIVE,MAIN,DEP]),completed_unix=time.time())
        save_state(stage,state); print(json.dumps({'phase':'rolled_back','main_sha256':sha(MAIN),'no_rf_started':True})); return

    no_builders()
    current={k:sha(Path(k)) for k in BEFORE}
    if current!=BEFORE: raise RuntimeError('Original source/object/archive/main SHA changed; re-review required')
    if not a.candidate.is_file() or sha(a.candidate)!=AFTER_SOURCE: raise RuntimeError('Candidate source SHA mismatch')
    cs=commands(); pending=dry_before()
    plan={'mode':'plan','running_radios':radios(),'stage':str(stage),'before':BEFORE,'candidate_sha256':AFTER_SOURCE,
          'commands':cs,'preexisting_dry_run':pending,'default_enabled':False,'scope':'gnb_process_all_am_including_srbs',
          'other_phy_harq_behavior':'Original non-RLC object files are reused; runtime HARQ environment remains parent-controlled.'}
    if a.mode!='apply' or not a.execute: print(json.dumps(plan,indent=2)); return
    no_rf(); no_builders()
    if a.cpu not in os.sched_getaffinity(0): raise RuntimeError('Requested CPU is unavailable')
    stage.parent.mkdir(exist_ok=True)
    stage.mkdir() # exclusive, never overwrite a prior backup
    state=dict(plan,phase='backing_up',stage=str(stage),started_unix=time.time(),backup={})
    state['protected']=snapshot(protected_paths())
    for idx, path in enumerate([SOURCE,OBJECT,ARCHIVE,MAIN,DEP]):
        if not path.exists(): state['backup'][str(path)]=None; continue
        if path.is_symlink(): raise RuntimeError('Expected real mutation target')
        name=f'original-{idx}-{path.name}'
        shutil.copy2(path,stage/name)
        if sha(stage/name)!=sha(path): raise RuntimeError('Backup hash mismatch')
        state['backup'][str(path)]={'backup_name':name,'sha256':sha(path),**metadata(path)}
    state['current']=snapshot([SOURCE,OBJECT,ARCHIVE,MAIN,DEP]); save_state(stage,state)
    try:
        no_rf(); no_builders(); atomic_copy(a.candidate,SOURCE,state['backup'][str(SOURCE)])
        if sha(SOURCE)!=AFTER_SOURCE: raise RuntimeError('Applied source mismatch')
        state['phase']='building'; save_state(stage,state)
        for idx, item in enumerate(cs):
            no_rf(); no_builders()
            with (stage/f'build-{idx}.log').open('w') as log:
                done=subprocess.run(['nice','-n','10','taskset','-c',str(a.cpu),'bash','-c',item['command']],cwd=BUILD,stdout=log,stderr=subprocess.STDOUT,timeout=240)
            if done.returncode: raise RuntimeError(f'Target {idx} failed with {done.returncode}; see stage log')
            for path in [SOURCE,OBJECT,ARCHIVE,MAIN,DEP]:
                if path.exists():
                    original=state['backup'].get(str(path)) or state['backup'][str(OBJECT)]
                    restore_metadata(path,original)
        no_rf(); no_builders()
        if snapshot([Path(x) for x in state['protected']]) != state['protected']:
            raise RuntimeError('Protected source/library changed during build')
        if sha(MAIN)==BEFORE[str(MAIN)]: raise RuntimeError('Main hash did not change')
        state.update(phase='complete',completed_unix=time.time(),main_sha256=sha(MAIN),source_sha256=sha(SOURCE))
    except BaseException as exc:
        state.update(phase='failed_manual_rollback_required',error=type(exc).__name__+': '+str(exc),rf_restart_forbidden=True,
                     required_action='Root must run this helper rollback --stage '+str(stage)+' --execute before any RF restart. No automatic retry/build/RF is allowed.')
        print(json.dumps({'phase':state['phase'],'rf_restart_forbidden':True,'required_action':state['required_action']}),file=sys.stderr,flush=True)
        raise
    finally:
        try:
            for path in [SOURCE,OBJECT,ARCHIVE,MAIN,DEP]:
                if path.exists():
                    restore_metadata(path,state['backup'].get(str(path)) or state['backup'][str(OBJECT)])
        except BaseException as exc:
            state.update(phase='failed_manual_rollback_required',metadata_error=str(exc),rf_restart_forbidden=True)
        state['current']=snapshot([SOURCE,OBJECT,ARCHIVE,MAIN,DEP]); save_state(stage,state)
    if state['phase']!='complete': raise RuntimeError('Failed stage; exact rollback is required before RF')
    print(json.dumps({'phase':'complete','stage':str(stage),'main_sha256':sha(MAIN),'source_sha256':sha(SOURCE),'protected_unchanged':True,'default_enabled':False,'no_rf_started':True}))

if __name__=='__main__': main()
