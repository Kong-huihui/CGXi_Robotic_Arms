"""Execute a registered version-specific adapter on one finalized PRIVATE capture.

Linux offline helper. No network, RF, decoded payload or production path writes.
The native vendor DSO needs an AVX512-capable host; its ISA differs from own AVX2.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from metadata import load_capture


def run(capture,registry,layout,adapter,library,mode='shared'):
    m,raw,validation=load_capture(capture)
    if mode not in ('shared','independent'):raise ValueError('Unexpected abort mode')
    registered=json.loads(Path(registry).read_text())['adapters'][layout]
    adapter=Path(adapter).resolve(strict=True);library=Path(library).resolve(strict=True)
    for path,key in ((adapter,'adapter_sha256'),(library,'library_sha256')):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=registered[key]:
            raise ValueError('Registered hash mismatch: '+key)
    if os.name!='posix':raise ValueError('Offline adapters require their tested Linux ISA host')
    flags=Path('/proc/cpuinfo').read_text().split('flags',1)[-1].splitlines()[0].split()
    if not set(registered['required_cpu_flags']).issubset(flags):raise ValueError('CPU lacks registered ISA requirements')
    with tempfile.TemporaryDirectory(prefix='private-llr-replay-') as temp:
        root=Path(temp);root.chmod(0o700)
        payload=root/'input.llr16';payload.write_bytes(raw);payload.chmod(0o600)
        names=('G','A','BG','C','K','Z','F','Qm','layers','mcs','nb_rb','tbslbrm','max_iterations')
        text='OAI_LLR_RV0_V1 '+' '.join(str(m[k]) for k in names)+'\n'
        text+=''.join(f"{seg['E']} {seg['R']}\n" for seg in m['segments'])
        parameters=root/'parameters.txt';parameters.write_text(text);parameters.chmod(0o600)
        env=dict(os.environ,DPDKRF_LDPC_INPUT_SHIFT='0')
        # Separate process, serial worker shim. No realtime scheduling is set.
        proc=subprocess.run(['nice','-n','19',str(adapter),str(library),str(parameters),str(payload),mode],
                            capture_output=True,text=True,env=env,timeout=15)
        lines=[x for x in proc.stdout.splitlines() if x.startswith('{')]
        if proc.returncode or len(lines)!=1:
            raise RuntimeError(f'Offline decoder failed exit={proc.returncode}; stderr={proc.stderr[:2000]}')
        result=json.loads(lines[0])
    if result.get('input_sha256')!=m['llr_sha256'] or result.get('input_unchanged') is not True:
        raise ValueError('Decoder input identity changed')
    if result['processed_segments']!=sum(x['completed'] for x in result['segments']) or len(result['segments'])!=m['C']:
        raise ValueError('Decoder completion result malformed')
    return {'capture_record_id':m['record_id'],'synthetic':m.get('synthetic'),
            'capture_sha256':hashlib.sha256(Path(capture).read_bytes()).hexdigest(),
            'registered_decoder':registered,'metadata_validation':validation,'result':result,
            'limits':['Serial replay removes realtime contention/deadlines.',
                      'Native libraries use different SIMD ISAs; this is not a pure source-only comparison.',
                      'First RV0 only; no prior HARQ soft state is reconstructed.',
                      'Independent abort mode is diagnostic only and never changes radio ACK semantics.']}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('capture');p.add_argument('--registry',required=True)
    p.add_argument('--layout',choices=['own','vendor'],required=True);p.add_argument('--adapter',required=True)
    p.add_argument('--library',required=True);p.add_argument('--mode',choices=['shared','independent'],default='shared')
    a=p.parse_args();print(json.dumps(run(a.capture,a.registry,a.layout,a.adapter,a.library,a.mode)))
