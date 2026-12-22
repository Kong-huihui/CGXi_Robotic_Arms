"""Case-bound startup strategy gate; never claims a timeout has occurred.

Parent launcher may call register_launch() after Popen and persist the returned
binding as manifest['gnb_rlc_poll']. verify_live() then proves process, binary,
environment, log descriptor and one actual initialized strategy record.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
SOURCE_SHA='c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4'
PREFIX='OAI_RLC_POLL_STRATEGY '
ENV='OAI_RLC_POLL_HIGHEST_SN'

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''): h.update(chunk)
    return h.hexdigest()

def unique_object(pairs):
    value={}
    for key,item in pairs:
        if key in value: raise ValueError('Duplicate JSON key')
        value[key]=item
    return value

def verify_records(text,expected_enabled):
    if type(expected_enabled)!=bool: raise ValueError('Expected mode must be boolean')
    expected={'schema':1,'enabled':expected_enabled,'scope':'process_all_am',
              'selection':'highest_wait_sn' if expected_enabled else 'legacy_wait_head'}
    records=[]; errors=[]
    for line in text.splitlines():
        if PREFIX not in line: continue
        try:
            record=json.loads(line.split(PREFIX,1)[1],object_pairs_hook=unique_object)
            if type(record)!=dict or record!=expected or type(record.get('schema'))!=int or type(record.get('enabled'))!=bool:
                errors.append('Strategy record differs from requested mode/schema')
            records.append(record)
        except (ValueError,TypeError): errors.append('Malformed strategy record')
    if len(records)!=1: errors.append('Exactly one initialization record is required')
    return {'configuration_verified':not errors,'state_verified':not errors,
            'expected':expected,'observed':records,'errors':errors,
            'scope':'Startup strategy initialization only; all AM entities in this gNB process, including SRBs.',
            'timeout_execution_verified':False,'timeout_evidence':'not_instrumented_or_required'}

def proc_stat(proc):
    fields=(proc/'stat').read_text().rsplit(')',1)[1].split()
    return {'ppid':int(fields[1]),'start_ticks':int(fields[19])}

def argv(proc): return [x.decode() for x in (proc/'cmdline').read_bytes().split(b'\0') if x]

def checked_stage(root,stage):
    stage=Path(stage)
    if root!=ROOT or stage.parent!=root/'candidates' or stage.resolve()!=stage:
        raise ValueError('Unregistered stage/root path')
    if not re.fullmatch(r'rlc-poll-highest-v2-[A-Za-z0-9_-]+',stage.name):
        raise ValueError('Unregistered stage name')
    state=json.loads((stage/'state.json').read_text())
    exe=root/'ran/build-dpdkrf/nr-softmodem'
    if state.get('phase')!='complete' or state.get('rf_restart_forbidden') is True or state.get('stage')!=str(stage):
        raise ValueError('Build stage is not complete and released')
    if state.get('source_sha256')!=SOURCE_SHA:
        raise ValueError('Unreviewed RLC source')
    expected=state.get('main_sha256')
    if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
        raise ValueError('Missing registered main hash')
    if state['current'][str(exe)]['sha256']!=expected or sha(exe)!=expected:
        raise ValueError('Registered main does not match installed executable')
    return exe,expected

def register_launch(root,work,manifest,pid,enabled,stage):
    """Read-only; caller persists return value after Popen. No timeout required."""
    if type(enabled)!=bool or manifest.get('role')!='gnb': raise ValueError('Invalid mode/role')
    root,work=Path(root),Path(work)
    if work.parent!=root/'private' or work.resolve()!=work or not re.fullmatch('[A-Za-z0-9_-]+',work.name):
        raise ValueError('Invalid case directory')
    exe,expected=checked_stage(root,stage)
    command=manifest['command']
    if command[:2]!=['taskset','-c'] or len(command)<4 or command[3]!=str(exe):
        raise ValueError('Only own main with registered taskset launch is allowed')
    if manifest['files'].get(str(exe))!=expected: raise ValueError('Manifest main hash mismatch')
    intended='1' if enabled else None
    if manifest['env'].get(ENV)!=intended: raise ValueError('Manifest mode/environment mismatch')
    proc=Path('/proc')/str(pid)
    log=(work/'radio.log').stat()
    return {'schema':1,'stage':str(stage),'case':work.name,'expected_enabled':enabled,
            'executable':str(exe),'executable_sha256':expected,'source_sha256':SOURCE_SHA,
            'pid':pid,'start_ticks':proc_stat(proc)['start_ticks'],'log_identity':[log.st_dev,log.st_ino]}

def verify_live(root,work,manifest):
    root,work=Path(root),Path(work)
    binding=manifest['gnb_rlc_poll']
    if binding.get('schema')!=1 or type(binding.get('expected_enabled'))!=bool:
        raise ValueError('Missing registered mode binding')
    if manifest.get('role')!='gnb' or work.parent!=root/'private' or work.resolve()!=work or binding['case']!=work.name:
        raise ValueError('Wrong role/case binding')
    exe,expected=checked_stage(root,binding['stage'])
    if binding['executable']!=str(exe) or binding['executable_sha256']!=expected or binding['source_sha256']!=SOURCE_SHA:
        raise ValueError('Binding differs from registered stage')
    if manifest['files'].get(str(exe))!=expected: raise ValueError('Manifest main hash mismatch')
    command=manifest['command']
    if len(command)<4 or command[:2]!=['taskset','-c'] or command[3]!=str(exe):
        raise ValueError('Unexpected launcher command')
    pid=int((work/'radio.pid').read_text()); supervisor=int((work/'supervisor.pid').read_text())
    if pid<=1 or pid!=binding['pid'] or supervisor<=1 or supervisor==pid: raise ValueError('PID binding mismatch')
    proc=Path('/proc')/str(pid); parent=Path('/proc')/str(supervisor)
    before=proc_stat(proc); parent_before=proc_stat(parent)
    if before['start_ticks']!=binding['start_ticks'] or before['ppid']!=supervisor:
        raise ValueError('PID generation/parent changed')
    if (proc/'exe').resolve()!=exe or (proc/'cwd').resolve()!=work or argv(proc)!=command[3:]:
        raise ValueError('Live executable/cwd/argv mismatch')
    if sha(proc/'exe')!=expected: raise ValueError('Mapped executable inode differs from registered main')
    parent_command=argv(parent); script=str(root/'scripts/radio_session.py')
    if script not in parent_command or parent_command[parent_command.index(script)+1:parent_command.index(script)+3]!=['gnb',work.name]:
        raise ValueError('Supervisor belongs to another case')
    if not (parent/'exe').resolve().name.startswith('python') or parent_before['start_ticks']>before['start_ticks']:
        raise ValueError('Supervisor generation/type mismatch')
    intended='1' if binding['expected_enabled'] else None
    actual=[part.split(b'=',1)[1].decode() for part in (proc/'environ').read_bytes().split(b'\0') if part.startswith((ENV+'=').encode())]
    if actual!=([intended] if intended is not None else []) or manifest['env'].get(ENV)!=intended:
        raise ValueError('Live mode environment differs; inherited OFF environment is forbidden')
    log_path=work/'radio.log'
    if log_path.is_symlink(): raise ValueError('Symlinked radio log')
    with log_path.open('rb') as log:
        info=os.fstat(log.fileno()); identity=[info.st_dev,info.st_ino]
        if identity!=binding['log_identity']: raise ValueError('Log was replaced after launch')
        for fd in (1,2):
            path=proc/'fd'/str(fd); fd_info=path.stat()
            if path.resolve()!=log_path or [fd_info.st_dev,fd_info.st_ino]!=identity:
                raise ValueError('Radio output FD is not bound to this case log')
        result=verify_records(log.read().decode(errors='replace'),binding['expected_enabled'])
    if proc_stat(proc)!=before or proc_stat(parent)!=parent_before or int((work/'radio.pid').read_text())!=pid:
        raise ValueError('Process generation changed during gate')
    if (proc/'exe').resolve()!=exe or (proc/'cwd').resolve()!=work:
        raise ValueError('Process identity changed during gate')
    result.update(case=work.name,pid=pid,start_ticks=before['start_ticks'],supervisor_pid=supervisor,
                  executable=str(exe),executable_sha256=expected,actual_environment={ENV:intended},
                  log_identity=identity,stage=binding['stage'])
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');a=p.parse_args()
    if not re.fullmatch('[A-Za-z0-9_-]+',a.case): raise SystemExit('Invalid case')
    work=ROOT/'private'/a.case
    result=verify_live(ROOT,work,json.loads((work/'manifest.json').read_text()))
    (work/'rlc-poll-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['state_verified'] else 2)

if __name__=='__main__': main()
