"""Collect one 20 ms RF input at the owned UE's next initial search for offline diagnostics."""
import argparse
import hashlib
import json
import re
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from remote_ops import connect

HOST_ROOT = '/home/kong/fix_oran/hardware_migration_20261113'
EXPECTED = '9ecef4a8b5270c5cc242cbd660aa76df5aeffb31296fcdddf6b8cadb6b4d50be'
SIZE = 2 * 1228800 * 4

def prepare(c):
    # Compile only a type-layout query using the deployed object's build flags.
    src = '''#include <stddef.h>
#include <stdio.h>
#include "PHY/defs_nr_UE.h"
int main(void) {
 printf("%zu %zu %zu %zu\\n", offsetof(PHY_VARS_NR_UE, common_vars.rxdata),
        offsetof(PHY_VARS_NR_UE, frame_parms.samples_per_frame), sizeof(c16_t),
        sizeof(((PHY_VARS_NR_UE *)0)->frame_parms.samples_per_frame));
 return 0;
}
'''
    code = '''import shlex, subprocess, tempfile, pathlib
r=pathlib.Path(ROOT);build=r/'ran/build-dpdkrf'
lines=subprocess.check_output(['ninja','-t','commands','nr-uesoftmodem'],cwd=build,text=True).splitlines()
source=r/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c'
cmd,=[shlex.split(v) for v in lines if ' -c '+str(source) in v]
assert cmd[0]=='/usr/bin/cc'
with tempfile.TemporaryDirectory(prefix='so101-sync-layout-') as tmp:
 d=pathlib.Path(tmp);p=d/'layout.c';p.write_text(SRC)
 for flag in ('-MF','-MT','-o','-c'):
  i=cmd.index(flag);del cmd[i:i+2]
 cmd=[v for v in cmd if v not in ('-MD','-MMD')]
 subprocess.run([*cmd,str(p),'-o',str(d/'layout')],cwd=build,check=True,capture_output=True)
 print(subprocess.check_output([str(d/'layout')],text=True).strip())
'''.replace('ROOT',repr(HOST_ROOT)).replace('SRC',repr(src))
    _,o,e=c.exec_command('python3 -c '+shlex.quote(code),timeout=30)
    result=o.read().decode();assert o.channel.recv_exit_status()==0,e.read().decode()[-500:]
    rx, frame, complex_bytes, frame_bytes = map(int,result.split())
    assert complex_bytes == frame_bytes == 4 and rx > 0 and frame > 0
    return rx, frame


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('case')
    p.add_argument('--layout-only',action='store_true')
    a=p.parse_args()
    assert re.fullmatch(r'lat[0-9]+_onlinebuf',a.case)
    c=connect('ue')
    def call(args,limit=15):
        _,o,e=c.exec_command(shlex.join(args),timeout=limit)
        raw=o.read();return o.channel.recv_exit_status(),raw,e.read()
    try:
        rx, frame=prepare(c)
        if a.layout_only:
            print(rx,frame)
            return
        work=HOST_ROOT+'/private/'+a.case
        exe=HOST_ROOT+'/ran/build-dpdkrf/nr-uesoftmodem'
        result=call(['sha256sum',exe])
        assert result[0]==0 and result[1].decode().split()[0]==EXPECTED
        deadline=time.monotonic()+50
        while time.monotonic()<deadline:
            rc,raw,_=call(['sudo','-n','cat',work+'/radio.pid'])
            if rc==0 and raw.strip().isdigit():
                pid=int(raw.strip())
                rc,raw,_=call(['sudo','-n','readlink','-e',f'/proc/{pid}/exe'])
                if rc==0 and raw.decode().strip()==exe:
                    break
            time.sleep(.4)
        else:raise RuntimeError('Owned UE did not start')
        assert call(['sudo','-n','readlink','-e',f'/proc/{pid}/cwd'])[1].decode().strip()==work
        dest=work+'/initial-search-input.c16'
        assert call(['sudo','-n','test','!','-e',dest])[0]==0
        # This private measurement interrupts the radio threads. It cannot be
        # used to measure attachment time, model latency, or user throughput.
        guarded_dump=(
            f'python assert int(gdb.parse_and_eval("$pc")) == int(gdb.parse_and_eval("&nr_initial_sync")) and '
            f'int(gdb.parse_and_eval("$edx"))==2 and int(gdb.parse_and_eval("*(unsigned int*)($rsi+{frame})"))==1228800; '
            f'gdb.execute("dump binary memory {dest} $iq $iq+{SIZE}")')
        args=['sudo','-n','timeout','--kill-after=3','18','gdb','-nx','-batch',
              '-iex','set auto-load off','-iex','set debuginfod enabled off',
              '-ex','set pagination off','-ex','set print thread-events off',
              '-ex',f'attach {pid}','-ex','hbreak *nr_initial_sync','-ex','continue',
              '-ex',f'set $iq = **(char***)($rsi+{rx})',
              '-ex',guarded_dump,'-ex','detach']
        rc,log,err=call(args,26)
        if rc:raise RuntimeError((log+err).decode(errors='replace')[-1100:])
        rc,raw,err=call(['sudo','-n','cat',dest])
        assert rc==0 and len(raw)==SIZE,('snapshot unavailable',err.decode(errors='replace')[-100:])
        d=ROOT/'private_snapshots/recent'/a.case/'ue';d.mkdir(parents=True,exist_ok=True)
        (d/'rx_sync_iq.c16').write_bytes(raw)
        print(json.dumps({'case':a.case,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'ue_binary_sha256':EXPECTED}))
    finally:c.close()

if __name__=='__main__':
    main()
