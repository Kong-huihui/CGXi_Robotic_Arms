import json,base64,zlib,subprocess,sys,time,os
from pathlib import Path
cmd="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20 219.223.251.229 'cd /home/ysy/CGxi && test \"$(pwd -P)\" = /home/ysy/CGxi && export CUDA_VISIBLE_DEVICES=GPU-a283e90c-d2de-1dd2-6bab-ee2987ed3256 TRITON_CACHE_DIR=$PWD/cache/triton TORCH_EXTENSIONS_DIR=$PWD/cache/torch_extensions TORCHINDUCTOR_CACHE_DIR=$PWD/cache/inductor NUMBA_CACHE_DIR=$PWD/cache/numba TORCH_HOME=$PWD/cache/torch TOKENIZERS_PARALLELISM=false && ./server.sh python -Bu outputs/c6_nailong_20261217_4ep/eval_1218/policy_eval.py 16077 serve'"
p=subprocess.Popen(cmd,shell=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
root=Path('bridge')
root.mkdir(exist_ok=True)
def read(prefix):
    for line in p.stdout:
        line=line.decode().strip()
        if line.startswith(prefix):return line[len(prefix):]
        print(line[:160],flush=True)
    raise RuntimeError('Remote terminated')
try:
    read('CGXI_READY')
    print('READY',flush=True)
    (root/'ready').touch()
    last=time.time()
    while not (root/'stop').exists() and time.time()-last<900:
        x=root/'ask'
        if not x.exists():
            time.sleep(.01);continue
        t=time.time()
        msg=x.read_bytes()
        x.unlink()
        p.stdin.write(msg+b'\n');p.stdin.flush()
        pred=read('CGXI_RESULT ')
        (root/'tmp').write_text(pred)
        (root/'tmp').replace(root/'result')
        last=time.time()
        print('pred',len(msg),round(last-t,3),flush=True)
finally:
    (root/'ready').unlink(missing_ok=True)
    p.stdin.close()
    p.wait(timeout=30)

