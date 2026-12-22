"""Verify and build the candidate on the idle gNB in an isolated directory."""
import hashlib
import json
from pathlib import Path
import posixpath
import shlex
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from remote_ops import connect

base='/home/yuzhuo/fix_oran/hardware_migration_20261113'
stage=base+'/private/ulcap_pusch_energy_20261123'
source=base+'/ran/openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c'
patch='same-symbol-fft-energy.patch'
files=[patch,'build_isolated.py','verify.py','energy_harness.c']
patch_sha=hashlib.sha256((HERE/patch).read_bytes()).hexdigest()
assert patch_sha=='20c6e67634e487ead7ac77bd2f39190ba303e02d8f18f783c833b7a07b7ad7d1'

client=connect('gnb')
try:
    def run(argv,timeout=120):
        _,stdout,stderr=client.exec_command(shlex.join(argv),timeout=timeout)
        result=stdout.read().decode()
        assert stdout.channel.recv_exit_status()==0,stderr.read().decode()[-2500:]
        return result
    run(['mkdir','-m','700',stage])
    with client.open_sftp() as sftp:
        for name in files:
            sftp.put(str(HERE/name),posixpath.join(stage,name))
    verified=run(['python3',stage+'/verify.py','--source',source,'--cc','gcc','--sanitize'],120)
    (HERE/'remote-harness-results.txt').write_text(verified,encoding='utf-8')
    print(verified,flush=True)
    try:
        print(run(['sudo','-n','python3',stage+'/build_isolated.py','--patch-sha',patch_sha],240))
    finally:
        data=run(['sudo','-n','cat',stage+'/built-manifest.json'])
        (HERE/'built-manifest.json').write_bytes(data.encode())
finally:
    client.close()
