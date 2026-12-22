"""Explicit --execute runs pure software tests in an idle supplier's new /tmp.

Does not use RF, credentials in output, sudo, original source/build paths, or the
own active systems. Test stubs replace logging and assertion plumbing only.
"""
import argparse
import hashlib
import json
import posixpath
import shlex
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from remote_ops import connect

BASE = Path(__file__).parent
STUBS = {
 'stubs/LOG/log.h': '''#pragma once
#include <stdio.h>
#include <stdlib.h>
#define LOG_D(component, ...) do {} while (0)
#define LOG_I(component, ...) do {} while (0)
#define LOG_W(component, ...) do {} while (0)
#define LOG_E(component, ...) do {fprintf(stderr, __VA_ARGS__);} while (0)
''',
 'stubs/common/utils/assertions.h': '''#pragma once
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#define DevAssert(x) assert(x)
#define AssertFatal(x, ...) do { if (!(x)) { fprintf(stderr, __VA_ARGS__); abort(); } } while(0)
''',
 'stubs/common/platform_types.h': '#pragma once\n#define UNUSED(x) (void)(x)\n',
}
REMOTE = r'''
import hashlib,json,os,pathlib,subprocess,time
root=pathlib.Path.cwd().resolve()
assert str(root).startswith('/tmp/oran-rlc-poll-') and len(root.parts)==3
cpu=min(os.sched_getaffinity(0))
src=root/'source/openair2/LAYER2/nr_rlc'
sources=[src/(n+'.c') for n in ['nr_rlc_entity','nr_rlc_entity_um','nr_rlc_entity_tm','nr_rlc_pdu','nr_rlc_sdu','nr_rlc_rx_manager']]
sources += [src/'tests/time_stat.c']
report={'host_role':'vendor_gnb','directory':str(root),'affinity_cpu':cpu,'original_trees_changed':False,'runs':[]}
for kind in ['original','candidate']:
    inc=root/'candidate' if kind=='candidate' else src
    binary=kind+'.bin'
    command=['nice','-n','19','taskset','-c',str(cpu),'gcc','-std=gnu11','-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-fno-sanitize-recover=all','-pthread','-Istubs','-I'+str(inc),'-I'+str(src),'-Isource','rlc_poll_test.c']+[str(x) for x in sources]+['-o',binary]
    if kind=='candidate': command.append('-DCANDIDATE=1')
    p=subprocess.run(command,text=True,capture_output=True,timeout=60)
    item={'kind':kind,'build_returncode':p.returncode,'build_stdout':p.stdout,'build_stderr':p.stderr}
    report['runs'].append(item)
    if p.returncode: break
    item['binary_sha256']=hashlib.sha256((root/binary).read_bytes()).hexdigest()
    item['executions']=[]
    for mode in ([0] if kind=='original' else [0,1]):
        env=dict(os.environ,OAI_RLC_POLL_HIGHEST_SN=str(mode),ASAN_OPTIONS='detect_leaks=1:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
        start=time.monotonic()
        p=subprocess.run(['nice','-n','19','taskset','-c',str(cpu),'./'+binary],text=True,capture_output=True,timeout=90,env=env)
        item['executions'].append({'mode':mode,'returncode':p.returncode,'elapsed_s':time.monotonic()-start,'stdout':p.stdout,'stderr':p.stderr})
        if p.returncode: break
    if any(x['returncode'] for x in item['executions']): break
print(json.dumps(report))
'''

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--execute', action='store_true')
    args = p.parse_args()
    if not args.execute:
        print(json.dumps({'role':'vendor_gnb','pure_software':True,'new_tmp_directory':True,'production_changes':False,'execute':False}))
        return
    client = connect('vendor_gnb')
    try:
        _, out, err = client.exec_command('mktemp -d /tmp/oran-rlc-poll-XXXXXXXX')
        directory = out.read().decode().strip()
        if out.channel.recv_exit_status() or not directory.startswith('/tmp/oran-rlc-poll-') or '/' in directory[5:]:
            raise RuntimeError('unexpected temp directory')
        sftp = client.open_sftp()
        made = {directory}
        def upload(name, data):
            target = directory + '/' + name
            parent = posixpath.dirname(target)
            parts = parent.split('/')
            for i in range(3, len(parts)+1):
                part = '/'.join(parts[:i])
                if part not in made:
                    sftp.mkdir(part); made.add(part)
            with sftp.open(target,'wb') as f: f.write(data)
        for path in (BASE/'source').rglob('*'):
            if path.is_file(): upload(path.relative_to(BASE).as_posix(),path.read_bytes())
        upload('candidate/nr_rlc_entity_am.c',(BASE/'candidate_v2/nr_rlc_entity_am.c').read_bytes())
        upload('rlc_poll_test.c',(BASE/'rlc_poll_test.c').read_bytes())
        for name, value in STUBS.items(): upload(name,value.encode())
        upload('runner.py',REMOTE.encode())
        upload('guarded_gnb_rlc_poll.py',(BASE/'guarded_gnb_rlc_poll.py').read_bytes())
        upload('guard_tests.py',(BASE/'guard_tests.py').read_bytes())
        sftp.close()
        _, out, err = client.exec_command('cd '+shlex.quote(directory)+' && python3 runner.py',timeout=300)
        stdout,stderr=out.read().decode(),err.read().decode()
        code=out.channel.recv_exit_status()
        result=json.loads(stdout) if code==0 else {'returncode':code,'stdout':stdout,'stderr':stderr,'directory':directory}
        (BASE/'isolated-test-results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result))
        _, out, err=client.exec_command('cd '+shlex.quote(directory)+' && nice -n 19 python3 guard_tests.py',timeout=60)
        raw,errors=out.read().decode(),err.read().decode()
        guarded={'returncode':out.channel.recv_exit_status(),'stdout':raw,'stderr':errors,'directory':directory}
        (BASE/'guard-test-results.json').write_text(json.dumps(guarded,indent=2),encoding='utf-8')
        print(json.dumps(guarded))
    finally:
        client.close()

if __name__=='__main__': main()
